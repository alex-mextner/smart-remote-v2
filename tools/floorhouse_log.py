"""Small private progress log for FloorHouse maintenance and proof scripts."""
from contextlib import contextmanager
from datetime import datetime, timezone
import os
import sys
import tempfile
from time import monotonic


@contextmanager
def progress(name):
    fd, path = tempfile.mkstemp(dir="/tmp", prefix=name+"-", suffix=".log")
    started = monotonic()
    with os.fdopen(fd, "w") as stream:
        def record(stage):
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            line = f"{now} {stage} elapsed={monotonic()-started:.2f}s log={path}"
            print(line, file=stream, flush=True)
            print(line, file=sys.stderr, flush=True)
        record("started")
        try:
            yield record
        except BaseException as error:
            code = error.code if isinstance(error, SystemExit) and isinstance(error.code,int) else 1
            record(f"finished rc={code} error_type={type(error).__name__}")
            raise
        else:
            record("finished rc=0")
