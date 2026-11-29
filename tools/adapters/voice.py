"""Pair a specific Android TV and provide push-to-talk from a local 8 kHz PCM source."""

import argparse
import asyncio
import contextlib
import logging
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

from aiohttp import web

from .common import auth_token, http_options, read_request, serve

CHUNK = 8192
BYTES_PER_SECOND = 16000
MAX_SECONDS = 15
LOG = logging.getLogger("smart_remote.voice")
PRESS_ID = re.compile(r"[0-9a-f]{16}_[0-9a-f]{8}_[0-9a-f]{8}")


def television(host, directory):
    from androidtvremote2 import AndroidTVRemote

    cert, key = directory / "client.pem", directory / "key.pem"
    return AndroidTVRemote(
        "Smart Remote v2",
        str(cert),
        str(key),
        host,
        enable_voice=True,
        enable_ime=False,
    )


@contextlib.asynccontextmanager
async def capture(args):
    """Only local startup arguments select capture. No caller-supplied command is executed."""
    if args.alsa_device:
        process = await asyncio.create_subprocess_exec(
            "arecord",
            "-q",
            "-D",
            args.alsa_device,
            "-t",
            "raw",
            "-f",
            "S16_LE",
            "-r",
            "8000",
            "-c",
            "1",
            stdout=asyncio.subprocess.PIPE,
            limit=CHUNK * 2,
        )
        try:
            yield process.stdout
            if process.returncode not in (None, 0):
                raise OSError("arecord terminated unsuccessfully")
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 0.5)
                except TimeoutError:
                    process.kill()
                    await process.wait()
        return
    if args.fifo:
        fd = os.open(args.fifo, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    else:
        fd = os.dup(0)
    with os.fdopen(fd, "rb", buffering=0) as source:
        kind = os.fstat(fd).st_mode
        if not stat.S_ISFIFO(kind):
            raise ValueError("Use a named FIFO or pipe raw PCM on standard input")
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=CHUNK * 2)
        transport, _ = await loop.connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), source
        )
        try:
            yield reader
        finally:
            transport.close()


