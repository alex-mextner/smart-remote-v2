"""Relative Android mouse over a persistent, explicitly authorized ADB tunnel.

The standalone server and UHID wire format are pinned to scrcpy 5.0.1.
No screen capture, audio capture, BLE HID or per-motion shell commands are used.
See SCRCPY-NOTICE.md for protocol provenance and device requirements.
"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

VERSION = "5.0.1"
SERVER_SHA256 = "764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536"
SERVER_URL = f"https://github.com/Genymobile/scrcpy/releases/download/v{VERSION}/scrcpy-server-v{VERSION}"
DEVICE_ID = 1

# Five buttons, relative signed X/Y, vertical wheel and horizontal AC Pan.
# USB HID report descriptor, matching the scrcpy mouse report layout.
REPORT_DESCRIPTOR = bytes.fromhex(
    "05 01 09 02 a1 01 09 01 a1 00 05 09 19 01 29 05 15 00 25 01 "
    "95 05 75 01 81 02 95 01 75 03 81 01 05 01 09 30 09 31 09 38 "
    "15 81 25 7f 75 08 95 03 81 06 05 0c 0a 38 02 15 81 25 7f "
    "75 08 95 01 81 06 c0 c0"
)


def create_message(name, *, device_id=DEVICE_ID, descriptor=REPORT_DESCRIPTOR, vendor=0, product=0):
    label = name.encode("utf-8")
    if not 1 <= len(label) <= 127 or len(descriptor) > 4096:
        raise ValueError("UHID name/descriptor size")
    return (
        struct.pack(">BHHHB", 12, device_id, vendor, product, len(label))
        + label + struct.pack(">H", len(descriptor)) + descriptor
    )


def input_message(report, device_id=DEVICE_ID):
    if len(report) != 5:
        raise ValueError("A relative mouse report has five bytes")
    return struct.pack(">BHH", 13, device_id, len(report)) + report


def destroy_message(device_id=DEVICE_ID):
    return struct.pack(">BH", 14, device_id)


def reports(action, x, y):
    if type(x) is not int or type(y) is not int:
        raise ValueError("Mouse displacement must be an integer")
    if action == "pointer_delta" and abs(x) <= 127 and abs(y) <= 127:
        return input_message(struct.pack("Bbbbb", 0, x, y, 0, 0))
    if action == "scroll" and abs(x) <= 10 and abs(y) <= 10:
        return input_message(struct.pack("Bbbbb", 0, 0, 0, -y, x))
    if action in ("pointer_click", "pointer_context") and x == y == 0:
        button = 1 if action == "pointer_click" else 2
        # Both edges enter the same tiny socket write. No movement is injected
        # during a click, and disconnect destroys the whole virtual device.
        return input_message(bytes([button, 0, 0, 0, 0])) + input_message(bytes(5))
    raise ValueError("Invalid relative mouse action")


def verify_server(path):
    path = Path(path).resolve()
    if path.stat().st_size > 5_000_000 or hashlib.sha256(path.read_bytes()).hexdigest() != SERVER_SHA256:
        raise ValueError("Server is not the pinned scrcpy 5.0.1 artifact")
    return path


class ScrcpyMouse:
    """Own one control-only session; fail closed on disconnect/backpressure.

    Startup uses bounded subprocess calls before the HTTP event loop starts.
    The hot path performs one nonblocking socket write; it never reconnects or
    retains stale clicks. A service supervisor may restart the adapter, while
    the persistent Pointer store prevents replaying an already accepted click.
    """

    def __init__(self, serial, server, adb="adb"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,200}", serial):
            raise ValueError("Select an explicit ADB serial from adb devices")
        self.server = verify_server(server)
        self.serial, self.adb = serial, adb
        self.socket = self.process = self.port = self.remote_path = None
        self.log = tempfile.TemporaryFile()
        self.failed = None
        try:
            self._start()
        except BaseException:
            self.close()
            raise

    def _adb(self, *args, timeout=4):
        return subprocess.run(
            [self.adb, "-s", self.serial, *args], check=True,
            capture_output=True, text=True, timeout=timeout,
        ).stdout.strip()

    def _start(self):
        if self._adb("get-state") != "device":
            raise OSError("ADB device is not paired/authorized")
        scid = f"{secrets.randbelow(0x7ffffffe) + 1:08x}"
        name = "Smart Remote v2 - " + scid
        self.remote_path = f"/data/local/tmp/smart-remote-v2-{scid}.jar"
        self._adb("push", str(self.server), self.remote_path, timeout=10)
        port = self._adb("forward", "tcp:0", "localabstract:scrcpy_" + scid)
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise OSError("ADB did not return a local forwarded port")
        self.port = int(port)
        self.process = subprocess.Popen(
            [self.adb, "-s", self.serial, "shell", "CLASSPATH=" + self.remote_path,
             "app_process", "/", "com.genymobile.scrcpy.Server", VERSION,
             "scid=" + scid, "tunnel_forward=true", "video=false", "audio=false",
             "control=true", "send_device_meta=false", "send_dummy_byte=true",
             "clipboard_autosync=false", "power_on=false", "stay_awake=false",
             "cleanup=false", "log_level=warn"],
            stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise OSError("scrcpy standalone server exited during startup")
            connection = None
            try:
                connection = socket.create_connection(("127.0.0.1", self.port), timeout=0.2)
                if connection.recv(1) != b"\0":
                    raise OSError("scrcpy control handshake failed")
                self.socket = connection
                break
            except OSError:
                if connection:
                    connection.close()
                time.sleep(0.05)
        if self.socket is None:
            raise OSError("scrcpy control socket did not become ready")
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.socket.setblocking(False)
        self._write(create_message(name))
        # UHID_CREATE has no acknowledgment in this protocol. Confirm the
        # virtual device through Android's input inventory before accepting HTTP.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if name in self._adb("shell", "dumpsys", "input", timeout=3):
                return
            time.sleep(0.1)
        raise OSError("Android did not expose the UHID mouse; inspect UHID support/permissions")

    def _write(self, data):
        if self.socket is None:
            raise OSError(self.failed or "scrcpy mouse disconnected")
        try:
            if self.process is not None and self.process.poll() is not None:
                raise OSError("scrcpy server exited")
            try:
                inbound = self.socket.recv(4096)
                if not inbound:
                    raise OSError("scrcpy control socket closed")
                # Clipboard autosync is disabled; this input-only device has
                # no output reports. Unexpected bytes cannot become commands.
            except BlockingIOError:
                pass
            if self.socket.send(data) != len(data):
                raise OSError("scrcpy backpressure/partial control write")
        except OSError as exc:
            self.failed = str(exc)
            self.socket.close()
            self.socket = None
            raise

    def emit(self, action, x, y):
        self._write(reports(action, x, y))

    def close(self):
        if self.socket is not None:
            try:
                self.socket.send(destroy_message())
            except OSError:
                pass
            self.socket.close()
            self.socket = None
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
            self.process = None
        for args in (
            ("forward", "--remove", f"tcp:{self.port}") if self.port else None,
            ("shell", "rm", "-f", self.remote_path) if self.remote_path else None,
        ):
            if args:
                try:
                    self._adb(*args, timeout=2)
                except (OSError, subprocess.SubprocessError):
                    pass
        self.port = self.remote_path = None
        if not self.log.closed:
            self.log.close()


def main():
    parser = argparse.ArgumentParser(description="Download and verify the pinned scrcpy standalone server; no device connection")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    destination = args.destination.expanduser().resolve()
    if destination.exists():
        verify_server(destination)
        print(f"Verified {destination}")
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(SERVER_URL, timeout=60) as response:
        data = response.read(5_000_001)
    if hashlib.sha256(data).hexdigest() != SERVER_SHA256:
        raise SystemExit("The server artifact digest does not match the pinned release")
    with destination.open("xb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    print(f"Verified {destination}")


if __name__ == "__main__":
    main()
