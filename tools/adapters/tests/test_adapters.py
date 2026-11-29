import asyncio
import contextlib
import tempfile
import time
import unittest

from aiohttp.test_utils import TestClient, TestServer

from tools.adapters import pointer, voice


IEEE = "02:00:00:00:00:00:00:01"
TOKEN = "a" * 32


class Mouse:
    def __init__(self):
        self.events = []

    def emit(self, *args):
        self.events.append(args)

    def close(self):
        pass


class PointerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1000
        self.mouse = Mouse()
        self.db = self.tmp.name + "/history.sqlite"
        self.driver = pointer.Pointer(IEEE, self.db, self.mouse, lambda: self.now)
        self.http = TestClient(TestServer(pointer.application(self.driver, TOKEN)))
        await self.http.start_server()

    async def asyncTearDown(self):
        await self.http.close()
        self.tmp.cleanup()

    def data(self, seq=1, session=4, action="pointer_delta", x=4, y=-2):
        return dict(
            event_id=f"{IEEE}/{session}/{seq}",
            action=action,
            x=x,
            y=y,
            expires_at_ms=self.now + 100,
        )

    async def test_authenticated_bounded_web_route(self):
        body = self.data()
        for headers, update, code in [
            ({}, {}, 401),
            ({"Authorization": "Bearer " + TOKEN}, {"action": "type_text"}, 400),
            ({"Authorization": "Bearer " + TOKEN}, {"x": 99999}, 400),
            ({"Authorization": "Bearer " + TOKEN}, {"x": True}, 400),
            ({"Authorization": "Bearer " + TOKEN}, {"event_id": "unexpected/1/1"}, 400),
            ({"Authorization": "Bearer " + TOKEN}, {"expires_at_ms": 9000}, 400),
            ({"Authorization": "Bearer " + TOKEN}, {"extra": "a" * 1500}, 413),
        ]:
            response = await self.http.post(
                "/v1/pointer", json=body | update, headers=headers
            )
            self.assertEqual(response.status, code)
        self.assertEqual(self.mouse.events, [])

    async def test_latest_only_drop_stale_and_discrete(self):
        self.assertEqual(self.driver.accept(self.data()), "queued")
        self.driver.accept(self.data(2, x=6))
        await asyncio.sleep(0.02)
        self.assertEqual(self.mouse.events, [("pointer_delta", 6, -2)])
        self.driver.accept(self.data(3))
        self.now += 200
        await asyncio.sleep(0.02)
        self.assertEqual(len(self.mouse.events), 1)
        click = self.data(4, action="pointer_click", x=0, y=0)
        self.assertEqual(self.driver.accept(click), "applied")
        self.assertEqual(self.driver.accept(click), "duplicate_or_old")
        self.assertEqual(
            self.driver.accept(self.data(5) | {"expires_at_ms": self.now}), "expired"
        )
        self.assertEqual(len(self.mouse.events), 2)
        self.driver.accept(self.data(1, session=5, action="scroll", x=0, y=1))
        self.assertEqual(
            self.driver.accept(self.data(6, session=4)), "duplicate_or_old"
        )
        reopen = pointer.Pointer(IEEE, self.db, Mouse(), lambda: self.now)
        try:
            self.assertEqual(reopen.accept(self.data(8, session=4)), "duplicate_or_old")
            self.assertEqual(reopen.accept(self.data(1, session=5)), "duplicate_or_old")
        finally:
            reopen.close()


class Stream:
    def __init__(self):
        self.chunks = []
        self.ended = False

    def send_chunk(self, chunk):
        self.chunks.append(chunk)
        return True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self.ended = True


class TV:
    def __init__(self):
        self.stream = Stream()
        self.connect_gate = asyncio.Event()
        self.connect_gate.set()
        self.start = asyncio.Event()
        self.disconnected = False

    async def async_connect(self):
        await self.connect_gate.wait()

    async def start_voice(self, timeout):
        self.start.set()
        return self.stream

    def disconnect(self):
        self.disconnected = True


@contextlib.asynccontextmanager
async def source(reader):
    yield reader