async def stream_voice(remote, open_capture, stopped, *, max_seconds=MAX_SECONDS):
    """Capture immediately; keep at most ~4 s of audio while the TV handshakes."""
    queue = asyncio.Queue(maxsize=64)

    async def producer(reader):
        remaining = int(max_seconds * BYTES_PER_SECOND)
        while remaining and not stopped.is_set():
            data = await reader.read(min(1024, remaining))
            if not data:
                break
            remaining -= len(data)
            await queue.put(data)  # Backpressure reaches the FIFO or ALSA subprocess.

    async def session():
        async with open_capture() as reader:
            task = asyncio.create_task(producer(reader))
            release = asyncio.create_task(stopped.wait())
            try:
                # Release during negotiation aborts without starting a late TV prompt.
                async def negotiate():
                    await remote.async_connect()
                    return await remote.start_voice(timeout=2)

                handshake = asyncio.create_task(negotiate())
                try:
                    done, _ = await asyncio.wait(
                        [handshake, release],
                        timeout=4,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if handshake not in done:
                        if release not in done:
                            raise TimeoutError("TV voice negotiation timed out")
                        return
                    stream = handshake.result()
                finally:
                    if not handshake.done():
                        handshake.cancel()
                        await asyncio.gather(handshake, return_exceptions=True)
                async with stream:
                    pending = bytearray()
                    start = time.monotonic()
                    sent = 0
                    while True:
                        if release.done() and not task.done():
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
                        if task.done() and not task.cancelled():
                            task.result()
                        if queue.empty() and task.done():
                            break
                        if queue.empty():
                            read = asyncio.create_task(queue.get())
                            try:
                                done, _ = await asyncio.wait(
                                    [read, task, release],
                                    return_when=asyncio.FIRST_COMPLETED,
                                )
                                if read in done:
                                    pending.extend(read.result())
                            finally:
                                if not read.done():
                                    read.cancel()
                                    await asyncio.gather(read, return_exceptions=True)
                        else:
                            pending.extend(queue.get_nowait())
                        while len(pending) >= CHUNK:
                            if not stream.send_chunk(bytes(pending[:CHUNK])):
                                raise OSError("TV closed the voice stream")
                            del pending[:CHUNK]
                            sent += CHUNK
                            # A prebuffer must not flood the TV's command transport.
                            delay = start + sent / BYTES_PER_SECOND - time.monotonic()
                            if delay > 0 and not release.done():
                                await asyncio.wait([release], timeout=delay)
                    if len(pending) % 2:
                        raise ValueError("Truncated 16-bit PCM sample")
                    if pending and not stream.send_chunk(bytes(pending)):
                        raise OSError("TV closed the voice stream")
            finally:
                task.cancel()
                release.cancel()
                await asyncio.gather(task, release, return_exceptions=True)

    deadline = asyncio.timeout(max_seconds)
    try:
        async with deadline:
            await session()
    except TimeoutError:
        if not deadline.expired():
            raise
    finally:
        remote.disconnect()


class VoiceController:
    def __init__(self, run):
        self.run = run
        self.task = None
        self.stop_event = None
        self.started_at_ms = time.time_ns() // 1_000_000
        self.legacy_last = (-1, False)
        self.last_press_by_source = {}
        self.last_boot_by_handset = {}
        self.active_press = None
        self.active_stamp = -1
        self.seen = {}
        self.last_error = None

    def control(self, action, stamp, event_id, press_id=None):
        if event_id in self.seen or stamp <= self.started_at_ms:
            return "duplicate_or_old"

        stopping = action == "stop"
        source = press_id.rsplit("_", 1)[0] if press_id else None
        if source is None:
            last_stamp, last_stopped = self.legacy_last
            if stamp < last_stamp or (stamp == last_stamp and last_stopped):
                return "duplicate_or_old"
        else:
            handset = source.split("_", 1)[0]
            current_boot, current_stamp = self.last_boot_by_handset.get(
                handset, (source, -1)
            )
            if current_boot != source and stamp <= current_stamp:
                return "duplicate_or_old"
            previous_press, _, previous_stopped = self.last_press_by_source.get(
                source, ("", -1, False)
            )
            if press_id < previous_press or (
                press_id == previous_press and (not stopping or previous_stopped)
            ):
                return "duplicate_or_old"

        now = time.time_ns() // 1_000_000
        self.seen = {
            ident: when for ident, when in self.seen.items() if now - when <= 2000
        }
        if len(self.seen) >= 512:
            return "rate_limited"
        self.seen[event_id] = stamp
        self.last_press_by_source = {
            key: state for key, state in self.last_press_by_source.items()
            if now - state[1] <= 2000 or (
                self.active_press is not None
                and self.active_press.startswith(key + "_")
            )
        }
        if source is None:
            self.legacy_last = (stamp, stopping)
        else:
            self.last_boot_by_handset = {
                key: state for key, state in self.last_boot_by_handset.items()
                if now - state[1] <= 2000
            }
            self.last_boot_by_handset[handset] = (source, max(stamp, current_stamp))
            self.last_press_by_source[source] = (press_id, stamp, stopping)

        previous = self.task
        active = previous and not previous.done() and not self.stop_event.is_set()
        # A later press or release from the same boot means the physical
        # button was released, even if that earlier release did not arrive.
        same_source = (
            self.active_press is None if source is None else
            self.active_press is not None and self.active_press.startswith(source + "_")
        )
        same_handset_after_reboot = (
            source is not None
            and self.active_press is not None
            and handset == self.active_press.split("_", 1)[0]
            and stamp > self.active_stamp
        )
        if stopping:
            if active and (same_source or same_handset_after_reboot):
                self.stop_event.set()
            return "stopping"
        if active:
            if source is None or not (same_source or same_handset_after_reboot):
                return "busy"
            self.stop_event.set()
        self.active_press = press_id
        self.active_stamp = stamp
        self.last_error = None
        stopped = self.stop_event = asyncio.Event()

        async def run():
            try:
                if previous:
                    await previous
                if not stopped.is_set():
                    await self.run(stopped)
            except Exception as exc:
                self.last_error = type(exc).__name__
                LOG.error("Voice session failed: %s", self.last_error)

        self.task = asyncio.create_task(run())
        return "starting"

    async def close(self):
        if self.task:
            self.stop_event.set()
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def application(controller, token, object_id):
    app = web.Application(client_max_size=1024)

    async def post(request):
        data = await read_request(request, token)
        if (
            set(data) - {"press_id"} != {"object_id", "event_id", "issued_at_ms"}
            or data["object_id"] != object_id
        ):
            raise web.HTTPBadRequest(text="Unconfigured target or fields")
        stamp, ident = data["issued_at_ms"], data["event_id"]
        press_id = data.get("press_id")
        if (
            type(stamp) is not int
            or not isinstance(ident, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ident)
            or ("press_id" in data and (
                not isinstance(press_id, str) or not PRESS_ID.fullmatch(press_id)
            ))
        ):
            raise web.HTTPBadRequest(text="Invalid event identity")
        age = time.time_ns() // 1_000_000 - stamp
        if not 0 <= age <= 2000:
            raise web.HTTPBadRequest(text="Stale event; check host clocks")
        return web.json_response(
            {"status": controller.control(request.match_info["action"], stamp, ident, press_id)}
        )

    async def cleanup(_):
        await controller.close()

    app.router.add_post("/v1/voice/{action:start|stop}", post)
    app.on_cleanup.append(cleanup)
    return app


def run_cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host", required=True, help="Explicit Android TV host on trusted network"
    )
    parser.add_argument(
        "--credentials", required=True, type=Path, help="Dedicated private directory"
    )
    forms = parser.add_subparsers(dest="operation", required=True)
    forms.add_parser("pair")
    for op in ("stream", "serve"):
        sub = forms.add_parser(op)
        inp = sub.add_mutually_exclusive_group(required=True)
        inp.add_argument(
            "--alsa-device", help="Local ALSA capture endpoint (from arecord -L)"
        )
        inp.add_argument(
            "--fifo", help="Path to existing private named pipe with raw S16_LE PCM"
        )
        if op == "stream":
            inp.add_argument(
                "--stdin", action="store_true", help="Read raw PCM from a pipe"
            )
        else:
            sub.add_argument("--object-id", required=True)
            http_options(sub, 8766)
    args = parser.parse_args()
    os.umask(0o077)
    directory = args.credentials.expanduser()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        parser.error("Credential directory must have permissions 0700")
    if args.operation == "pair":

        async def pair():
            tv = television(args.host, directory)
            try:
                await tv.async_generate_cert_if_missing()
                await asyncio.wait_for(tv.async_start_pairing(), 15)
                code = input("Enter the pairing code shown on this TV: ").strip()
                await asyncio.wait_for(tv.async_finish_pairing(code), 15)
            finally:
                tv.disconnect()

        asyncio.run(pair())
        return
    if not all((directory / name).is_file() for name in ["client.pem", "key.pem"]):
        parser.error("Pair the target first")
    if (directory / "key.pem").stat().st_mode & 0o077:
        parser.error("Private key must have permissions 0600")

    async def run(stopped):
        await stream_voice(
            television(args.host, directory), lambda: capture(args), stopped
        )

    if args.operation == "stream":
        asyncio.run(run(asyncio.Event()))
    else:
        controller = VoiceController(run)
        serve(
            application(
                controller, auth_token("SMART_REMOTE_VOICE_TOKEN"), args.object_id
            ),
            args,
        )


def main():
    with tempfile.NamedTemporaryFile(
        mode="w", dir="/tmp", prefix="smart-remote-voice-", suffix=".log", delete=False
    ) as log:
        handler = logging.StreamHandler(log)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        terminal = logging.StreamHandler(sys.stderr)
        terminal.setLevel(logging.ERROR)
        LOG.addHandler(handler)
        LOG.addHandler(terminal)
        LOG.setLevel(logging.INFO)
        started = time.monotonic()
        try:
            print(f"Voice bridge starting. Log: {log.name}", file=sys.stderr)
            LOG.info("Voice bridge starting")
            run_cli()
        except BaseException as exc:
            LOG.error("Voice bridge exited with %s", type(exc).__name__)
            raise
        finally:
            LOG.info("Voice bridge finished after %.2f seconds", time.monotonic() - started)
            print(f"Voice bridge finished. Log: {log.name}", file=sys.stderr)
            LOG.removeHandler(handler)
            LOG.removeHandler(terminal)
            handler.close()
            terminal.close()


if __name__ == "__main__":
    main()
