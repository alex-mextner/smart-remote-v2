"""Pinned upstream wire vectors and real socket transport; no Android device I/O."""

import asyncio
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from tools.adapters import pointer, scrcpy_mouse as scrcpy


def connected_mouse():
    client, peer = socket.socketpair()
    client.setblocking(False)
    peer.settimeout(0.3)
    mouse = object.__new__(scrcpy.ScrcpyMouse)
    mouse.socket, mouse.process, mouse.port, mouse.remote_path = client, None, None, None
    mouse.log, mouse.failed = tempfile.TemporaryFile(), None
    return mouse, peer


class WireTests(unittest.TestCase):
    def test_upstream_golden_vectors_and_relative_signed_axes(self):
        # Literal from v5.0.1 app/tests/test_control_msg_serialize.c.
        expected = bytes.fromhex("0c002a1234567803414243000b0102030405060708090a0b")
        self.assertEqual(
            scrcpy.create_message("ABC", device_id=42, descriptor=bytes(range(1, 12)), vendor=0x1234, product=0x5678),
            expected,
        )
        self.assertEqual(scrcpy.input_message(bytes(range(1, 6)), 42), bytes.fromhex("0d002a00050102030405"))
        self.assertEqual(scrcpy.destroy_message(42), bytes.fromhex("0e002a"))
        self.assertEqual(scrcpy.reports("pointer_delta", 5, -4), bytes.fromhex("0d000100050005fc0000"))
        self.assertEqual(scrcpy.reports("scroll", 2, 3), bytes.fromhex("0d00010005000000fd02"))
        self.assertEqual(scrcpy.reports("pointer_context", 0, 0), bytes.fromhex("0d0001000502000000000d000100050000000000"))
        for action, x, y in [("pointer_click", 1, 0), ("pointer_delta", 128, 0), ("scroll", 0, 11), ("power", 0, 0), ("pointer_delta", True, 0)]:
            with self.assertRaises(ValueError):
                scrcpy.reports(action, x, y)

    def test_mismatched_server_cannot_reach_adb(self):
        with tempfile.NamedTemporaryFile() as fake, patch.object(scrcpy.subprocess, "run") as run:
            fake.write(b"not-the-release")
            fake.flush()
            with self.assertRaisesRegex(ValueError, "pinned"):
                scrcpy.ScrcpyMouse("example.local:5555", fake.name)
            run.assert_not_called()

    def test_startup_uses_explicit_device_control_only_and_cleans_owned_resources(self):
        # A real local subprocess stands in for Android Platform Tools. It
        # exposes an actual TCP control socket, but never connects to a device.
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            executable = directory / "adb-fixture"
            executable.write_text("#!" + sys.executable + "\n" + r'''
import json, pathlib, socket, sys, time
base = pathlib.Path(__file__).parent
argv = sys.argv[1:]
with (base / 'calls.jsonl').open('a') as out:
    out.write(json.dumps(argv) + '\n')
assert argv[:2] == ['-s', 'fixture.local:5555']
args = argv[2:]
if args == ['get-state']:
    print('device')
elif args[0] == 'push':
    pass
elif args[:2] == ['forward', 'tcp:0']:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    (base / 'port').write_text(str(port))
    print(port)
elif 'com.genymobile.scrcpy.Server' in args:
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', int((base / 'port').read_text())))
        listener.listen(1)
        connection, _ = listener.accept()
        with connection:
            connection.sendall(b'\0')
            data = connection.recv(2048)
            assert data[0] == 12
            (base / 'input-name').write_text(data[8:8 + data[7]].decode())
            while connection.recv(2048):
                pass
elif args == ['shell', 'dumpsys', 'input']:
    ready = base / 'input-name'
    print(ready.read_text() if ready.exists() else '')
elif args[:2] == ['forward', '--remove']:
    pass
elif args[:3] == ['shell', 'rm', '-f']:
    pass
else:
    raise RuntimeError('unexpected adb operation')
''')
            executable.chmod(0o700)
            jar = directory / "server"
            jar.write_bytes(b"test boundary; hash rejection is tested separately")
            with patch.object(scrcpy, "verify_server", return_value=jar):
                mouse = scrcpy.ScrcpyMouse("fixture.local:5555", jar, str(executable))
                mouse.emit("pointer_delta", 3, -2)
                mouse.close()
            calls = [json.loads(line) for line in (directory / "calls.jsonl").read_text().splitlines()]
            server = next(c for c in calls if "com.genymobile.scrcpy.Server" in c)
            for option in ("video=false", "audio=false", "clipboard_autosync=false", "power_on=false", "control=true"):
                self.assertIn(option, server)
            self.assertIn(scrcpy.VERSION, server)
            self.assertTrue(any(c[2:4] == ["forward", "--remove"] for c in calls))
            self.assertTrue(any(c[2:5] == ["shell", "rm", "-f"] for c in calls))

    def test_socket_close_and_partial_write_fail_closed(self):
        for mode in ("closed", "partial"):
            mouse, peer = connected_mouse()
            try:
                if mode == "closed":
                    peer.close()
                else:
                    original = mouse.socket

                    class PartialSocket:
                        def recv(self, n):
                            return original.recv(n)

                        def send(self, data):
                            return original.send(data[:2])

                        def close(self):
                            original.close()

                    mouse.socket = PartialSocket()
                with self.assertRaises(OSError):
                    mouse.emit("pointer_click", 0, 0)
                self.assertIsNone(mouse.socket)
                with self.assertRaises(OSError):
                    mouse.emit("pointer_delta", 1, 2)
            finally:
                peer.close()
                mouse.close()


class AndroidHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_relative_motion_and_click_use_one_persistent_control_socket(self):
        mouse, peer = connected_mouse()
        try:
            with tempfile.TemporaryDirectory() as temp:
                ieee, token = "02:00:00:00:00:00:00:01", "t" * 32
                driver = pointer.Pointer(ieee, temp + "/pointer.sqlite", mouse, lambda: 1000)
                async with TestClient(TestServer(pointer.application(driver, token))) as http:
                    headers = {"Authorization": "Bearer " + token}
                    data = dict(event_id=f"{ieee}/4/1", action="pointer_delta", x=12, y=-6, expires_at_ms=1100)
                    response = await http.post("/v1/pointer", json=data, headers=headers)
                    self.assertEqual(response.status, 200)
                    await asyncio.sleep(0.015)
                    self.assertEqual(peer.recv(100), bytes.fromhex("0d00010005000cfa0000"))
                    click = dict(data, event_id=f"{ieee}/4/2", action="pointer_click", x=0, y=0)
                    response = await http.post("/v1/pointer", json=click, headers=headers)
                    self.assertEqual((await response.json())["status"], "applied")
                    self.assertEqual(peer.recv(100), bytes.fromhex("0d0001000501000000000d000100050000000000"))
                    response = await http.post("/v1/pointer", json=click, headers=headers)
                    self.assertEqual((await response.json())["status"], "duplicate_or_old")
                    peer.close()
                    response = await http.post("/v1/pointer", json=dict(click, event_id=f"{ieee}/4/3"), headers=headers)
                    self.assertEqual(response.status, 503)
                    response = await http.post("/v1/pointer", json=dict(click, event_id=f"{ieee}/4/4"), headers=headers)
                    self.assertEqual(response.status, 503)
        finally:
            peer.close()
            mouse.close()
