"""Package a clean source checkout with both verified handset builds."""
import argparse
import hashlib
import json
from pathlib import Path
import re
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

    def read_regular(name):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid flash path for {profile}: {name}")
        source = directory / relative
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Invalid build input for {profile}: {name}")
        return source.read_bytes()

    provenance = read_regular("BUILD.json")
    if json.loads(provenance.decode("utf-8")) != {
        "commit": commit, "version": version, "configuration": profile,
    }:
        raise ValueError(f"Unexpected build provenance for {profile}")
    flash_args = read_regular("flasher_args.json")
    flash = json.loads(flash_args.decode("utf-8"))["flash_files"]
    expected = {"flasher_args.json", *flash.values()}
    checksum_file = read_regular("SHA256SUMS")
    hashes = {}
    for number, line in enumerate(checksum_file.decode("utf-8").splitlines(), 1):
        sha, separator, name = line.partition("  ")
        if not separator or not name or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError(f"Invalid {profile} SHA256SUMS line {number}")
        if name in hashes:
            raise ValueError(f"Duplicate {profile} SHA256SUMS entry: {name}")
        hashes[name] = sha
    if hashes.keys() != expected or not flash:
        raise ValueError(f"Incomplete flash checksum list for {profile}")

    images = {"BUILD.json": provenance, "SHA256SUMS": checksum_file}
    for name, sha in hashes.items():
        data = flash_args if name == "flasher_args.json" else read_regular(name)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"Flash checksum failed for {profile}: {name}")
        images[name] = data
    return {f"firmware/dist/{profile}/{name}": (data, 0o100644)
            for name, data in images.items()}


def tracked_files():
    files = {}
    for entry in git("ls-files", "--stage", "-z").decode("utf-8").split("\0"):
        if not entry:
            continue
        metadata, name = entry.split("\t", 1)
        mode, _, stage = metadata.split()
        if stage != "0" or mode not in ("100644", "100755"):
            raise ValueError(f"Cannot package nonregular tracked entry: {name}")
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Cannot package nonregular checkout file: {name}")
        files[name] = (path, int(mode, 8))
    return files


def write_entry(archive, relative, data, mode=0o100644):
    info = ZipInfo(f"smart-remote-v2/{relative}", ARCHIVE_TIMESTAMP)
    info.compress_type = ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = mode << 16
    archive.writestr(info, data, compresslevel=9)


def package(args, report):
    if subprocess.call(["git", "diff", "--quiet", "HEAD"], cwd=ROOT):
        raise SystemExit("Commit tracked changes before packaging")
    commit = git("rev-parse", "HEAD").decode("utf-8").strip()
    manifest = ROOT / "integration/custom_components/smart_remote_v2/manifest.json"
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    if args.version and args.version != version:
        raise ValueError("Requested version does not match the integration version")
    files = tracked_files()
    if any(name.startswith("firmware/dist/") for name in files):
        raise ValueError("Remove checked-in firmware images before packaging")
    images = {}
    for profile in PROFILES:
        images.update(load_images(args.builds / profile, profile, commit, version))
        report(f"Verified {profile} firmware checksums and build commit")

    destination = args.output.absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Release output directory must not exist: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".release-", dir=destination.parent) as temp:
        staged = Path(temp) / "assets"
        staged.mkdir()
        records = package_assets(staged, files, images, version, commit, report)
        staged.rename(destination)
    print(json.dumps({"output": str(destination), "commit": commit, "assets": records}, indent=2))


def package_assets(destination, files, images, version, commit, report):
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
        with ZipFile(out, "w") as archive:
            for relative, (source, mode) in sorted(members.items()):
                data = source.read_bytes() if isinstance(source, Path) else source
                write_entry(archive, relative, data, mode)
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
        "".join(f"{record['sha256']}  {record['file']}\n" for record in records),
        encoding="utf-8",
    )
    (destination / "release-manifest.json").write_text(
        json.dumps({"version": version, "commit": commit, "assets": records}, indent=2) + "\n",
        encoding="utf-8",
    )
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version")
    parser.add_argument("--builds", required=True, type=Path, help="Directory with default and commissioning builds")
    parser.add_argument("--output", type=Path, default=ROOT.parent / "deliverables",
                        help="Fresh directory to publish after all assets are verified")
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
