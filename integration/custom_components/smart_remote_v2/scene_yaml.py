"""Git-backed scene for a standalone provider. HA is the sole live writer."""

import asyncio
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

import yaml

from .core.scene import RevisionConflict, SceneStore

LIMIT = 1_048_576


class SceneYamlRejected(ValueError):
    """The proposed write was rejected before modifying the scene file."""


class SceneYamlBusy(SceneYamlRejected):
    """Another writer holds the adjacent scene lock. Retrying is safe."""


class BeforeWriteCancelled(asyncio.CancelledError):
    """Cancellation coincided with a known pre-write rejection."""


class SceneYamlTooLarge(SceneYamlRejected):
    """A proposed document failed the size limit before any file replacement."""


class SceneLoader(yaml.SafeLoader):
    """Accept only plain JSON-compatible data, with no implicit duplicate keys."""

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, str) or key in keys:
                raise ValueError("Scene YAML requires unique string keys")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def read_scene(path):
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Scene YAML too large")
    for token in yaml.scan(raw, Loader=SceneLoader):
        if isinstance(token, (yaml.AnchorToken, yaml.AliasToken, yaml.TagToken)):
            raise ValueError("Scene YAML cannot use anchors, aliases or tags")
    scene = yaml.load(raw, Loader=SceneLoader)
    json.dumps(scene, allow_nan=False)
    return SceneStore(scene).snapshot()


def checkpoint(scene):
    encoded = json.dumps(scene, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(",", ":")).encode()
    return {"id": scene["scene_id"], "revision": scene["revision"],
            "sha256": hashlib.sha256(encoded).hexdigest()}


def check_authority(saved, filename, scene):
    if "scene" in saved and saved["scene"] != scene:
        raise ValueError("Export the current full published scene to YAML before migration")
    if saved.get("scene_yaml_file", filename) != filename:
        raise ValueError("Explicit offline migration required to change the scene YAML path")
    anchor = saved.get("scene_checkpoint")
    if anchor is None:
        return
    current = checkpoint(scene)
    if (anchor["id"] != current["id"] or anchor["revision"] > current["revision"]
            or (anchor["revision"] == current["revision"] and anchor != current)):
        raise ValueError("Scene YAML identity, revision or contents diverge from the last publication")


class YamlSceneState:
    def __init__(self, hass, path, base, durable, filename, saved):
        self.hass = hass
        self.path = path
        self.base = base
        self.faulted = False
        self.publishing = False
        self.durable = durable
        self.filename = filename
        self.anchor = checkpoint(base)
        self.previous = {k: v for k, v in saved.items() if k != "scene"}
        self.first_save = True

    @property
    def effects_blocked(self):
        return self.faulted or self.publishing

    def _save(self, candidate):
        if self.faulted:
            raise OSError("Reload the scene provider after a persistence failure")
        # Use a stable adjacent lock across replace(2). Offline git deployment
        # must stop/unload the provider before replacing a live scene.
        lock = os.open(str(self.path) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SceneYamlBusy("Scene YAML is locked; retry publication") from error
            if read_scene(self.path) != self.base:
                raise RevisionConflict("Scene YAML changed on disk; reload the provider")
            if candidate == self.base:
                return
            if (candidate["scene_id"] != self.base["scene_id"]
                    or candidate["revision"] != self.base["revision"] + 1):
                raise RevisionConflict("Scene identity or revision changed")
            raw = yaml.safe_dump(candidate, allow_unicode=True, sort_keys=False).encode()
            if len(raw) > LIMIT:
                raise SceneYamlTooLarge("Scene YAML too large")
            owner = self.path.stat()
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".")
            try:
                with os.fdopen(fd, "wb") as stream:
                    # A root-run HA container and a non-root private Git owner can
                    # share a bind mount. Preserve the existing file owner while
                    # retaining the temporary file's private 0600 permissions.
                    if os.geteuid() == 0:
                        os.fchown(stream.fileno(), owner.st_uid, owner.st_gid)
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, self.path)
                directory = os.open(self.path.parent, os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                self.base = copy.deepcopy(candidate)
            except OSError:
                self.faulted = True
                raise
            finally:
                Path(tmp).unlink(missing_ok=True)
        finally:
            os.close(lock)

    async def _write_scene(self, scene):
        pending = self.hass.async_add_executor_job(self._save, scene)
        cancelled = False
        while not pending.done():
            try:
                # Waiting on a set leaves the executor future alive on cancellation.
                await asyncio.wait({pending})
            except asyncio.CancelledError:
                cancelled = True
        try:
            pending.result()
        except SceneYamlRejected:
            if cancelled:
                raise BeforeWriteCancelled() from None
            raise
        except Exception as error:
            if cancelled:
                self.faulted = True
                raise asyncio.CancelledError() from error
            raise
        if cancelled:
            # The caller will not publish; fail closed until reload reconciles disk.
            self.faulted = True
            raise asyncio.CancelledError

    def private_state(self, state):
        result = {**self.previous, **{k: v for k, v in state.items() if k != "scene"},
                  "scene_yaml_file": self.filename, "scene_checkpoint": self.anchor}
        # A temporarily absent handset must not lose its retired session list
        # or its host sequence reservations if it is attached again later.
        for key in ("sessions", "host_sequences"):
            result[key] = {**self.previous.get(key, {}), **state.get(key, {})}
        return result

    async def migrate(self, saved):
        # Stage the authority switch while YAML still equals the exported legacy
        # scene. A killed migration can restart from either complete format.
        if "scene" in saved:
            await self.durable.async_save(self.private_state(saved))

    async def async_save(self, data):
        if self.faulted:
            raise OSError("Scene persistence faulted; reload required")
        candidate = data["scene"]
        changed = candidate != self.base
        self.publishing = changed
        try:
            if changed or self.first_save:
                await self._write_scene(candidate)
                self.anchor = checkpoint(candidate)
            state = self.private_state(data)
            await self.durable.async_save(state)
            self.previous = state
            self.first_save = False
        except (SceneYamlRejected, BeforeWriteCancelled):
            raise
        except RevisionConflict:
            self.faulted = True
            raise
        except (Exception, asyncio.CancelledError):
            self.faulted = True
            raise
        finally:
            self.publishing = False


def yaml_path(root, filename):
    relative = Path(filename)
    path = root / relative
    if (relative.is_absolute() or ".." in relative.parts
            or path.suffix.lower() not in (".yml", ".yaml")
            or path.resolve() != root.resolve() / relative or not stat.S_ISREG(path.stat().st_mode)):
        raise ValueError("Expected a regular private YAML file under the HA config directory")
    return path
