"""pairing.py: a WebRTC signalling relay on the hub. Two peers that know the same pairing code meet in one room,
swap their offer and answer, then talk to each other directly; the hub is out of it after that.

Nat, 2026-12-01: "we just open signalling server and join?" The NC28 Skin Studio (dustboy-skin-studio) pairs a
browser page with an AI agent's MCP server this way. The room is a hash of the code and every message is AES-GCM
ciphertext keyed by the code (studio/src/lib/peer.js), so the hub never sees an offer, an address or a byte of the
session. Rooms live in memory only: the last 8 messages, gone 10 minutes after the last one. Nothing is written.

HTTP long-poll, so the hub needs no websocket library:
  POST /signal/<room>?from=<id>                    body: one message (text, at most 16 KB)  ->  {"seq": n}
  GET  /signal/<room>?after=<n>&not=<id>&wait=25   ->  {"seq": last, "msgs": [{"seq", "data"}]}  (waits for one)
Open without a token on the hub's own addresses (loopback, tailnet); the public tunnel host does not show it.
"""
import asyncio
import re
import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

ROOM = re.compile(r"^[a-f0-9]{32}$")
KEEP, MAX_BYTES, IDLE_S, MAX_ROOMS, MAX_WAIT_S = 8, 16384, 600, 256, 25.0
CORS = {"access-control-allow-origin": "*", "access-control-allow-methods": "GET, POST, OPTIONS",
        "access-control-allow-headers": "content-type", "access-control-allow-private-network": "true",
        "cache-control": "no-store"}


class Room:
    def __init__(self) -> None:
        self.msgs: list[tuple[int, str, str]] = []   # (seq, sender, data)
        self.seq = 0
        self.touched = time.monotonic()
        self.changed = asyncio.Event()


rooms: dict[str, Room] = {}


def sweep(now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    for k in [k for k, r in rooms.items() if now - r.touched > IDLE_S]:
        del rooms[k]


def router() -> APIRouter:
    r = APIRouter()

    @r.options("/signal/{room}")
    async def preflight(room: str) -> Response:
        return Response(status_code=204, headers=CORS)

    @r.post("/signal/{room}")
    async def post(room: str, request: Request, sender: str = Query("", alias="from", max_length=64)) -> Response:
        if not ROOM.match(room):
            return JSONResponse({"error": "room: 32 hex characters"}, status_code=404, headers=CORS)
        body = await request.body()
        if not body or len(body) > MAX_BYTES:
            return JSONResponse({"error": f"one message of 1..{MAX_BYTES} bytes"}, status_code=413, headers=CORS)
        sweep()
        if room not in rooms and len(rooms) >= MAX_ROOMS:
            return JSONResponse({"error": "too many rooms open"}, status_code=429, headers=CORS)
        rm = rooms.setdefault(room, Room())
        rm.seq += 1
        rm.msgs = (rm.msgs + [(rm.seq, sender, body.decode("utf-8", "replace"))])[-KEEP:]
        rm.touched = time.monotonic()
        rm.changed.set()
        rm.changed = asyncio.Event()   # the next waiters wait for the next message
        return JSONResponse({"seq": rm.seq}, headers=CORS)

    @r.get("/signal/{room}")
    async def get(room: str, after: int = 0, wait: float = 25.0, skip: str = Query("", alias="not", max_length=64)) -> Response:
        if not ROOM.match(room):
            return JSONResponse({"error": "room: 32 hex characters"}, status_code=404, headers=CORS)
        sweep()
        rm = rooms.setdefault(room, Room())
        rm.touched = time.monotonic()

        def fresh() -> list[dict[str, object]]:
            return [{"seq": s, "data": d} for s, who, d in rm.msgs if s > after and (not skip or who != skip)]

        out = fresh()
        if not out and wait > 0:
            try:
                await asyncio.wait_for(rm.changed.wait(), timeout=min(wait, MAX_WAIT_S))
            except asyncio.TimeoutError:
                pass
            out = fresh()
        return JSONResponse({"seq": rm.seq, "msgs": out}, headers=CORS)

    return r
