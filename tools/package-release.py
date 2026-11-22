"""Create deterministic release archives from a clean, committed source tree."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]

def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="0.1.0-alpha.1")
    parser.add_argument("--output", type=Path, default=ROOT.parent / "deliverables")
    args = parser.parse_args()
    if subprocess.call(["git", "diff", "--quiet", "HEAD"], cwd=ROOT):
        raise SystemExit("Commit tracked changes before packaging")
    commit = git("rev-parse", "HEAD").decode().strip()
    files = [p for p in git("ls-files", "-z").decode().split("\0") if p]
    destination = args.output.resolve(); destination.mkdir(parents=True, exist_ok=True)
    common = {"LICENSE", "THIRD_PARTY_NOTICES.md"}
    groups = {
        "complete": files,
        "print": [p for p in files if p.startswith(("mechanical/", "hardware/interface.json", "hardware/carrier-assembled.step", "hardware/licenses/")) or p in common],
        "pcb": [p for p in files if p.startswith("hardware/") or p in common],
        "firmware": [p for p in files if p.startswith(("firmware/dist/", "firmware/licenses/")) or p == "firmware/README.md" or p in common],
    }
    outputs = []
    for name, members in groups.items():
        out = destination / f"smart-remote-v2-{args.version}-{name}.zip"
        with ZipFile(out, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
            for relative in sorted(members):
                info = ZipInfo(f"smart-remote-v2/{relative}", (2026,11,22,0,0,0))
                info.compress_type = ZIP_DEFLATED
                info.external_attr = (0o100755 if (ROOT / relative).stat().st_mode & 0o111 else 0o100644) << 16
                z.writestr(info, (ROOT / relative).read_bytes())
            info = ZipInfo("smart-remote-v2/RELEASE.json", (2026,11,22,0,0,0)); info.compress_type = ZIP_DEFLATED
            z.writestr(info, json.dumps({"version":args.version,"commit":commit,"package":name,"physical_hardware_tested":False},indent=2)+"\n")
        with ZipFile(out) as z:
            if z.testzip(): raise ValueError("archive CRC failed")
        outputs.append(out)
    for source,name in (("docs/smart-remote-build-guide.pdf","smart-remote-build-guide.pdf"),("hardware/budget.xlsx","smart-remote-budget.xlsx")):
        out=destination/name; shutil.copyfile(ROOT/source,out);outputs.append(out)
    records=[{"file":p.name,"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in outputs]
    (destination/"SHA256SUMS").write_text("".join(f"{r['sha256']}  {r['file']}\n" for r in records))
    (destination/"release-manifest.json").write_text(json.dumps({"version":args.version,"commit":commit,"assets":records},indent=2)+"\n")
    print(json.dumps({"output":str(destination),"commit":commit,"assets":records},indent=2))

if __name__ == "__main__": main()
