"""Private atomic state with surfaced write errors; used before side effects."""

import asyncio
import json
import os
from pathlib import Path
import tempfile


class DurableState:
    def __init__(self, hass, path):
        self.hass = hass
        self.path = Path(path)
        self.lock = asyncio.Lock()
        self.faulted = False

    async def async_load(self):
        def read():
            if not self.path.exists():
                return None
            if self.path.stat().st_size > 4_194_304:
                raise ValueError("state exceeds size bound")
            raw = json.loads(
                self.path.read_text(),
                parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s)),
            )
            if raw.get("format_version") != 1 or not isinstance(raw.get("data"), dict):
                raise ValueError("state format")
            return raw["data"]

        return await self.hass.async_add_executor_job(read)

    async def async_save(self, data):
        payload = json.dumps(
            {"format_version": 1, "data": data}, allow_nan=False, separators=(",", ":")
        ).encode()
        if len(payload) > 4_194_304:
            raise ValueError("state exceeds size bound")
        async with self.lock:
            if self.faulted:
                raise OSError(
                    "state persistence faulted; repair storage and reload integration"
                )
            try:
                pending = self.hass.async_add_executor_job(self._write, payload)
                cancelled = None
                # Cancelling an asyncio waiter cannot stop a filesystem write in
                # an executor thread. Drain it under this lock before any newer
                # snapshot can start; repeated task.cancel() must not unlock it.
                while not pending.done():
                    try:
                        await asyncio.shield(pending)
                    except asyncio.CancelledError as error:
                        cancelled = error
                if pending.cancelled():
                    raise OSError("executor write completion is unknown; reload required")
                pending.result()  # Surface late write/fsync errors even after cancellation.
            except Exception:
                self.faulted = True
                raise
            if cancelled is not None:
                raise cancelled

    def _write(self, payload):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent
        )
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
