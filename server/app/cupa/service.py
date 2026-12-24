"""The game engine. Postgres is the only arbiter; nothing about a game lives in process memory.

Every mutation takes the current game's row lock first, then *settles* it: phases whose time has
come are materialized before the request is judged. A game therefore resumes correctly after a
restart, with or without connected clients, and two workers can never open or score a question
twice. Locks are always taken game-first, so mutations cannot deadlock.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import asyncpg

from ..config import Settings
from ..db import Database
from ..security import generate_session_token, hash_session_token
from .access import FailureLimiter, code_matches, config_problem
from .errors import CupaError
from .models import (
    Action,
    AnswerRequest,
    HostCommand,
    JoinRequest,
    LeaveRequest,
    MeView,
    Phase,
    QuestionView,
    ReleaseRequest,
    ResetRequest,
    ResultRow,
    ResultView,
    RoundView,
    SeatView,
    SetView,
    Snapshot,
    StandingRow,
    StartRequest,
    StatusResponse,
)
from .scoring import (
    EXACT_POINTS,
    InvalidEstimate,
    canonical,
    error_label,
    parse_estimate,
    score,
    standings,
)

_CURRENT_GAME = "SELECT * FROM cupa_games WHERE superseded_at IS NULL"
_PRESENCE_WRITE_EVERY = timedelta(seconds=5)
_CONNECTED_WITHIN = timedelta(seconds=20)


@dataclass(frozen=True)
class GameSession:
    id: UUID


@dataclass(frozen=True)
class Pulse:
    """What the event hub broadcasts (no content) and when the next phase is due."""

    game_id: UUID
    seq: int
    next_due: datetime | None


def _stale() -> CupaError:
    return CupaError(409, "STALE", "Partida s-a schimbat intre timp. Uita-te la ecranul actual.")


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CupaService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        *,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._settings = settings
        self._db = db
        self._clock = clock
        self._failures = FailureLimiter(settings.cupa_code_failures_per_min)
        self._problem = config_problem(settings) if settings.cupa_enabled else None

    # --- Availability and sessions ---------------------------------------------------------

    @property
    def problem(self) -> str | None:
        """Why an enabled quiz is unavailable (safe to log), or ``None``."""
        return self._problem

    @property
    def available(self) -> bool:
        return self._settings.cupa_enabled and self._problem is None

    def require_available(self) -> None:
        if not self.available:
            raise CupaError(503, "DISABLED", "Proba nu este deschisa acum.")

    async def session(self, token: str | None) -> GameSession | None:
        if not token:
            return None
        async with self._db.acquire() as conn:
            session_id = await conn.fetchval(
                "SELECT id FROM cupa_sessions WHERE token_hash = $1 AND expires_at > $2",
                self._hash(token),
                self._clock(),
            )
        return GameSession(session_id) if session_id else None

    async def status(self, token: str | None) -> StatusResponse:
        if not self.available:
            return StatusResponse(enabled=False)
        session = await self.session(token)
        if session is None:
            return StatusResponse(enabled=True)
        async with self._db.acquire() as conn:
            name = await conn.fetchval(
                """
                SELECT p.name FROM cupa_participants p JOIN cupa_games g ON g.id = p.game_id
                WHERE g.superseded_at IS NULL AND p.session_id = $1
                """,
                session.id,
            )
        return StatusResponse(enabled=True, session="seated" if name else "entered", name=name)

    async def enter(self, code: str, *, client: str) -> str:
        """Exchange the group code for a new opaque session token."""
        self._check_code("group", self._settings.cupa_group_code, code, client)
        token = generate_session_token()
        now = self._clock()
        async with self._db.transaction() as conn:
            await conn.execute("DELETE FROM cupa_sessions WHERE expires_at <= $1", now)
            await conn.execute(
                "INSERT INTO cupa_sessions (token_hash, created_at, expires_at)"
                " VALUES ($1, $2, $3)",
                self._hash(token),
                now,
                now + timedelta(days=self._settings.cupa_session_ttl_days),
            )
        return token

    def _hash(self, token: str) -> str:
        return hash_session_token(token, self._settings.session_secret)

    def _check_code(self, kind: str, expected: str, given: str, client: str) -> None:
        key = f"{kind}:{client}"
        if self._failures.blocked(key):
            raise CupaError(429, "TOO_MANY", "Prea multe incercari. Mai asteapta un minut.")
        if not code_matches(expected, given):
            self._failures.record_failure(key)
            raise CupaError(403, "BAD_CODE", "Codul nu este corect.")

    # --- Seats -----------------------------------------------------------------------------

    async def join(self, session: GameSession, request: JoinRequest, *, client: str) -> None:
        async with self._locked() as (conn, game, _):
            self._require_game(game, request.game_id)
            seat = await self._seat(conn, game, request.seat)
            if seat["session_id"] == session.id:
                return  # a retry of a join that worked
            if await self._participant(conn, game, session) is not None:
                raise CupaError(409, "ALREADY_SEATED", "Ai deja un loc. Elibereaza-l intai.")
            if seat["is_host"]:
                # The code is the proof, so it also recovers the seat from a lost phone.
                self._check_code(
                    "host", self._settings.cupa_host_code, request.host_code or "", client
                )
            elif seat["session_id"] is not None:
                raise CupaError(
                    409, "SEAT_TAKEN", f"{seat['name']} tocmai a fost ales pe alt telefon."
                )
            if game["phase"] != Phase.LOBBY and not seat["in_lot"]:
                raise CupaError(409, "NOT_IN_LOT", f"Partida a inceput fara {seat['name']}.")
            await conn.execute(
                "UPDATE cupa_participants SET session_id = $2, last_seen_at = $3 WHERE id = $1",
                seat["id"],
                session.id,
                self._clock(),
            )
            await self._touch(conn, game)

    async def leave(self, session: GameSession, request: LeaveRequest) -> None:
        """Undo one's own wrong pick, before the start only."""
        async with self._locked() as (conn, game, _):
            self._require_game(game, request.game_id)
            me = await self._participant(conn, game, session)
            if me is None:
                return
            if game["phase"] != Phase.LOBBY:
                raise CupaError(409, "ALREADY_STARTED", "Partida a inceput, locul ramane al tau.")
            await self._free(conn, game, me)

    async def release(self, session: GameSession, request: ReleaseRequest) -> None:
        """Host only: detach a seat from its phone so another phone can take it over.

        Answers belong to the seat, not to the phone, so nothing is lost or counted twice.
        """
        async with self._locked() as (conn, game, _):
            self._require_game(game, request.game_id)
            await self._require_host(conn, game, session)
            seat = await self._seat(conn, game, request.seat)
            if seat["is_host"]:
                raise CupaError(409, "HOST_SEAT", "Locul gazdei se recupereaza cu codul de gazda.")
            if seat["session_id"] is not None:
                await self._free(conn, game, seat)

    async def logout(self, session: GameSession) -> None:
        """End a phone's session and free its seat, in any phase. The seat keeps its answers."""
        async with self._locked() as (conn, game, _):
            me = await self._participant(conn, game, session)
            if me is not None:
                await self._free(conn, game, me)
            await conn.execute("DELETE FROM cupa_sessions WHERE id = $1", session.id)

    async def _free(
        self, conn: asyncpg.Connection, game: asyncpg.Record, seat: asyncpg.Record
    ) -> None:
        await conn.execute(
            "UPDATE cupa_participants SET session_id = NULL, last_seen_at = NULL WHERE id = $1",
            seat["id"],
        )
        await self._touch(conn, game)

    # --- Host commands ---------------------------------------------------------------------

    async def start(self, session: GameSession, command: StartRequest) -> None:
        async with self._locked() as (conn, game, now):
            if await self._already_applied(conn, session, command, "start"):
                return
            await self._require_host(conn, game, session)
            self._require_expected(game, command, Phase.LOBBY)
            pack_id = await conn.fetchval(
                "SELECT id FROM cupa_packs WHERE active AND id = $1", command.set_id
            )
            if pack_id is None:
                raise CupaError(409, "NO_SET", "Setul acesta nu mai este disponibil. Alege altul.")
            absent = await conn.fetch(
                "SELECT seat FROM cupa_participants WHERE game_id = $1 AND session_id IS NULL",
                game["id"],
            )
            if {row["seat"] for row in absent} != set(command.absent_seats):
                raise CupaError(
                    409, "LOT_CHANGED", "Lista jucatorilor s-a schimbat. Verific-o din nou."
                )
            await conn.execute(
                "UPDATE cupa_participants SET in_lot = session_id IS NOT NULL WHERE game_id = $1",
                game["id"],
            )
            await conn.execute(
                "UPDATE cupa_games SET pack_id = $2, started_at = $3 WHERE id = $1",
                game["id"],
                pack_id,
                now,
            )
            await self._countdown(conn, game, 1, now)
            await self._record(conn, command, "start", now)

    async def next(self, session: GameSession, command: HostCommand) -> None:
        async with self._locked() as (conn, game, now):
            if await self._already_applied(conn, session, command, "next"):
                return
            await self._require_host(conn, game, session)
            self._require_expected(game, command, Phase.RESULTS)
            await self._countdown(conn, game, game["question_index"] + 1, now)
            await self._record(conn, command, "next", now)

    async def new_game(self, session: GameSession, command: HostCommand) -> None:
        """Open a fresh lobby after a finished game. The old game and its results stay stored."""
        async with self._locked() as (conn, game, now):
            if await self._already_applied(conn, session, command, "new_game"):
                return
            await self._require_host(conn, game, session)
            self._require_expected(game, command, Phase.FINISHED)
            await self._record(conn, command, "new_game", now)
            fresh = await self._replace_game(conn, game, now)
            await conn.execute(
                "UPDATE cupa_participants SET session_id = $2, last_seen_at = $3"
                " WHERE game_id = $1 AND is_host",
                fresh["id"],
                session.id,
                now,
            )

    async def reset(self, session: GameSession, command: ResetRequest) -> None:
        """Abandon a started game in any phase: a fresh lobby where everyone keeps their seat.

        The abandoned game stays stored, but only finished games count in the operator's standings.
        """
        async with self._locked() as (conn, game, now):
            if await self._already_applied(conn, session, command, "reset"):
                return
            await self._require_host(conn, game, session)
            self._require_game(game, command.expected_game_id)
            if game["phase"] == Phase.LOBBY:
                raise _stale()
            await self._record(conn, command, "reset", now)
            fresh = await self._replace_game(conn, game, now)
            # Same name and same role: a changed configuration must not hand anyone the host seat.
            await conn.execute(
                """
                UPDATE cupa_participants fresh
                SET session_id = old.session_id, last_seen_at = old.last_seen_at
                FROM cupa_participants old
                WHERE fresh.game_id = $1 AND old.game_id = $2
                  AND old.name = fresh.name AND old.is_host = fresh.is_host
                """,
                fresh["id"],
                game["id"],
            )

    async def force_new_game(self) -> None:
        """Operator only (CLI): replace the current game whatever its phase, e.g. after a demo."""
        async with self._locked() as (conn, game, now):
            await self._replace_game(conn, game, now)

    async def _replace_game(
        self, conn: asyncpg.Connection, game: asyncpg.Record, now: datetime
    ) -> asyncpg.Record:
        await conn.execute(
            "UPDATE cupa_games SET superseded_at = $2, seq = seq + 1 WHERE id = $1", game["id"], now
        )
        await self._ensure_game(conn, now)
        return await conn.fetchrow(_CURRENT_GAME)

    async def _countdown(
        self, conn: asyncpg.Connection, game: asyncpg.Record, index: int, now: datetime
    ) -> None:
        opens_at = now + timedelta(seconds=self._settings.cupa_countdown_seconds)
        await conn.execute(
            """
            UPDATE cupa_games SET phase = 'COUNTDOWN', question_index = $2, opens_at = $3,
                closes_at = $4, revision = revision + 1, seq = seq + 1
            WHERE id = $1
            """,
            game["id"],
            index,
            opens_at,
            opens_at + timedelta(seconds=self._settings.cupa_answer_seconds),
        )

    async def _already_applied(
        self, conn: asyncpg.Connection, session: GameSession, command: ResetRequest, kind: str
    ) -> bool:
        """Whether this exact command took effect before (possibly on a game since replaced)."""
        return await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM cupa_commands c JOIN cupa_participants p ON p.game_id = c.game_id
                WHERE c.game_id = $1 AND c.idempotency_key = $2 AND c.kind = $3
                  AND p.is_host AND p.session_id = $4
            )
            """,
            command.expected_game_id,
            command.idempotency_key,
            kind,
            session.id,
        )

    async def _record(
        self, conn: asyncpg.Connection, command: ResetRequest, kind: str, now: datetime
    ) -> None:
        try:
            await conn.execute(
                "INSERT INTO cupa_commands (game_id, idempotency_key, kind, applied_at)"
                " VALUES ($1, $2, $3, $4)",
                command.expected_game_id,
                command.idempotency_key,
                kind,
                now,
            )
        except asyncpg.UniqueViolationError:
            raise _stale() from None  # the key was already spent on another command: roll back

    @staticmethod
    def _require_expected(game: asyncpg.Record, command: HostCommand, phase: Phase) -> None:
        shown = (
            command.expected_game_id,
            command.expected_phase,
            command.expected_question_index,
            command.expected_revision,
        )
        actual = (game["id"], phase, game["question_index"], game["revision"])
        if game["phase"] != phase or shown != actual:
            raise _stale()

    # --- Answers ---------------------------------------------------------------------------

    async def answer(self, session: GameSession, request: AnswerRequest) -> None:
        try:
            value = parse_estimate(request.value)
        except InvalidEstimate:
            raise CupaError(
                422, "BAD_NUMBER", "Scrie un numar simplu, de exemplu 12,5. Fara separator de mii."
            ) from None
        async with self._locked() as (conn, game, now):
            self._require_game(game, request.game_id)
            me = await self._participant(conn, game, session)
            if me is None or not me["in_lot"]:
                raise CupaError(403, "NOT_PLAYING", "Nu esti in lotul acestei partide.")
            stored = await conn.fetchval(
                "SELECT value FROM cupa_answers"
                " WHERE game_id = $1 AND question_index = $2 AND participant_id = $3",
                game["id"],
                request.question_index,
                me["id"],
            )
            if stored is not None:
                if stored == value:
                    return  # a retry of an answer that arrived
                raise CupaError(409, "ALREADY_ANSWERED", "Estimarea ta este deja trimisa.")
            if game["phase"] != Phase.OPEN or game["question_index"] != request.question_index:
                raise CupaError(409, "NOT_OPEN", "Timpul pentru aceasta intrebare a expirat.")
            await conn.execute(
                "INSERT INTO cupa_answers"
                " (game_id, question_index, participant_id, value, submitted_at)"
                " VALUES ($1, $2, $3, $4, $5)",
                game["id"],
                game["question_index"],
                me["id"],
                value,
                now,
            )
            await self._touch(conn, game)
            await self._settle(conn, game, now)

    # --- Phase materialization -------------------------------------------------------------

    @asynccontextmanager
    async def _locked(self) -> AsyncIterator[tuple[asyncpg.Connection, asyncpg.Record, datetime]]:
        """The current game, row-locked and settled, with the clock read *after* the lock."""
        async with self._db.transaction() as conn:
            game = await conn.fetchrow(f"{_CURRENT_GAME} FOR UPDATE")
            while game is None:  # no game yet, or it was replaced while we waited for its lock
                await self._ensure_game(conn, self._clock())
                game = await conn.fetchrow(f"{_CURRENT_GAME} FOR UPDATE")
            now = self._clock()
            yield conn, await self._settle(conn, game, now), now

    async def _ensure_game(self, conn: asyncpg.Connection, now: datetime) -> None:
        game_id = await conn.fetchval(
            "INSERT INTO cupa_games (created_at) VALUES ($1)"
            " ON CONFLICT ((true)) WHERE superseded_at IS NULL DO NOTHING RETURNING id",
            now,
        )
        if game_id is None:
            return
        await conn.executemany(
            "INSERT INTO cupa_participants (game_id, seat, name, is_host) VALUES ($1, $2, $3, $4)",
            [
                (game_id, seat, name, name == self._settings.cupa_host_name)
                for seat, name in enumerate(self._settings.cupa_roster, start=1)
            ],
        )

    async def _settle(
        self, conn: asyncpg.Connection, game: asyncpg.Record, now: datetime
    ) -> asyncpg.Record:
        """Apply every transition that is due. The caller holds the game's row lock."""
        phase = game["phase"]
        if phase == Phase.COUNTDOWN and now >= game["opens_at"]:
            phase = Phase.OPEN
            await self._set_phase(conn, game, phase, None)
        if phase == Phase.OPEN and (
            now >= game["closes_at"] or await self._everyone_answered(conn, game)
        ):
            await self._score(conn, game)
            last = not await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM cupa_questions WHERE pack_id = $1 AND position > $2)",
                game["pack_id"],
                game["question_index"],
            )
            phase = Phase.FINISHED if last else Phase.RESULTS
            await self._set_phase(conn, game, phase, now if last else None)
        if phase == game["phase"]:
            return game
        return await conn.fetchrow("SELECT * FROM cupa_games WHERE id = $1", game["id"])

    @staticmethod
    async def _set_phase(
        conn: asyncpg.Connection, game: asyncpg.Record, phase: Phase, finished_at: datetime | None
    ) -> None:
        await conn.execute(
            "UPDATE cupa_games SET phase = $2, finished_at = $3, revision = revision + 1,"
            " seq = seq + 1 WHERE id = $1",
            game["id"],
            phase.value,
            finished_at,
        )

    @staticmethod
    async def _everyone_answered(conn: asyncpg.Connection, game: asyncpg.Record) -> bool:
        return await conn.fetchval(
            """
            SELECT NOT EXISTS (
                SELECT 1 FROM cupa_participants p
                WHERE p.game_id = $1 AND p.in_lot AND NOT EXISTS (
                    SELECT 1 FROM cupa_answers a WHERE a.game_id = $1 AND a.question_index = $2
                      AND a.participant_id = p.id
                )
            )
            """,
            game["id"],
            game["question_index"],
        )

    @staticmethod
    async def _score(conn: asyncpg.Connection, game: asyncpg.Record) -> None:
        index = game["question_index"]
        correct = await conn.fetchval(
            "SELECT correct FROM cupa_questions WHERE pack_id = $1 AND position = $2",
            game["pack_id"],
            index,
        )
        rows = await conn.fetch(
            """
            SELECT p.id, a.value FROM cupa_participants p
            LEFT JOIN cupa_answers a
              ON a.game_id = p.game_id AND a.participant_id = p.id AND a.question_index = $2
            WHERE p.game_id = $1 AND p.in_lot
            """,
            game["id"],
            index,
        )
        # Plain INSERT: the row lock makes this run once, and the primary key proves it.
        await conn.executemany(
            "INSERT INTO cupa_results (game_id, question_index, participant_id, value, points)"
            " VALUES ($1, $2, $3, $4, $5)",
            [
                (game["id"], index, row["id"], row["value"], score(correct, row["value"]))
                for row in rows
            ],
        )

    async def pulse(self) -> Pulse | None:
        """Materialize due phases and report the game's position, for the event hub."""
        async with self._db.acquire() as conn:
            game = await conn.fetchrow(_CURRENT_GAME)
        if game is None:
            return None
        if self._due(game):
            async with self._locked() as (conn, _, _):
                game = await conn.fetchrow(_CURRENT_GAME)
        next_due = {Phase.COUNTDOWN: game["opens_at"], Phase.OPEN: game["closes_at"]}
        return Pulse(game["id"], game["seq"], next_due.get(Phase(game["phase"])))

    def _due(self, game: asyncpg.Record) -> bool:
        now = self._clock()
        return (game["phase"] == Phase.COUNTDOWN and now >= game["opens_at"]) or (
            game["phase"] == Phase.OPEN and now >= game["closes_at"]
        )

    # --- Lookups and guards ----------------------------------------------------------------

    @staticmethod
    def _require_game(game: asyncpg.Record, game_id: UUID) -> None:
        if game["id"] != game_id:
            raise _stale()

    @staticmethod
    async def _seat(conn: asyncpg.Connection, game: asyncpg.Record, seat: int) -> asyncpg.Record:
        row = None
        if 0 < seat < 1000:
            row = await conn.fetchrow(
                "SELECT * FROM cupa_participants WHERE game_id = $1 AND seat = $2", game["id"], seat
            )
        if row is None:
            raise CupaError(404, "NO_SEAT", "Locul acesta nu exista.")
        return row

    @staticmethod
    async def _participant(
        conn: asyncpg.Connection, game: asyncpg.Record, session: GameSession
    ) -> asyncpg.Record | None:
        return await conn.fetchrow(
            "SELECT * FROM cupa_participants WHERE game_id = $1 AND session_id = $2",
            game["id"],
            session.id,
        )

    async def _require_host(
        self, conn: asyncpg.Connection, game: asyncpg.Record, session: GameSession
    ) -> None:
        me = await self._participant(conn, game, session)
        if me is None or not me["is_host"]:
            raise CupaError(403, "HOST_ONLY", "Doar gazda poate face asta.")

    @staticmethod
    async def _touch(conn: asyncpg.Connection, game: asyncpg.Record) -> None:
        """Mark a visible change that is not a transition: it must not void a host's dialog."""
        await conn.execute("UPDATE cupa_games SET seq = seq + 1 WHERE id = $1", game["id"])

    # --- Snapshot --------------------------------------------------------------------------

    async def snapshot(self, session: GameSession) -> Snapshot:
        """What this session may see right now."""
        now = self._clock()
        async with self._db.acquire() as conn:
            game = await conn.fetchrow(_CURRENT_GAME)
            await conn.execute(
                """
                UPDATE cupa_participants SET last_seen_at = $2
                WHERE session_id = $1 AND (last_seen_at IS NULL OR last_seen_at < $3)
                """,
                session.id,
                now,
                now - _PRESENCE_WRITE_EVERY,
            )
        if game is None or self._due(game):
            async with self._locked():
                pass  # taking the lock creates and settles the game
        # One consistent read: the phase that decides what is published, and the content.
        async with (
            self._db.acquire() as conn,
            conn.transaction(isolation="repeatable_read", readonly=True),
        ):
            return await self._view(conn, session)

    async def _view(self, conn: asyncpg.Connection, session: GameSession) -> Snapshot:
        game = await conn.fetchrow(_CURRENT_GAME)
        people = await conn.fetch(
            "SELECT * FROM cupa_participants WHERE game_id = $1 ORDER BY seat", game["id"]
        )
        demo = await conn.fetchval("SELECT demo FROM cupa_packs WHERE id = $1", game["pack_id"])
        # The set's outline: which round each question belongs to, without any question.
        outline = await conn.fetch(
            "SELECT round, round_title FROM cupa_questions WHERE pack_id = $1 ORDER BY position",
            game["pack_id"],
        )
        rounds = [row["round"] for row in outline]
        phase = Phase(game["phase"])
        index = game["question_index"]
        me = next((p for p in people if p["session_id"] == session.id), None)
        now = self._clock()

        answers = await conn.fetch(
            "SELECT participant_id, value FROM cupa_answers"
            " WHERE game_id = $1 AND question_index = $2",
            game["id"],
            index,
        )
        own = next((a["value"] for a in answers if me and a["participant_id"] == me["id"]), None)

        # The gate. Nothing about a question is even read before its phase allows it, and phones
        # without a seat see only the final result.
        question: QuestionView | None = None
        result: ResultView | None = None
        revealed = phase == Phase.FINISHED or (phase == Phase.RESULTS and me is not None)
        if revealed or (phase == Phase.OPEN and me is not None):
            row = await conn.fetchrow(
                "SELECT prompt, hint, unit FROM cupa_questions"
                " WHERE pack_id = $1 AND position = $2",
                game["pack_id"],
                index,
            )
            question = QuestionView(prompt=row["prompt"], hint=row["hint"], unit=row["unit"])
        if revealed:
            result = await self._result(conn, game, people, rounds)

        return Snapshot(
            game_id=game["id"],
            game_number=game["number"],
            seq=game["seq"],
            revision=game["revision"],
            phase=phase,
            demo=bool(demo),
            sets=await self._sets(conn) if phase == Phase.LOBBY and me and me["is_host"] else [],
            server_now=_epoch_ms(self._clock()),
            opens_at=_epoch_ms(game["opens_at"]),
            closes_at=_epoch_ms(game["closes_at"]),
            round=RoundView(
                number=rounds[index - 1], total=rounds[-1], title=outline[index - 1]["round_title"]
            )
            if index
            else None,
            question_index=index,
            total=len(outline),
            lot_size=sum(p["in_lot"] for p in people),
            answered_count=len(answers),
            roster=[
                SeatView(
                    seat=p["seat"],
                    name=p["name"],
                    state="mine" if p is me else "free" if p["session_id"] is None else "taken",
                    is_host=p["is_host"],
                    connected=p["session_id"] is not None
                    and p["last_seen_at"] is not None
                    and now - p["last_seen_at"] < _CONNECTED_WITHIN,
                    in_lot=p["in_lot"],
                )
                for p in people
            ],
            me=MeView(seat=me["seat"], name=me["name"], is_host=me["is_host"], in_lot=me["in_lot"])
            if me
            else None,
            question=question,
            own_submission=None if own is None else canonical(own),
            result=result,
            allowed_actions=_allowed_actions(phase, me, answered=own is not None),
        )

    @staticmethod
    async def _sets(conn: asyncpg.Connection) -> list[SetView]:
        rows = await conn.fetch(
            """
            SELECT k.id, k.name, k.demo,
                (SELECT count(*) FROM cupa_questions q WHERE q.pack_id = k.id) AS questions,
                EXISTS (SELECT 1 FROM cupa_games g JOIN cupa_results r ON r.game_id = g.id
                        WHERE g.pack_id = k.id) AS played
            FROM cupa_packs k WHERE k.active ORDER BY k.demo, k.imported_at, k.name
            """
        )
        return [SetView(**row) for row in rows]

    @staticmethod
    async def _result(
        conn: asyncpg.Connection,
        game: asyncpg.Record,
        people: list[asyncpg.Record],
        rounds: list[int],
    ) -> ResultView:
        index = game["question_index"]
        solution = await conn.fetchrow(
            "SELECT correct, fact, source_title, source_url, reference_date FROM cupa_questions"
            " WHERE pack_id = $1 AND position = $2",
            game["pack_id"],
            index,
        )
        results = await conn.fetch(
            "SELECT question_index, participant_id, value, points FROM cupa_results"
            " WHERE game_id = $1",
            game["id"],
        )
        seats = {p["id"]: p["seat"] for p in people}
        names = {p["seat"]: p["name"] for p in people}

        def table(rows: Iterable[asyncpg.Record]) -> list[StandingRow]:
            return [
                StandingRow(name=names[s.seat], **vars(s))
                for s in standings((seats[r["participant_id"]], r["points"]) for r in rows)
            ]

        current = [r for r in results if r["question_index"] == index]
        current.sort(key=lambda r: (-r["points"], seats[r["participant_id"]]))
        round_ends = index == len(rounds) or rounds[index] != rounds[index - 1]
        return ResultView(
            correct=canonical(solution["correct"]),
            max_points=EXACT_POINTS * index,
            fact=solution["fact"],
            source_title=solution["source_title"],
            source_url=solution["source_url"],
            reference_date=solution["reference_date"],
            rows=[
                ResultRow(
                    seat=seats[r["participant_id"]],
                    name=names[seats[r["participant_id"]]],
                    value=None if r["value"] is None else canonical(r["value"]),
                    error_label=None
                    if r["value"] is None
                    else error_label(solution["correct"], r["value"]),
                    points=r["points"],
                )
                for r in current
            ],
            standings=table(results),
            round_standings=table(
                r for r in results if rounds[r["question_index"] - 1] == rounds[index - 1]
            )
            if round_ends
            else None,
        )


def _epoch_ms(moment: datetime | None) -> float | None:
    return None if moment is None else moment.timestamp() * 1000


def _allowed_actions(phase: Phase, me: asyncpg.Record | None, *, answered: bool) -> list[Action]:
    if me is None:
        return ["join"]
    actions: list[Action] = []
    if phase == Phase.LOBBY:
        actions.append("leave")
    if phase == Phase.OPEN and me["in_lot"] and not answered:
        actions.append("answer")
    if me["is_host"]:
        actions.append("release")
        if phase == Phase.LOBBY:
            actions.append("start")
        elif phase == Phase.RESULTS:
            actions.append("next")
        elif phase == Phase.FINISHED:
            actions.append("newGame")
        if phase != Phase.LOBBY:
            actions.append("reset")
    return actions
