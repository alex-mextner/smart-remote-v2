"""Common HTTP limits for explicitly configured local adapter services."""

import asyncio
import hmac
import json
import os
import ssl

from aiohttp import web


def auth_token(name):
    token = os.environ.get(name, "")
    if len(token) < 32 or not token.isascii() or any(ch.isspace() for ch in token):
        raise ValueError(
            f"Set {name} to a random ASCII token of at least 32 characters"
        )
    return token


async def read_request(request, token):
    expected = ("Bearer " + token).encode()
    provided = request.headers.get("Authorization", "").encode()
    if not hmac.compare_digest(expected, provided):
        raise web.HTTPUnauthorized()
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        async with asyncio.timeout(0.5):
            value = await request.json()
    except (ValueError, UnicodeError, TimeoutError) as exc:
        raise web.HTTPBadRequest(text="Invalid or slow JSON request") from exc
    if not isinstance(value, dict):
        raise web.HTTPBadRequest(text="Expected a JSON object")
    return value


def http_options(parser, port):
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=port)
    parser.add_argument("--tls-cert")
    parser.add_argument("--tls-key")


def serve(app, args):
    context = None
    if args.tls_cert or args.tls_key:
        if not args.tls_cert or not args.tls_key:
            raise ValueError("Supply both --tls-cert and --tls-key")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(args.tls_cert, args.tls_key)
    elif args.bind not in {"127.0.0.1", "::1"}:
        raise ValueError(
            "Use TLS for a non-loopback bind, or proxy a loopback listener"
        )
    web.run_app(
        app,
        host=args.bind,
        port=args.port,
        ssl_context=context,
        backlog=16,
        handler_cancellation=True,
        access_log=None,
    )
