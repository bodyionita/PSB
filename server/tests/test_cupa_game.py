"""Cupa Faraonului over HTTP against a real, disposable Postgres (ADR-066).

Row locks and unique constraints *are* the design here, so a fake store would prove nothing. Set
``CUPA_TEST_DATABASE_URL`` to a scratch pgvector database whose name ends in ``_test``; without
it the module is skipped (CI has no database). Commands: ``app/cupa/README.md``.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from app.config import Settings
from app.cupa.cli import _retire, import_pack
from app.cupa.events import GameEvents
from app.cupa.pack import PackError, load_pack
from app.cupa.service import CupaService
from app.db import Database
from app.dependencies import get_settings
from app.routers import cupa

DSN = os.environ.get("CUPA_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DSN, reason="CUPA_TEST_DATABASE_URL is not set")

SERVER = Path(__file__).parent.parent
DEMO = SERVER / "app/cupa/demo_pack.json"
SHORT = SERVER / "app/cupa/demo_short.json"
QUESTIONS = json.loads(DEMO.read_text())["questions"]
ANSWERS = [q["correctDecimal"] for q in QUESTIONS]
ROUND_ENDS = {2, 10, 16, 20, 26}
NAMES = ["Ana", "Bob", "Cati", "Dan", "Ema", "Flo", "Gazda", "Hugo"]
HOST_SEAT = 7
GROUP, HOST = "piramida", "sarcofag-42"
BASE = "/api/v1/cupa-faraonului"
ORIGIN = "https://cupa.test"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Phone:
    """One browser: its own cookie jar and the last snapshot it saw."""

    def __init__(self, app: FastAPI, seat: int) -> None:
        self.seat = seat
        self.snap: dict = {}
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        )

    async def post(self, path: str, body: dict) -> httpx.Response:
        response = await self.http.post(f"{BASE}/{path}", json=body)
        if response.status_code == 200 and "gameId" in response.json():
            self.snap = response.json()
        return response

    async def look(self) -> dict:
        response = await self.http.get(f"{BASE}/snapshot")
        assert response.status_code == 200, response.text
        self.snap = response.json()
        return self.snap

    async def enter(self) -> dict:
        assert (await self.post("enter", {"code": GROUP})).status_code == 200
        return await self.look()

    async def join(self, seat: int | None = None, code: str | None = None) -> httpx.Response:
        body = {"gameId": self.snap["gameId"], "seat": seat or self.seat, "hostCode": code}
        return await self.post("join", body)

    async def answer(self, value: str, index: int | None = None) -> httpx.Response:
        index = self.snap["questionIndex"] if index is None else index
        body = {"gameId": self.snap["gameId"], "questionIndex": index, "value": value}
        return await self.post("answer", body)

    def command(self, **extra) -> dict:
        return {
            "expectedGameId": self.snap["gameId"],
            "expectedPhase": self.snap["phase"],
            "expectedQuestionIndex": self.snap["questionIndex"],
            "expectedRevision": self.snap["revision"],
            "idempotencyKey": str(uuid4()),
            "setId": self.snap["sets"][0]["id"] if self.snap["sets"] else str(uuid4()),
            **extra,
        }


class World:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.clock = Clock()
        self.settings = Settings(
            cupa_enabled=True,
            cupa_roster=NAMES,
            cupa_host_name="Gazda",
            cupa_group_code=GROUP,
            cupa_host_code=HOST,
            cors_origins=[],
        )
        self.phones: list[Phone] = []
        self.restart()

    def restart(self) -> None:
        """A new process: nothing but Postgres survives."""
        self.app = FastAPI()
        self.app.include_router(cupa.router, prefix="/api/v1")
        self.app.state.cupa_service = CupaService(self.settings, self.db, clock=self.clock)
        self.app.state.cupa_events = GameEvents(self.app.state.cupa_service)
        self.app.dependency_overrides[get_settings] = lambda: self.settings
        for phone in self.phones:
            phone.http._transport = httpx.ASGITransport(app=self.app)

    def phone(self, seat: int) -> Phone:
        phone = Phone(self.app, seat)
        self.phones.append(phone)
        return phone

    async def seated(self, count: int = 8) -> list[Phone]:
        """The host first, then ``count - 1`` players."""
        seats = [HOST_SEAT] + [s for s in range(1, 9) if s != HOST_SEAT][: count - 1]
        phones = [self.phone(seat) for seat in seats]
        for phone in phones:
            await phone.enter()
            code = HOST if phone.seat == HOST_SEAT else None
            assert (await phone.join(code=code)).status_code == 200
        return phones

    async def opened(self, count: int = 8) -> list[Phone]:
        phones = await self.seated(count)
        host = phones[0]
        await host.look()
        absent = [s["seat"] for s in host.snap["roster"] if s["state"] == "free"]
        assert (await host.post("start", host.command(absentSeats=absent))).status_code == 200
        self.clock.advance(3)
        for phone in phones:
            await phone.look()
        return phones


@pytest.fixture(scope="module", autouse=True)
def _migrated() -> None:
    assert urlsplit(DSN).path.endswith("_test"), "refusing to touch a database not named *_test"
    env = {**os.environ, "DATABASE_URL": DSN}
    for step in (["upgrade", "head"], ["downgrade", "023"], ["upgrade", "head"]):
        subprocess.run([sys.executable, "-m", "alembic", *step], cwd=SERVER, env=env, check=True)


@pytest.fixture
async def world():
    db = Database(Settings(database_url=DSN))
    await db.connect()
    async with db.transaction() as conn:
        await conn.execute(
            "TRUNCATE cupa_commands, cupa_results, cupa_answers, cupa_participants,"
            " cupa_sessions, cupa_games, cupa_questions, cupa_packs"
        )
    await import_pack(db, load_pack(DEMO.read_bytes()))
    world = World(db)
    yield world
    for phone in world.phones:
        await phone.http.aclose()
    await db.disconnect()


def points(snapshot: dict) -> dict[int, int]:
    return {row["seat"]: row["points"] for row in snapshot["result"]["rows"]}


# --- access ----------------------------------------------------------------------------------


async def test_anonymous_visitors_learn_nothing(world):
    phone = world.phone(1)
    status = await phone.http.get(f"{BASE}/status")
    assert status.json() == {"enabled": True, "session": "none", "name": None}
    assert "no-store" in status.headers["cache-control"]
    for path in ("snapshot", "events"):
        response = await phone.http.get(f"{BASE}/{path}")
        assert response.status_code == 401
        assert "no-store" in response.headers["cache-control"]
        assert not any(name in response.text for name in NAMES)
    assert (await phone.post("enter", {"code": "gresit"})).status_code == 403


async def test_cookie_is_opaque_scoped_and_http_only(world):
    response = await world.phone(1).post("enter", {"code": f" {GROUP.upper()} "})
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and f"Path={BASE}" in cookie
    token = cookie.split("=", 1)[1].split(";")[0]
    async with world.db.acquire() as conn:
        assert await conn.fetchval("SELECT token_hash FROM cupa_sessions") != token


async def test_disabled_or_misconfigured_quiz_is_closed(world):
    phone = world.phone(1)
    await phone.enter()
    for change in ({"cupa_enabled": False}, {"cupa_host_code": ""}):
        world.settings = world.settings.model_copy(update=change)
        world.restart()
        assert (await phone.http.get(f"{BASE}/status")).json()["enabled"] is False
        assert (await phone.http.get(f"{BASE}/snapshot")).status_code == 503


async def test_cross_site_writes_are_refused(world):
    phone = world.phone(1)
    for origin in ("https://evil.test", "null", ""):
        phone.http.headers["Origin"] = origin
        assert (await phone.post("enter", {"code": GROUP})).status_code == 403


async def test_code_guessing_is_throttled_but_a_full_table_is_not(world):
    for seat in range(1, 9):
        for _ in range(3):
            await world.phone(seat).enter()
    guesser = world.phone(1)
    limit = world.settings.cupa_code_failures_per_min
    codes = [(await guesser.post("enter", {"code": f"x{i}"})).status_code for i in range(limit)]
    assert codes == [403] * limit
    assert (await guesser.post("enter", {"code": GROUP})).status_code == 429


async def test_expired_session_is_refused(world):
    phone = world.phone(1)
    await phone.enter()
    world.clock.advance(world.settings.cupa_session_ttl_days * 86400)
    assert (await phone.http.get(f"{BASE}/snapshot")).status_code == 401


# --- seats -----------------------------------------------------------------------------------


async def test_two_phones_racing_for_one_name_have_one_winner(world):
    phones = [world.phone(1) for _ in range(6)]
    for phone in phones:
        await phone.enter()
    responses = await asyncio.gather(*(phone.join() for phone in phones))
    assert sorted(r.status_code for r in responses) == [200] + [409] * 5
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"SEAT_TAKEN"}


async def test_first_visitors_racing_create_one_game(world):
    phones = [world.phone(seat) for seat in range(1, 9)]
    await asyncio.gather(*(phone.enter() for phone in phones))
    assert len({phone.snap["gameId"] for phone in phones}) == 1
    assert len(phones[0].snap["roster"]) == 8


async def test_picking_the_host_name_does_not_make_a_host(world):
    impostor = world.phone(HOST_SEAT)
    await impostor.enter()
    assert (await impostor.join()).json()["code"] == "BAD_CODE"
    assert (await impostor.join(code=GROUP)).json()["code"] == "BAD_CODE"
    assert (await impostor.look())["me"] is None
    assert (await impostor.join(seat=1)).status_code == 200
    for path in ("start", "next", "new-game", "reset"):
        assert (await impostor.post(path, impostor.command())).json()["code"] == "HOST_ONLY"
    body = {"gameId": impostor.snap["gameId"], "seat": 2}
    assert (await impostor.post("release", body)).json()["code"] == "HOST_ONLY"


async def test_a_wrong_pick_can_be_undone_only_before_the_start(world):
    host, player, *_ = await world.seated(3)
    game = {"gameId": player.snap["gameId"]}
    assert (await player.join(seat=5)).json()["code"] == "ALREADY_SEATED"
    assert (await player.post("leave", game)).json()["me"] is None
    assert (await player.join(seat=5)).json()["me"]["seat"] == 5
    await host.look()
    absent = [s["seat"] for s in host.snap["roster"] if s["state"] == "free"]
    await host.post("start", host.command(absentSeats=absent))
    assert (await player.post("leave", game)).json()["code"] == "ALREADY_STARTED"


async def test_logout_frees_the_seat_in_any_phase_and_keeps_its_points(world):
    stranger = world.phone(5)
    assert (await stranger.post("logout", {})).status_code == 200  # nothing to end
    await stranger.enter()
    await stranger.join()
    await stranger.post("logout", {})  # in the lobby the name is free again at once

    host, player, _ = await world.opened(3)
    assert {s["state"] for s in host.snap["roster"] if s["seat"] == 5} == {"free"}
    await player.answer("100")
    seat = player.seat

    cookies = dict(player.http.cookies)
    gone = await player.post("logout", {})
    assert gone.json() == {"enabled": True, "session": "none", "name": None}
    assert not player.http.cookies
    player.http.cookies.update(cookies)  # the old cookie is worthless, not just forgotten
    assert (await player.http.get(f"{BASE}/snapshot")).json()["code"] == "NO_SESSION"
    assert (await player.post("logout", {})).status_code == 200  # a retry after a lost response

    roster = {s["seat"]: s for s in (await host.look())["roster"]}
    assert roster[seat]["state"] == "free" and roster[seat]["inLot"]
    player.http.cookies.clear()
    await player.enter()
    assert (await player.join(seat=seat)).json()["ownSubmission"] == "100"

    # The host too, and the code is needed again.
    await host.post("logout", {})
    await host.enter()
    assert (await host.join()).json()["code"] == "BAD_CODE"
    assert (await host.join(code=HOST)).json()["me"]["isHost"]


async def test_logout_from_another_site_is_refused(world):
    _, player = await world.seated(2)
    response = await player.http.post(
        f"{BASE}/logout", json={}, headers={"Origin": "https://evil.example"}
    )
    assert response.json()["code"] == "BAD_ORIGIN"
    assert (await player.look())["me"]


# --- host commands ---------------------------------------------------------------------------


async def test_a_smaller_lot_must_be_confirmed_by_name(world):
    host, *_ = await world.seated(3)
    await host.look()
    assert (await host.post("start", host.command())).json()["code"] == "LOT_CHANGED"
    absent = [s["seat"] for s in host.snap["roster"] if s["state"] == "free"]
    late = world.phone(absent[0])
    await late.enter()
    await late.join()  # sits down while the host reads the dialog
    command = host.command(absentSeats=absent)
    assert (await host.post("start", command)).json()["code"] == "LOT_CHANGED"
    # Same dialog revision, corrected list: joining alone does not void the confirmation.
    command["absentSeats"] = absent[1:]
    assert (await host.post("start", command)).json()["lotSize"] == 4
    outsider = world.phone(absent[1])
    await outsider.enter()
    assert (await outsider.join()).json()["code"] == "NOT_IN_LOT"


async def test_start_without_a_pack_is_refused(world):
    async with world.db.acquire() as conn:
        await conn.execute("UPDATE cupa_packs SET active = false")
    host, *_ = await world.seated(8)
    assert (await host.look())["sets"] == []
    assert (await host.post("start", host.command())).json()["code"] == "NO_SET"


async def test_simultaneous_and_repeated_start_apply_once(world):
    host, *_ = await world.seated(8)
    await host.look()
    first, second = host.command(), host.command()
    responses = await asyncio.gather(
        *(host.http.post(f"{BASE}/start", json=c) for c in (first, second, first, second))
    )
    codes = [r.status_code for r in responses]
    assert sorted(codes) == [200, 200, 409, 409]  # one key won, and its retry is harmless
    snap = await host.look()
    assert (snap["phase"], snap["questionIndex"], snap["revision"]) == ("COUNTDOWN", 1, 1)


async def test_next_from_two_tabs_and_an_old_retry_never_skip(world):
    phones = await world.opened()
    host = phones[0]
    world.clock.advance(30)
    await host.look()
    assert host.snap["phase"] == "RESULTS"
    first, second = host.command(), host.command()
    responses = await asyncio.gather(
        *(host.http.post(f"{BASE}/next", json=c) for c in (first, second))
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = (first, second)[[r.status_code for r in responses].index(200)]
    snap = await host.look()
    assert (snap["phase"], snap["questionIndex"]) == ("COUNTDOWN", 2)
    world.clock.advance(33)
    assert (await host.look())["phase"] == "RESULTS"
    # The winning request replayed a whole question later returns the present and moves nothing.
    replay = await host.post("next", winner)
    assert replay.status_code == 200
    assert (host.snap["phase"], host.snap["questionIndex"]) == ("RESULTS", 2)
    loser = second if winner is first else first
    assert (await host.post("next", loser)).json()["code"] == "STALE"


async def test_next_is_refused_in_every_other_phase(world):
    host, *_ = await world.opened()
    assert (await host.post("next", host.command())).json()["code"] == "STALE"
    assert (await host.post("next", host.command(expectedPhase="RESULTS"))).status_code == 409
    assert (await host.post("start", host.command())).json()["code"] == "STALE"
    assert (await host.post("new-game", host.command())).json()["code"] == "STALE"
    assert (await host.look())["questionIndex"] == 1


# --- answers and secrecy ---------------------------------------------------------------------


async def test_nothing_leaks_before_its_phase(world):
    phones = await world.seated()
    host, player = phones[0], phones[1]
    outsider = world.phone(1)
    await outsider.enter()

    def assert_hidden(snap: dict, *, prompt: bool) -> None:
        text = json.dumps(snap)
        assert snap["result"] is None
        for secret in ("Sursa demo", "example.com", "fapt demo", "demo-01", "Runda demo 2"):
            assert secret not in text
        assert ("Intrebare demo" in text) is prompt
        assert ("Indiciu demo" in text) is prompt

    await host.look()
    assert [s["name"] for s in host.snap["sets"]] == ["Repetitie"]
    for phone in (player, outsider):
        assert (await phone.look())["sets"] == [] and phone.snap["total"] == 0
    await host.post("start", host.command())
    assert host.snap["sets"] == [] and host.snap["round"] == {
        "number": 1,
        "total": 5,
        "title": "Runda demo 1",
    }
    assert host.snap["total"] == 26
    for phone in (host, player, outsider):
        assert_hidden(await phone.look(), prompt=False)
    world.clock.advance(3)
    await player.look()
    await player.answer("77,125")
    assert player.snap["ownSubmission"] == "77.125"
    assert_hidden(player.snap, prompt=True)
    assert_hidden(await host.look(), prompt=True)
    assert "77.125" not in json.dumps(host.snap) and host.snap["answeredCount"] == 1
    assert_hidden(await outsider.look(), prompt=False)
    world.clock.advance(30)
    assert (await host.look())["result"]["correct"] == "100"
    assert (await outsider.look())["result"] is None


async def test_answer_is_final_and_retries_are_harmless(world):
    _, player, *_ = await world.opened()
    responses = await asyncio.gather(*(player.answer("101") for _ in range(5)))
    assert [r.status_code for r in responses] == [200] * 5
    assert (await player.answer("101,0")).status_code == 200
    assert (await player.answer("100")).json()["code"] == "ALREADY_ANSWERED"
    assert (await player.look())["answeredCount"] == 1
    world.clock.advance(30)
    # The retry whose first response got lost still learns that the answer is stored.
    assert (await player.answer("101")).status_code == 200
    assert points(player.snap)[player.seat] == 4


async def test_answer_window_is_half_open(world):
    phones = await world.seated()
    host, player, other = phones[:3]
    await host.look()
    await host.post("start", host.command())
    await player.look()
    world.clock.advance(2.999)
    assert (await player.answer("100")).json()["code"] == "NOT_OPEN"
    world.clock.advance(0.001)
    assert (await player.answer("100")).status_code == 200
    world.clock.advance(29.999)
    await other.look()
    assert (await other.answer("100")).status_code == 200
    world.clock.advance(0.001)
    assert (await host.answer("100", index=1)).json()["code"] == "NOT_OPEN"
    await host.look()
    assert host.snap["phase"] == "RESULTS"
    assert points(host.snap) == {s: 7 if s in (player.seat, other.seat) else 0 for s in range(1, 9)}
    missing = next(r for r in host.snap["result"]["rows"] if r["seat"] == HOST_SEAT)
    assert missing["value"] is None and missing["errorLabel"] is None


async def test_answers_for_another_question_or_game_are_refused(world):
    _, player, *_ = await world.opened()
    assert (await player.answer("100", index=2)).json()["code"] == "NOT_OPEN"
    assert (await player.answer("100", index=0)).json()["code"] == "NOT_OPEN"
    body = {"gameId": str(uuid4()), "questionIndex": 1, "value": "100"}
    assert (await player.post("answer", body)).json()["code"] == "STALE"
    for bad in ("", "-1", "1e3", "NaN", "1.000,5", "9" * 13):
        assert (await player.answer(bad)).status_code == 422
    assert (await player.look())["answeredCount"] == 0


async def test_simultaneous_last_answers_score_once(world):
    phones = await world.opened()
    responses = await asyncio.gather(*(phone.answer("95") for phone in phones))
    assert [r.status_code for r in responses] == [200] * 8
    snap = await phones[0].look()
    assert snap["phase"] == "RESULTS" and set(points(snap).values()) == {4}
    async with world.db.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM cupa_results") == 8


async def test_simultaneous_expiry_scores_once(world):
    phones = await world.opened()
    await phones[1].answer("100")
    world.clock.advance(31)
    snaps = await asyncio.gather(*(phone.look() for phone in phones))
    assert {(s["phase"], s["revision"]) for s in snaps} == {("RESULTS", 3)}
    async with world.db.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM cupa_results") == 8


# --- interruptions ---------------------------------------------------------------------------


async def test_restart_in_countdown_with_nobody_connected(world):
    phones = await world.seated()
    host = phones[0]
    await host.look()
    await host.post("start", host.command())
    world.restart()
    world.clock.advance(300)
    snap = await host.look()
    assert (snap["phase"], snap["revision"]) == ("RESULTS", 3)
    assert set(points(snap).values()) == {0}


async def test_a_lost_phone_is_replaced_without_losing_the_answer(world):
    host, player, *_ = await world.opened()
    await player.answer("100")
    spare = world.phone(player.seat)
    await spare.enter()
    assert (await spare.join()).json()["code"] == "SEAT_TAKEN"
    body = {"gameId": host.snap["gameId"], "seat": player.seat}
    assert (await host.post("release", body)).status_code == 200
    assert (await spare.join()).json()["ownSubmission"] == "100"
    assert (await spare.answer("90")).json()["code"] == "ALREADY_ANSWERED"
    assert (await player.look())["me"] is None
    assert (await player.answer("90", index=1)).json()["code"] == "NOT_PLAYING"
    assert spare.snap["answeredCount"] == 1


async def test_the_host_recovers_on_another_phone_with_the_code(world):
    host, *_ = await world.opened()
    world.clock.advance(30)
    spare = world.phone(HOST_SEAT)
    await spare.enter()
    assert (await spare.join()).json()["code"] == "BAD_CODE"
    assert (await spare.join(code=HOST)).json()["me"]["isHost"] is True
    assert (await host.post("next", host.command())).json()["code"] == "HOST_ONLY"
    assert (await spare.post("next", spare.command())).json()["phase"] == "COUNTDOWN"


async def test_presence_does_not_void_a_confirmation(world):
    phones = await world.opened()
    host = phones[0]
    world.clock.advance(30)
    command = (await host.look()) and host.command()
    world.clock.advance(60)
    for phone in phones[1:4]:
        await phone.look()
    seen = {s["seat"]: s["connected"] for s in phones[1].snap["roster"]}
    assert seen[phones[1].seat] and not seen[phones[7].seat]
    assert (await host.post("next", command)).status_code == 200


# --- reset -----------------------------------------------------------------------------------


@pytest.mark.parametrize("phase", ["COUNTDOWN", "OPEN", "RESULTS"])
async def test_the_host_can_start_over_in_any_phase(world, phase):
    phones = await world.seated(4) if phase == "COUNTDOWN" else await world.opened(4)
    host, player = phones[:2]
    await host.look()
    if phase == "COUNTDOWN":
        absent = [s["seat"] for s in host.snap["roster"] if s["state"] == "free"]
        await host.post("start", host.command(absentSeats=absent))
    else:
        await player.answer("100")
    if phase == "RESULTS":
        world.clock.advance(30)
    assert (await host.look())["phase"] == phase and "reset" in host.snap["allowedActions"]
    assert "reset" not in (await player.look())["allowedActions"]
    old = host.snap["gameId"]
    command = {"expectedGameId": old, "idempotencyKey": str(uuid4())}
    assert (await player.post("reset", command)).json()["code"] == "HOST_ONLY"

    snap = (await host.post("reset", command)).json()
    assert (snap["phase"], snap["questionIndex"], snap["answeredCount"]) == ("LOBBY", 0, 0)
    assert snap["gameId"] != old and snap["me"]["isHost"]
    assert "reset" not in snap["allowedActions"]
    # Everyone still sits where they were, and nobody else does.
    assert {s["seat"] for s in snap["roster"] if s["state"] != "free"} == {p.seat for p in phones}
    late = {"gameId": old, "questionIndex": 1, "value": "99"}
    assert (await player.post("answer", late)).json()["code"] == "STALE"
    assert (await player.look())["me"]["seat"] == player.seat

    # A repeated tap or a lost response does not reset the new game, not even once it runs.
    absent = [s["seat"] for s in snap["roster"] if s["state"] == "free"]
    assert (await host.post("start", host.command(absentSeats=absent))).status_code == 200
    assert (await host.post("reset", command)).json()["phase"] == "COUNTDOWN"
    other_key = {**command, "idempotencyKey": str(uuid4())}
    assert (await host.post("reset", other_key)).json()["code"] == "STALE"
    world.clock.advance(3)
    assert (await player.look())["phase"] == "OPEN" and player.snap["ownSubmission"] is None


async def test_reset_survives_a_question_closing_behind_the_dialog(world):
    host, *_ = await world.opened()
    command = {"expectedGameId": host.snap["gameId"], "idempotencyKey": str(uuid4())}
    world.clock.advance(30)
    responses = await asyncio.gather(
        *(host.http.post(f"{BASE}/reset", json=command) for _ in range(4))
    )
    assert {(r.status_code, r.json()["phase"]) for r in responses} == {(200, "LOBBY")}
    assert len({r.json()["gameId"] for r in responses}) == 1
    async with world.db.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM cupa_games") == 2


async def test_reset_is_pointless_in_the_lobby(world):
    host, *_ = await world.seated()
    command = {"expectedGameId": host.snap["gameId"], "idempotencyKey": str(uuid4())}
    assert (await host.post("reset", command)).json()["code"] == "STALE"


async def test_after_a_reset_the_host_can_switch_to_another_set(world):
    host, *_ = await world.opened()
    questions = [{**q, "promptRo": q["promptRo"] + " Bis."} for q in QUESTIONS[:2]]
    await import_pack(world.db, load_pack(json.dumps(questions).encode(), "Setul 2"))
    assert (await host.look())["total"] == 26 and host.snap["demo"]
    world.clock.advance(30)
    await host.look()
    command = {"expectedGameId": host.snap["gameId"], "idempotencyKey": str(uuid4())}
    sets = (await host.post("reset", command)).json()["sets"]
    # Real sets first; the one whose answers were already shown says so.
    assert [(s["name"], s["questions"], s["demo"], s["played"]) for s in sets] == [
        ("Setul 2", 2, False, False),
        ("Repetitie", 26, True, True),
    ]
    assert (await host.post("start", host.command(setId=sets[0]["id"]))).status_code == 200
    assert host.snap["total"] == 2 and host.snap["demo"] is False
    for index in (1, 2):
        world.clock.advance(33)
        assert (await host.look())["questionIndex"] == index
        if index == 1:
            assert (await host.post("next", host.command())).status_code == 200
    assert host.snap["phase"] == "FINISHED"


# --- a whole game ----------------------------------------------------------------------------


async def test_full_game_standings_and_new_game(world):
    phones = await world.opened()
    host, exact, close, silent = phones[:4]
    for index, correct in enumerate(ANSWERS, start=1):
        for phone in phones:
            snap = await phone.look()
            assert (snap["phase"], snap["questionIndex"]) == ("OPEN", index)
            if phone is exact or phone is host:
                await phone.answer(correct)
            elif phone is not silent:
                await phone.answer("0")
        world.clock.advance(30)
        snap = await host.look()
        assert (snap["result"]["roundStandings"] is not None) is (index in ROUND_ENDS)
        assert snap["result"]["maxPoints"] == 7 * index
        if index in ROUND_ENDS:
            size = QUESTIONS[index - 1]["position"]
            assert snap["result"]["roundStandings"][0]["points"] == 7 * size
        if index < 26:
            assert snap["phase"] == "RESULTS" and "next" in snap["allowedActions"]
            assert (await host.post("next", host.command())).status_code == 200
            world.clock.advance(3)
    assert snap["phase"] == "FINISHED" and "next" not in snap["allowedActions"]
    assert (await host.post("next", host.command())).json()["code"] == "STALE"
    assert (await host.post("next", host.command(expectedPhase="RESULTS"))).status_code == 409
    table = snap["result"]["standings"]
    assert [(r["place"], r["points"], r["exact"]) for r in table[:3]] == [
        (1, 182, 26),
        (1, 182, 26),
        (3, 0, 0),
    ]
    assert (await close.look())["result"]["standings"] == table  # stable after a refresh
    assert (await close.post("new-game", close.command())).json()["code"] == "HOST_ONLY"

    finished, command = host.snap["gameId"], host.command()
    assert (await host.post("new-game", command)).json()["phase"] == "LOBBY"
    fresh = host.snap["gameId"]
    assert fresh != finished and host.snap["me"]["isHost"]
    assert (await host.post("new-game", command)).json()["gameId"] == fresh  # retry
    assert (await close.look())["me"] is None
    async with world.db.acquire() as conn:
        kept = await conn.fetchval("SELECT count(*) FROM cupa_results WHERE game_id = $1", finished)
        assert kept == 26 * 8


# --- packs and events ------------------------------------------------------------------------


async def test_sets_are_replaced_by_name_and_can_be_withdrawn(world):
    host, *_ = await world.seated()

    async def offered() -> list[tuple[str, int]]:
        return [(s["name"], s["questions"]) for s in (await host.look())["sets"]]

    await import_pack(world.db, load_pack(SHORT.read_bytes()))
    assert await offered() == [("Repetitie", 26), ("Repetitie scurta", 4)]
    stale = host.command(setId=host.snap["sets"][1]["id"])
    longer = [{**q, "factRo": "Alt fapt demo."} for q in QUESTIONS[:10]]
    await import_pack(world.db, load_pack(json.dumps(longer).encode(), "REPETITIE scurta"))
    assert await offered() == [("REPETITIE scurta", 10), ("Repetitie", 26)]  # real first
    assert (await host.post("start", stale)).json()["code"] == "NO_SET"
    # The replaced version is still stored: importing it again brings it back under its name.
    assert await import_pack(world.db, load_pack(SHORT.read_bytes())) is False
    assert await offered() == [("Repetitie", 26), ("Repetitie scurta", 4)]
    assert await _retire(world.db, "repetitie SCURTA") == 0
    assert await _retire(world.db, "repetitie scurta") == 1
    assert await offered() == [("Repetitie", 26)]


async def test_pack_versions_are_immutable(world):
    raw = json.loads(DEMO.read_text())
    assert await import_pack(world.db, load_pack(DEMO.read_bytes())) is False
    raw["questions"][0]["correctDecimal"] = "101"
    with pytest.raises(PackError):
        await import_pack(world.db, load_pack(json.dumps(raw).encode()))
    raw["version"] = "demo-changed"
    phones = await world.opened()  # pinned to the first one
    assert await import_pack(world.db, load_pack(json.dumps(raw).encode())) is True
    for phone in phones:
        await phone.answer("100")
    assert (await phones[0].look())["result"]["correct"] == "100"


async def test_events_carry_only_a_position(world):
    host, player, *_ = await world.seated()
    await host.look()
    hub = world.app.state.cupa_events
    stream = hub.stream()
    assert (await anext(stream)).startswith("retry:")
    first = json.loads((await anext(stream)).removeprefix("data: "))
    assert first == {"gameId": host.snap["gameId"], "seq": host.snap["seq"]}
    await host.post("start", host.command())
    second = json.loads((await asyncio.wait_for(anext(stream), 2)).removeprefix("data: "))
    assert set(second) == {"gameId", "seq"} and second["seq"] > first["seq"]
    # The watcher itself opens the question when its time comes, with no client asking.
    world.clock.advance(3)
    async with asyncio.timeout(3):
        await anext(stream)
    async with world.db.acquire() as conn:
        assert await conn.fetchval("SELECT phase FROM cupa_games") == "OPEN"
    # Shutdown ends open streams at once instead of holding the process.
    await hub.close()
    async with asyncio.timeout(1):
        assert [chunk async for chunk in stream] == []
    await hub.stop()
