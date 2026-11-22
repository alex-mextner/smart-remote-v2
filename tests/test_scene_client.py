"""Actual loopback WebSocket tests for the generic HA scene/pose client."""

import asyncio
import unittest
from aiohttp import web

from tools.fusion_bridge.ha import HAClient, HAError, position_command, websocket_url


class HAClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.received = []
        self.responses = []
        self.sockets = []

        async def websocket(request):
            ws = web.WebSocketResponse(); await ws.prepare(request); self.sockets.append(ws)
            await ws.send_json({"type":"auth_required", "ha_version":"test"})
            auth = await ws.receive_json()
            if auth != {"type":"auth", "access_token":"test-secret-not-real"}:
                await ws.send_json({"type":"auth_invalid"}); await ws.close(); return ws
            await ws.send_json({"type":"auth_ok", "ha_version":"test"})
            async for message in ws:
                payload = message.json(); self.received.append(payload)
                reply = self.responses.pop(0) if self.responses else {"success":True, "result":{"revision":7}}
                await ws.send_json(dict(reply, id=payload["id"], type="result"))
            return ws

        app = web.Application(); app.router.add_get('/api/websocket', websocket)
        self.runner = web.AppRunner(app); await self.runner.setup()
        self.site = web.TCPSite(self.runner, '127.0.0.1', 0); await self.site.start()
        self.url = f'http://127.0.0.1:{self.site._server.sockets[0].getsockname()[1]}'

    async def asyncTearDown(self):
        for ws in self.sockets: await ws.close()
        await self.runner.cleanup()

    async def test_authentication_and_cas_error_remain_visible(self):
        self.responses = [dict(success=False, error={"code":"revision_conflict", "message":"stale"})]
        async with HAClient(self.url, "test-secret-not-real") as client:
            with self.assertRaises(HAError) as cm:
                await client.call("spatial_scene/replace", scene={"revision":6}, expected_revision=6)
            self.assertEqual(cm.exception.code, "revision_conflict")
            self.assertEqual(await client.call("spatial_scene/get"), {"revision":7})
        self.assertEqual([r['id'] for r in self.received], [1,2])
        self.assertEqual(self.received[0]['expected_revision'], 6)

    async def test_authentication_failure_never_sends_a_command(self):
        with self.assertRaises(HAError):
            async with HAClient(self.url, "wrong-token") as client:
                await client.call("spatial_scene/get")
        self.assertEqual(self.received, [])

    def test_remote_plaintext_and_embedded_credentials_are_rejected(self):
        with self.assertRaises(ValueError): websocket_url("http://ha.example")
        with self.assertRaises(ValueError): websocket_url("https://user:pass@ha.example")
        self.assertEqual(websocket_url("https://ha.example"), "wss://ha.example/api/websocket")

    def test_synthetic_ineligible_and_expired_pose_never_produce_live_command(self):
        out = {"eligible":True,"synthetic":False,"timestamp":10.0,"position_m":[1,2,3],
               "frame_id":"room:demo","accuracy_m":.2,"valid_for_s":.1}
        command = position_command(out, "00:11:22:33:44:55:66:77", now_s=10.02)
        self.assertAlmostEqual(command['valid_for_s'], .08)
        for patch in ({"synthetic":True},{"eligible":False},{"timestamp":8.}):
            with self.assertRaises(ValueError):
                position_command(dict(out, **patch), "00:11:22:33:44:55:66:77", now_s=10.02)


if __name__ == '__main__': unittest.main()
