"""Authenticated relative mouse for an explicitly bound Linux or Android host."""

import argparse
import asyncio
import logging
import os
import re
import sqlite3
import time

from aiohttp import web

from .common import auth_token, http_options, read_request, serve


IEEE = re.compile(r"(?:[0-9a-f]{2}:){7}[0-9a-f]{2}")
ACTIONS = {"pointer_delta", "pointer_click", "pointer_context", "scroll"}
_LOGGER = logging.getLogger(__name__)


class LinuxMouse:
    def __init__(self):
        from evdev import UInput, ecodes as e

        self.codes = e
        self.device = UInput(
            {
                e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL],
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT],
            },
            name="Smart Remote v2 pointer",
        )

    def emit(self, action, x, y):
        e, dev = self.codes, self.device
        if action in {"pointer_click", "pointer_context"}:
            button = e.BTN_LEFT if action == "pointer_click" else e.BTN_RIGHT
            dev.write(e.EV_KEY, button, 1)
            dev.syn()
            dev.write(e.EV_KEY, button, 0)
        elif action == "pointer_delta":
            dev.write(e.EV_REL, e.REL_X, x)
            dev.write(e.EV_REL, e.REL_Y, y)
        else:
            dev.write(e.EV_REL, e.REL_HWHEEL, x)
            dev.write(e.EV_REL, e.REL_WHEEL, -y)
        dev.syn()

    def close(self):
        self.device.close()


class Pointer:
    def __init__(self, ieee, database, mouse, clock=None):
        if not IEEE.fullmatch(ieee):
            raise ValueError(
                "Expected a lowercase colon-delimited handset IEEE address"
            )
        self.ieee, self.mouse = ieee, mouse
        self.clock = clock or (lambda: time.time_ns() // 1_000_000)
        self.db = sqlite3.connect(database)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS states (ieee TEXT, session INTEGER, seq INTEGER, active INTEGER, PRIMARY KEY(ieee,session))"
        )
        self.pending = self.timer = None
        self.output_failed = False
        self.closed = False

    def accept(self, body):
        if self.output_failed or self.closed:
            raise OSError("Pointer output failed; restart after restoring the target")
        if set(body) != {"event_id", "action", "x", "y", "expires_at_ms"}:
            raise ValueError("Unexpected pointer fields")
        action, x, y = body["action"], body["x"], body["y"]
        if (
            not isinstance(action, str)
            or action not in ACTIONS
            or any(type(n) is not int for n in (x, y, body["expires_at_ms"]))
        ):
            raise ValueError("Invalid action or integer fields")
        limit = 127 if action == "pointer_delta" else 10 if action == "scroll" else 0
        if abs(x) > limit or abs(y) > limit:
            raise ValueError("Pointer displacement exceeds allowed range")
        event = body["event_id"]
        if not isinstance(event, str) or len(event) > 48:
            raise ValueError("Invalid event identifier")
        fields = event.split("/")
        if (
            len(fields) != 3
            or fields[0] != self.ieee
            or any(not re.fullmatch(r"[1-9][0-9]{0,9}", s) for s in fields[1:])
        ):
            raise ValueError("Invalid event identity")
        session, seq = map(int, fields[1:])
        if max(session, seq) > 0xFFFFFFFF:
            raise ValueError("Event identifier out of range")
        expires = body["expires_at_ms"]
        remaining = expires - self.clock()
        if remaining <= 0:
            return "expired"
        if remaining > (100 if action in {"pointer_delta", "scroll"} else 600):
            raise ValueError("Expiry outside action window")
        # Commit before clicking. A process crash can lose an action, but a retry cannot repeat it.
        with self.db:
            row = self.db.execute(
                "SELECT seq, active FROM states WHERE ieee=? AND session=?",
                (self.ieee, session),
            ).fetchone()
            if row and (not row[1] or seq <= row[0]):
                return "duplicate_or_old"
            if not row:
                if self.db.execute("SELECT count(*) FROM states").fetchone()[0] >= 4096:
                    raise ValueError(
                        "Session history full; rotate the store during maintenance"
                    )
                self.db.execute("UPDATE states SET active=0 WHERE ieee=?", (self.ieee,))
                self.db.execute(
                    "INSERT INTO states VALUES (?,?,?,1)", (self.ieee, session, seq)
                )
            else:
                self.db.execute(
                    "UPDATE states SET seq=? WHERE ieee=? AND session=?",
                    (seq, self.ieee, session),
                )
        # Latest motion wins. A discrete event invalidates earlier pending motion.
        self.pending = None
        if self.clock() >= expires:
            return "expired"
        if action == "pointer_delta":
            self.pending = (action, x, y, expires)
            if self.timer is None:
                self.timer = asyncio.get_running_loop().call_later(0.008, self.flush)
            return "queued"
        try:
            self.mouse.emit(action, x, y)
        except OSError:
            self.output_failed = True
            raise
        return "applied"

    def flush(self):
        self.timer = None
        item, self.pending = self.pending, None
        if item and self.clock() < item[3]:
            try:
                self.mouse.emit(*item[:3])
            except OSError:
                self.output_failed = True
                _LOGGER.error("Pointer output disconnected; queued motion was discarded")

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.timer:
            self.timer.cancel()
        self.pending = None
        self.db.close()
        self.mouse.close()


def application(pointer, token):
    app = web.Application(client_max_size=1024)

    async def post(request):
        body = await read_request(request, token)
        try:
            return web.json_response({"status": pointer.accept(body)})
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        except OSError as exc:
            raise web.HTTPServiceUnavailable(text="Pointer output unavailable") from exc

    async def cleanup(_):
        pointer.close()

    app.router.add_post("/v1/pointer", post)
    app.on_cleanup.append(cleanup)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ieee", required=True)
    parser.add_argument("--backend", choices=("linux", "scrcpy"), default="linux")
    parser.add_argument("--adb-serial", help="Explicit authorized device from adb devices")
    parser.add_argument("--scrcpy-server", help="Verified scrcpy-server-v5.0.1 artifact path")
    parser.add_argument("--adb", default="adb", help="Android Platform Tools adb executable")
    parser.add_argument(
        "--state",
        required=True,
        help="Private persistent SQLite file for replay protection",
    )
    http_options(parser, 8765)
    args = parser.parse_args()
    os.umask(0o077)
    token = auth_token("SMART_REMOTE_POINTER_TOKEN")
    if args.backend == "scrcpy":
        from .scrcpy_mouse import ScrcpyMouse

        if not args.adb_serial or not args.scrcpy_server:
            parser.error("scrcpy needs --adb-serial and --scrcpy-server")
        mouse = ScrcpyMouse(args.adb_serial, args.scrcpy_server, args.adb)
    else:
        if args.adb_serial or args.scrcpy_server:
            parser.error("ADB options require --backend scrcpy")
        mouse = LinuxMouse()
    try:
        driver = Pointer(args.ieee, args.state, mouse)
    except BaseException:
        mouse.close()
        raise
    try:
        serve(application(driver, token), args)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
