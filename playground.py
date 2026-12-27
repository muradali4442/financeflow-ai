"""Loopback-only portfolio demo. No filesystem-backed business data or credentials."""

import json
import os
import secrets
import threading
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Route
from starlette.concurrency import iterate_in_threadpool

import investigation as lab

LOCAL = os.getenv("PLAYGROUND_OLLAMA") == "1"
lock = threading.Lock()
tickets = {}
slots = threading.BoundedSemaphore(2)


def issue(end):
    now = time.monotonic()
    key = secrets.token_urlsafe(24)
    with lock:
        for ticket, (until, _) in list(tickets.items()):
            if until <= now or len(tickets) >= 256:
                tickets.pop(ticket, None)
        tickets[key] = (now + 600, end["result"])
    return key


def decide(key, choice):
    if not isinstance(key, str) or choice not in ("approve", "return"):
        raise ValueError()
    with lock:
        saved = tickets.pop(key, None)
    if not saved or saved[0] <= time.monotonic():
        raise ValueError()
    return dict(result=saved[1], decision=choice, external_writes=0)


async def home(request):
    return FileResponse(Path(__file__).with_name("playground.html"))


async def cases(request):
    return JSONResponse(dict(cases=lab.SCENARIOS, ollama=LOCAL, model=lab.MODEL))


async def stream(case):
    try:
        async for event in iterate_in_threadpool(lab.run(case)):
            if event["tool"] == "done":
                event["ticket"] = issue(event)
            yield json.dumps(event) + "\n"
    except Exception:
        yield (
            json.dumps(
                dict(tool="error", detail="Investigation stopped. No action was taken.")
            )
            + "\n"
        )
    finally:
        slots.release()


async def post(request: Request):
    try:
        if (
            request.headers.get("content-type") != "application/json"
            or not 1 <= int(request.headers.get("content-length", "0")) <= 2048
        ):
            return JSONResponse(
                {"error": "Expected a small JSON body"}, status_code=400
            )
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError()
        if request.url.path == "/decision":
            return JSONResponse(decide(data["ticket"], data["choice"]))
        if data.get("model") and not LOCAL:
            raise ValueError()
        case = lab.inputs(
            data["case"],
            data.get("payments"),
            data.get("outage") is True,
            data.get("model") is True,
        )
    except (ValueError, TypeError, KeyError):
        return JSONResponse(
            {
                "error": "Invalid input or expired decision. Check the amounts and run again."
            },
            status_code=400,
        )
    if not slots.acquire(False):
        return JSONResponse(
            {"error": "Both slots are in use. Try again shortly."}, status_code=429
        )
    return StreamingResponse(stream(case), media_type="application/x-ndjson")


web = Starlette(
    routes=[
        Route("/", home),
        Route("/health", lambda request: JSONResponse({"ok": True})),
        Route("/scenarios", cases),
        Route("/run", post, methods=["POST"]),
        Route("/decision", post, methods=["POST"]),
    ]
)


async def local_only(request, call_next):
    host = request.headers.get("host")
    if host not in ("127.0.0.1:8790", "localhost:8790") or request.headers.get(
        "origin"
    ) not in (None, "http://" + host):
        return JSONResponse({"error": "Local demo only"}, status_code=403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        }
    )
    return response


web.add_middleware(BaseHTTPMiddleware, dispatch=local_only)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(web, host="127.0.0.1", port=8790)
