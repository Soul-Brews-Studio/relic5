"""pairing.py: the WebRTC signalling relay. Two peers meet in a room, see each other's messages (not their own),
a late joiner gets the last few, and it needs no token on the hub's own addresses."""
import threading
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from relic5 import pairing
from relic5.api import make_app
from relic5.doors import Doors

ROOM = "0123456789abcdef0123456789abcdef"


def relay() -> TestClient:
    pairing.rooms.clear()
    app = FastAPI()
    app.include_router(pairing.router())
    return TestClient(app)


def test_two_peers_swap_messages_and_skip_their_own():
    c = relay()
    assert c.post(f"/signal/{ROOM}?from=page", content="offer-ciphertext").json() == {"seq": 1}
    assert c.post(f"/signal/{ROOM}?from=agent", content="answer-ciphertext").json() == {"seq": 2}
    page = c.get(f"/signal/{ROOM}?after=0&not=page&wait=0").json()
    assert page == {"seq": 2, "msgs": [{"seq": 2, "data": "answer-ciphertext"}]}
    agent = c.get(f"/signal/{ROOM}?after=0&not=agent&wait=0").json()
    assert [m["data"] for m in agent["msgs"]] == ["offer-ciphertext"]
    assert c.get(f"/signal/{ROOM}?after=2&wait=0").json()["msgs"] == []


def test_long_poll_wakes_on_the_next_message():
    pairing.rooms.clear()
    app = FastAPI()
    app.include_router(pairing.router())
    with TestClient(app) as c:   # one event loop for both requests, as under uvicorn
        _long_poll(c)


def _long_poll(c: TestClient) -> None:
    got: dict[str, object] = {}

    def wait() -> None:
        got["r"] = c.get(f"/signal/{ROOM}?after=0&not=page&wait=5").json()

    t = threading.Thread(target=wait)
    t0 = time.monotonic()
    t.start()
    time.sleep(0.3)
    c.post(f"/signal/{ROOM}?from=agent", content="hello")
    t.join(5)
    assert got["r"] == {"seq": 1, "msgs": [{"seq": 1, "data": "hello"}]}
    assert time.monotonic() - t0 < 3


def test_limits_and_bad_rooms():
    c = relay()
    for i in range(12):
        c.post(f"/signal/{ROOM}?from=x", content=f"m{i}")
    msgs = c.get(f"/signal/{ROOM}?after=0&wait=0").json()["msgs"]
    assert [m["data"] for m in msgs] == [f"m{i}" for i in range(4, 12)]   # the last 8 for a late joiner
    assert c.post(f"/signal/{ROOM}", content="x" * (pairing.MAX_BYTES + 1)).status_code == 413
    assert c.post("/signal/not-a-room", content="x").status_code == 404
    assert c.options(f"/signal/{ROOM}").headers["access-control-allow-origin"] == "*"
    pairing.sweep(time.monotonic() + pairing.IDLE_S + 1)
    assert ROOM not in pairing.rooms


def test_open_on_the_hub_without_a_token(root):
    pairing.rooms.clear()
    tokens = {"m5": "tok-m5"}
    c = TestClient(make_app(root, tokens, Doors(tokens, enabled=False)))   # no doors: everything else needs a token
    assert c.get("/api/status").status_code == 401
    assert c.post(f"/signal/{ROOM}?from=page", content="offer").status_code == 200
    assert c.get(f"/signal/{ROOM}?after=0&wait=0").json()["msgs"][0]["data"] == "offer"
