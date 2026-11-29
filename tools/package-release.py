"""Package a clean source checkout with both verified handset builds."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("default", "commissioning")
ARCHIVE_TIMESTAMP = (2026, 11, 29, 0, 0, 0)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_images(directory, profile, commit, version):
    directory = directory.resolve()
    provenance = json.loads((directory / "BUILD.json").read_text())
    if provenance != {"commit": commit, "version": version, "configuration": profile}:
        raise ValueError(f"Unexpected build provenance for {profile}")
    flash = json.loads((directory / "flasher_args.json").read_text())["flash_files"]
    expected = {"flasher_args.json", *flash.values()}
    hashes = dict(
        (name, sha)
        for sha, name in (
            line.split("  ", 1) for line in (directory / "SHA256SUMS").read_text().splitlines()
        )
    )
    if hashes.keys() != expected or not flash:
        raise ValueError(f"Incomplete flash checksum list for {profile}")
    for name in expected:
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid flash path for {profile}")
        source = directory / relative
        if not source.resolve().is_relative_to(directory) or digest(source) != hashes[name]:
            raise ValueError(f"Flash checksum failed for {profile}")
    return {
        f"firmware/dist/{profile}/{name}": directory / name
        for name in expected | {"SHA256SUMS", "BUILD.json"}
    }


def write_entry(archive, relative, data, mode=0o100644):
    info = ZipInfo(f"smart-remote-v2/{relative}", ARCHIVE_TIMESTAMP)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = mode << 16
    archive.writestr(info, data)


def package(args, report):
    if subprocess.call(["git", "diff", "--quiet", "HEAD"], cwd=ROOT):
        raise SystemExit("Commit tracked changes before packaging")
    commit = git("rev-parse", "HEAD").decode().strip()
    manifest = ROOT / "integration/custom_components/smart_remote_v2/manifest.json"
    version = json.loads(manifest.read_text())["version"]
    if args.version and args.version != version:
        raise ValueError("Requested version does not match the integration version")
    files = {
        name: ROOT / name
        for name in git("ls-files", "-z").decode().split("\0") if name
    }
    if any(name.startswith("firmware/dist/") for name in files):
        raise ValueError("Remove checked-in firmware images before packaging")
    images = {}
    for profile in PROFILES:
        images.update(load_images(args.builds / profile, profile, commit, version))
        report(f"Verified {profile} firmware checksums and build commit")

    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    common = {"LICENSE", "THIRD_PARTY_NOTICES.md"}
    groups = {
        "complete": files | images,
        "print": {
            name: path for name, path in files.items()
            if name.startswith(("mechanical/", "hardware/interface.json",
                                "hardware/carrier-assembled.step", "hardware/licenses/"))
            or name in common
        },
        "pcb": {
            name: path for name, path in files.items()
            if name.startswith("hardware/") or name in common
        },
        "firmware": images | {
            name: path for name, path in files.items()
            if name.startswith("firmware/licenses/") or name == "firmware/README.md"
            or name in common
        },
    }
    outputs = []
    for name, members in groups.items():
        out = destination / f"smart-remote-v2-{version}-{name}.zip"
        with ZipFile(out, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for relative, path in sorted(members.items()):
                mode = 0o100755 if path.stat().st_mode & 0o111 else 0o100644
                write_entry(archive, relative, path.read_bytes(), mode)
            metadata = {
                "version": version, "commit": commit, "package": name,
                "physical_hardware_tested": False,
            }
            write_entry(archive, "RELEASE.json", json.dumps(metadata, indent=2) + "\n")
        with ZipFile(out) as archive:
            if archive.testzip():
                raise ValueError(f"Archive CRC failed for {name}")
        report(f"Verified {name} archive")
        outputs.append(out)
    for source, name in (
        ("docs/smart-remote-build-guide.pdf", "smart-remote-build-guide.pdf"),
        ("hardware/budget.xlsx", "smart-remote-budget.xlsx"),
    ):
        out = destination / name
        shutil.copyfile(ROOT / source, out)
        outputs.append(out)
    records = [{"file": p.name, "bytes": p.stat().st_size, "sha256": digest(p)} for p in outputs]
    (destination / "SHA256SUMS").write_text(
        "".join(f"{record['sha256']}  {record['file']}\n" for record in records)
    )
    (destination / "release-manifest.json").write_text(
        json.dumps({"version": version, "commit": commit, "assets": records}, indent=2) + "\n"
    )
    print(json.dumps({"output": str(destination), "commit": commit, "assets": records}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version")
    parser.add_argument("--builds", required=True, type=Path, help="Directory with default and commissioning builds")
    parser.add_argument("--output", type=Path, default=ROOT.parent / "deliverables")
    args = parser.parse_args()
    with tempfile.NamedTemporaryFile(
        mode="w", dir="/tmp", prefix="smart-remote-package-", suffix=".log", delete=False
    ) as log:
        started = time.monotonic()

        def report(message):
            print(message, file=sys.stderr)
            print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message, file=log, flush=True)

        report(f"Packaging started. Log: {log.name}")
        try:
            package(args, report)
        except BaseException as error:
            report(f"Packaging failed with {type(error).__name__}")
            raise
        finally:
            report(f"Packaging finished after {time.monotonic() - started:.2f}s. Log: {log.name}")


if __name__ == "__main__":
    main()
