import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SCRIPT = Path(__file__).resolve().parents[1] / "tools/package-release.py"
SPEC = importlib.util.spec_from_file_location("release_package", SCRIPT)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
VERSION = "0.2.0-alpha.2"


class ReleasePackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp).resolve() / "source"
        git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.enterContext(patch.dict(os.environ, git_env, clear=True))
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Package test")
        self.git("config", "user.email", "packager@example.invalid")
        self.put("integration/custom_components/smart_remote_v2/manifest.json",
                 json.dumps({"version": VERSION}))
        self.put("docs/smart-remote-build-guide.pdf", "synthetic guide")
        self.put("hardware/budget.xlsx", "synthetic budget")
        self.put("firmware/tools/flash.sh", "#!/bin/sh\n")
        self.git("add", ".")
        self.git("update-index", "--chmod=+x", "firmware/tools/flash.sh")
        self.git("config", "core.filemode", "false")
        self.git("commit", "-qm", "package fixture")
        self.commit = self.git("rev-parse", "HEAD").strip()
        self.builds = Path(self.temp) / "builds"
        self.output = Path(self.temp) / "assets"
        self.args = SimpleNamespace(builds=self.builds, output=self.output, version=None)
        for profile in ("default", "commissioning"):
            folder = self.builds / profile
            folder.mkdir(parents=True)
            (folder / "BUILD.json").write_text(
                json.dumps({"commit": self.commit, "version": VERSION, "configuration": profile}),
                encoding="utf-8",
            )
            (folder / "flasher_args.json").write_text(
                '{"flash_files":{"0x0":"image.bin"}}', encoding="utf-8",
            )
            (folder / "image.bin").write_bytes(b"verified firmware")
            (folder / "image.bin").chmod(0o755)
            (folder / "SHA256SUMS").write_text(
                "".join(f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
                        for name in ("flasher_args.json", "image.bin")),
                encoding="utf-8",
            )
        self.enterContext(patch.object(release, "ROOT", self.root))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True)

    def test_duplicate_checksum_is_rejected(self):
        folder = self.builds / "default"
        sums = folder / "SHA256SUMS"
        sums.write_text("0" * 64 + "  image.bin\n" + sums.read_text(encoding="utf-8"),
                        encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate.*image.bin"):
            release.package(self.args, print)
        self.assertFalse(self.output.exists())

    def test_malformed_checksum_is_rejected_with_location(self):
        sums = self.builds / "default/SHA256SUMS"
        sums.write_text("not a checksum\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "default.*SHA256SUMS.*1"):
            release.package(self.args, print)
        self.assertFalse(self.output.exists())

    def test_packaged_firmware_is_the_verified_snapshot_with_canonical_modes(self):
        def mutate_after_verification(message):
            if message.startswith("Verified commissioning"):
                (self.builds / "default/image.bin").write_bytes(b"later firmware")

        release.package(self.args, mutate_after_verification)
        path = self.output / f"smart-remote-v2-{VERSION}-complete.zip"
        with ZipFile(path) as archive:
            image = archive.getinfo("smart-remote-v2/firmware/dist/default/image.bin")
            script = archive.getinfo("smart-remote-v2/firmware/tools/flash.sh")
            self.assertEqual(archive.read(image), b"verified firmware")
            self.assertEqual(image.external_attr >> 16, 0o100644)
            self.assertEqual(script.external_attr >> 16, 0o100755)

    def test_tracked_symlink_is_rejected(self):
        private_fixture = Path(self.temp) / "external.txt"
        private_fixture.write_text("synthetic external content", encoding="utf-8")
        (self.root / "docs/link").symlink_to(private_fixture)
        self.git("add", "docs/link")
        self.git("commit", "-qm", "track a symlink")
        commit = self.git("rev-parse", "HEAD").strip()
        for profile in ("default", "commissioning"):
            path = self.builds / profile / "BUILD.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["commit"] = commit
            path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "docs/link"):
            release.package(self.args, print)
        self.assertFalse(self.output.exists())

    def test_failed_packaging_leaves_no_destination(self):
        def fail_after_an_archive(message):
            if message == "Verified complete archive":
                raise RuntimeError("synthetic failure")

        with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
            release.package(self.args, fail_after_an_archive)
        self.assertFalse(self.output.exists())

    def test_existing_destination_is_left_intact(self):
        self.output.mkdir()
        manifest = self.output / "release-manifest.json"
        manifest.write_bytes(b"existing release")
        with self.assertRaises(FileExistsError):
            release.package(self.args, print)
        self.assertEqual({path.name for path in self.output.iterdir()}, {manifest.name})
        self.assertEqual(manifest.read_bytes(), b"existing release")
