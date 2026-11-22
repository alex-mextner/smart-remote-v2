"""Small authenticated HA WebSocket RPC client, shared by scene and pose tools."""

import asyncio
import ipaddress
import math
import re
from urllib.parse import urlsplit, urlunsplit

import aiohttp


class HAError(RuntimeError):
    def __init__(self, code):
        # Server text can contain private entity names. Keep error output categorical.
        self.code = str(code)
        super().__init__(self.code)


def websocket_url(url):
    value = urlsplit(url)
    if value.scheme not in {"https", "http", "wss", "ws"} or not value.hostname:
        raise ValueError("Supply an absolute Home Assistant HTTP(S) or WebSocket URL")
    if value.username or value.password or value.query or value.fragment:
        raise ValueError("Credentials, query strings and fragments do not belong in the URL")
    try:
        loopback = ipaddress.ip_address(value.hostname).is_loopback
    except ValueError:
        loopback = value.hostname == "localhost"
    if value.scheme in {"http", "ws"} and not loopback:
        raise ValueError("Use verified TLS for non-loopback Home Assistant connections")
    path = value.path.rstrip("/")
    if path.endswith("/api/websocket"):
        endpoint = path
    else:
        endpoint = path + "/api/websocket"
    return urlunsplit(("wss" if value.scheme in {"https", "wss"} else "ws",
                       value.netloc, endpoint, "", ""))


class HAClient:
    """One sequential RPC connection. Timeout closes it; commands are not retried.

    Scene edits must preserve CAS conflicts for the caller. Pose publishers may
    reconnect and send a newly evaluated measurement, never a buffered old one.
    """

    def __init__(self, url, token, *, timeout_s=2.0):
        self.url = websocket_url(url)
        if not isinstance(token, str) or not token or any(c.isspace() for c in token):
            raise ValueError("Supply a nonempty access token")
        if type(timeout_s) not in (int,float) or not .05 <= timeout_s <= 10:
            raise ValueError("invalid RPC timeout")
        self._token, self.timeout_s = token, timeout_s
        self._session = self._ws = None
        self._seq = 0
        self._lock = asyncio.Lock()

    async def __aenter__(self):
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout_s))
        try:
            async with asyncio.timeout(self.timeout_s):
                self._ws = await self._session.ws_connect(self.url, max_msg_size=1_100_000, heartbeat=15)
                hello = await self._ws.receive_json()
                if hello.get("type") != "auth_required":
                    raise HAError("unexpected_auth_state")
                await self._ws.send_json({"type":"auth", "access_token":self._token})
                result = await self._ws.receive_json()
                if result.get("type") != "auth_ok":
                    raise HAError("authentication_failed")
            return self
        except BaseException:
            await self.close()
            raise

    async def close(self):
        if self._ws is not None:
            await self._ws.close(); self._ws = None
        if self._session is not None:
            await self._session.close(); self._session = None

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def call(self, command_type, **fields):
        if "id" in fields or "type" in fields:
            raise ValueError("RPC envelope fields are reserved")
        async with self._lock:
            if self._ws is None or self._ws.closed:
                raise HAError("connection_closed")
            self._seq += 1
            try:
                async with asyncio.timeout(self.timeout_s):
                    await self._ws.send_json(dict(fields, type=command_type, id=self._seq))
                    response = await self._ws.receive_json()
                    if response.get("type") != "result" or response.get("id") != self._seq:
                        raise HAError("unexpected_rpc_response")
                    if response.get("success") is not True:
                        raise HAError(response.get("error", {}).get("code", "command_failed"))
                    return response.get("result")
            except HAError as error:
                if error.code == "unexpected_rpc_response": await self.close()
                raise
            except BaseException:
                await self.close()
                raise


def position_command(estimate, ieee, *, now_s, wall_now_s=None):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){7}[0-9a-fA-F]{2}", ieee):
        raise ValueError("An explicit paired IEEE address is required")
    if estimate.get("eligible") is not True or estimate.get("synthetic") is not False:
        raise ValueError("Only eligible physical estimates may be sent to Home Assistant")
    expires = estimate.get("generated_at_s", estimate["timestamp"]) + estimate["valid_for_s"]
    remaining = expires-now_s
    if not math.isfinite(remaining) or not 0 < remaining <= .5:
        raise ValueError("position estimate expired")
    position = estimate["position_m"]
    if len(position) != 3 or not all(type(v) in (int,float) and math.isfinite(v) for v in position):
        raise ValueError("position must be finite XYZ")
    accuracy = estimate["accuracy_m"]
    if type(accuracy) not in (int,float) or not math.isfinite(accuracy) or not 0 < accuracy <= .25:
        raise ValueError("position error exceeds pointing budget")
    command = {"ieee":ieee.lower(), "position_m":position, "frame_id":estimate["frame_id"],
               "accuracy_m":accuracy, "valid_for_s":remaining}
    if wall_now_s is not None:
        if not math.isfinite(wall_now_s): raise ValueError("invalid wall clock")
        command["expires_at_unix_ms"] = int((wall_now_s+remaining)*1000)
    return command
