#!/bin/sh
# Export a complete flash set using the paths actually emitted by ESP-IDF.
set -eu
build_dir=${1:-build}
destination=${2:-dist}
mkdir -p "$destination"
python3 - "$build_dir" "$destination" <<'PY'
from pathlib import Path
import hashlib,json,shutil,sys
build,out=map(Path,sys.argv[1:])
manifest=json.loads((build/'flasher_args.json').read_text())
files=['flasher_args.json',*manifest['flash_files'].values()]
for name in files:
    src=build/name; dst=out/name
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst)
(out/'SHA256SUMS').write_text(''.join(
    f"{hashlib.sha256((out/name).read_bytes()).hexdigest()}  {name}\n"
    for name in sorted(files)))
PY