async def first_stamp_after_startup(manager):
    stamp = manager.started_at_ms + 1
    while time.time_ns() // 1_000_000 < stamp:
        await asyncio.sleep(0)
    return stamp


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_chunks_partial_tail_and_byte_limit(self):
        for n, limit, expected in [
            (voice.CHUNK + 242, 0.8, [voice.CHUNK, 242]),
            (40000, 0.1, [1600]),
        ]:
            reader = asyncio.StreamReader()
            data = b"ab" * (n // 2)
            reader.feed_data(data)
            reader.feed_eof()
            tv = TV()
            await voice.stream_voice(
                tv, lambda: source(reader), asyncio.Event(), max_seconds=limit
            )
            self.assertEqual(list(map(len, tv.stream.chunks)), expected)
            self.assertEqual(b"".join(tv.stream.chunks), data[: sum(expected)])
            self.assertTrue(tv.disconnected and tv.stream.ended)

    async def test_stop_flush_and_cancel_handshake(self):
        for pending in [False, True]:
            tv = TV()
            if pending:
                tv.connect_gate.clear()
            reader = asyncio.StreamReader()
            reader.feed_data(b"ab" * 300)
            stop = asyncio.Event()
            task = asyncio.create_task(
                voice.stream_voice(tv, lambda: source(reader), stop)
            )
            if not pending:
                await tv.start.wait()
            await asyncio.sleep(0.01)
            stop.set()
            await asyncio.wait_for(task, 0.4)
            self.assertTrue(tv.disconnected)
            self.assertEqual(tv.stream.chunks, [] if pending else [b"ab" * 300])
            self.assertEqual(tv.stream.ended, not pending)

    async def test_alignment_and_cancellation_close(self):
        tv = TV()
        reader = asyncio.StreamReader()
        reader.feed_data(b"z")
        reader.feed_eof()
        with self.assertRaises(ValueError):
            await voice.stream_voice(tv, lambda: source(reader), asyncio.Event())
        self.assertTrue(tv.stream.ended and tv.disconnected)
        tv = TV()
        task = asyncio.create_task(
            voice.stream_voice(
                tv, lambda: source(asyncio.StreamReader()), asyncio.Event()
            )
        )
        await tv.start.wait()
        await asyncio.sleep(0.01)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(tv.disconnected and tv.stream.ended)

    async def test_http_control_stale_identity_and_replay(self):
        runs = []

        async def run(stopped):
            runs.append(1)
            await stopped.wait()

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            stamp = await first_stamp_after_startup(manager)
            body = dict(
                event_id="only_event_1", issued_at_ms=stamp, object_id="example_tv"
            )
            url = "/v1/voice/start"
            self.assertEqual((await client.post(url, json=body)).status, 401)
            headers = {"Authorization": "Bearer " + TOKEN}
            self.assertEqual(
                (
                    await client.post(
                        url, json=body | {"issued_at_ms": stamp - 3000}, headers=headers
                    )
                ).status,
                400,
            )
            self.assertEqual(
                (
                    await client.post(
                        url, json=body | {"object_id": "other"}, headers=headers
                    )
                ).status,
                400,
            )
            self.assertEqual(
                (await (await client.post(url, json=body, headers=headers)).json())[
                    "status"
                ],
                "starting",
            )
            resp = await client.post(
                "/v1/voice/stop",
                json=body | {"event_id": "only_event_2"},
                headers=headers,
            )
            self.assertEqual((await resp.json())["status"], "stopping")
            self.assertEqual(
                (await (await client.post(url, json=body, headers=headers)).json())[
                    "status"
                ],
                "duplicate_or_old",
            )
            self.assertEqual(runs, [1])

    async def test_release_before_press_cannot_open_mic_but_repress_can(self):
        captures = []

        async def run(stopped):
            @contextlib.asynccontextmanager
            async def microphone():
                captures.append(stopped)
                yield asyncio.StreamReader()

            await voice.stream_voice(TV(), microphone, stopped)

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            stamp = await first_stamp_after_startup(manager)
            headers = {"Authorization": "Bearer " + TOKEN}

            async def post(action, event_id, press_number):
                response = await client.post(
                    f"/v1/voice/{action}", headers=headers,
                    json=dict(
                        event_id=event_id, issued_at_ms=stamp, object_id="example_tv",
                        press_id=f"0200000000000001_00000007_{press_number:08x}",
                    ),
                )
                self.assertEqual(response.status, 200)
                return (await response.json())["status"]

            self.assertEqual(await post("stop", "release_first", 1), "stopping")
            self.assertEqual(await post("start", "delayed_start", 1), "duplicate_or_old")
            self.assertEqual(captures, [])
            self.assertEqual(await post("start", "new_press", 3), "starting")
            self.assertEqual(await post("stop", "duplicate_release", 1), "duplicate_or_old")
            self.assertEqual(len(captures), 1)
            self.assertFalse(captures[0].is_set())
            self.assertEqual(await post("stop", "new_release", 3), "stopping")
            self.assertEqual(await post("start", "rapid_repress", 5), "starting")
            async with asyncio.timeout(1):
                while len(captures) < 2:
                    await asyncio.sleep(0)
            self.assertFalse(captures[1].is_set())

    async def test_legacy_release_wins_same_millisecond_tie(self):
        captures = []

        async def run(stopped):
            captures.append(stopped)
            await stopped.wait()

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            body = dict(issued_at_ms=await first_stamp_after_startup(manager),
                        object_id="example_tv")
            headers = {"Authorization": "Bearer " + TOKEN}
            await client.post("/v1/voice/stop", json=body | {"event_id": "legacy_stop"}, headers=headers)
            delayed = await client.post(
                "/v1/voice/start", json=body | {"event_id": "legacy_start"}, headers=headers
            )
            self.assertEqual((await delayed.json())["status"], "duplicate_or_old")
            self.assertEqual(captures, [])

    async def test_new_bridge_rejects_pending_press_from_before_restart(self):
        captures = []

        async def run(stopped):
            captures.append(stopped)
            await stopped.wait()

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            headers = {"Authorization": "Bearer " + TOKEN}
            response = await client.post(
                "/v1/voice/start", headers=headers,
                json=dict(
                    object_id="example_tv", event_id="queued_before_restart",
                    issued_at_ms=manager.started_at_ms,
                    press_id="0200000000000001_00000007_00000001",
                ),
            )
            self.assertEqual((await response.json())["status"], "duplicate_or_old")
            self.assertEqual(captures, [])

    async def test_old_boot_cannot_open_after_new_boot_releases(self):
        captures = []

        async def run(stopped):
            captures.append(stopped)
            await stopped.wait()

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            headers = {"Authorization": "Bearer " + TOKEN}
            stamp = manager.started_at_ms + 4
            while time.time_ns() // 1_000_000 < stamp:
                await asyncio.sleep(0)

            async def post(action, event_id, boot, issued):
                response = await client.post(
                    f"/v1/voice/{action}", headers=headers,
                    json=dict(
                        object_id="example_tv", event_id=event_id, issued_at_ms=issued,
                        press_id=f"0200000000000001_{boot:08x}_00000001",
                    ),
                )
                self.assertEqual(response.status, 200)
                return (await response.json())["status"]

            self.assertEqual(await post("start", "new_boot_start", 8, stamp - 1), "starting")
            self.assertEqual(await post("stop", "new_boot_stop", 8, stamp), "stopping")
            self.assertEqual(
                await post("start", "late_old_boot_start", 7, stamp - 3),
                "duplicate_or_old",
            )
            self.assertEqual(len(captures), 1)

    async def test_new_boot_release_stops_only_the_same_handset(self):
        captures = []

        async def run(stopped):
            captures.append(stopped)
            await stopped.wait()

        manager = voice.VoiceController(run)
        async with TestClient(
            TestServer(voice.application(manager, TOKEN, "example_tv"))
        ) as client:
            headers = {"Authorization": "Bearer " + TOKEN}
            stamp = manager.started_at_ms + 4
            while time.time_ns() // 1_000_000 < stamp:
                await asyncio.sleep(0)

            async def post(action, event_id, handset, boot, issued):
                response = await client.post(
                    f"/v1/voice/{action}", headers=headers,
                    json=dict(
                        object_id="example_tv", event_id=event_id, issued_at_ms=issued,
                        press_id=f"{handset:016x}_{boot:08x}_00000001",
                    ),
                )
                self.assertEqual(response.status, 200)
                return (await response.json())["status"]

            self.assertEqual(await post("start", "boot_a_start", 1, 7, stamp - 3), "starting")
            self.assertEqual(await post("stop", "other_handset_stop", 2, 8, stamp), "stopping")
            self.assertEqual(len(captures), 1)
            self.assertFalse(captures[0].is_set())
            self.assertEqual(await post("stop", "boot_b_stop", 1, 8, stamp), "stopping")
            self.assertTrue(captures[0].is_set())
            self.assertEqual(
                await post("stop", "late_boot_a_stop", 1, 7, stamp - 2), "duplicate_or_old"
            )
            self.assertEqual(
                await post("start", "late_boot_b_start", 1, 8, stamp), "duplicate_or_old"
            )
            self.assertEqual(len(captures), 1)

    async def test_duration_cap_ends_normally_without_hiding_other_timeouts(self):
        tv = TV()
        reader = asyncio.StreamReader()
        await voice.stream_voice(tv, lambda: source(reader), asyncio.Event(), max_seconds=0.05)
        self.assertTrue(tv.disconnected and tv.stream.ended)

        class TimedOutTV(TV):
            async def start_voice(self, timeout):
                raise TimeoutError("transport timed out")

        failure = TimedOutTV()
        with self.assertRaisesRegex(TimeoutError, "transport timed out"):
            await voice.stream_voice(failure, lambda: source(reader), asyncio.Event())
        self.assertTrue(failure.disconnected)
