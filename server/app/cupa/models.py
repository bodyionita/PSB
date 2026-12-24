"""Wire models for the quiz API (camelCase JSON, ADR-066)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class Phase(StrEnum):
    LOBBY = "LOBBY"
    COUNTDOWN = "COUNTDOWN"
    OPEN = "OPEN"
    RESULTS = "RESULTS"
    FINISHED = "FINISHED"  # the results of the last question, plus the final standings


Action = Literal["join", "leave", "start", "answer", "next", "release", "newGame", "reset"]


class Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# --- Requests ---
class EnterRequest(Wire):
    code: str = Field(min_length=1, max_length=100)


class JoinRequest(Wire):
    game_id: UUID
    seat: int
    host_code: str | None = Field(default=None, max_length=100)


class LeaveRequest(Wire):
    game_id: UUID


class ReleaseRequest(Wire):
    game_id: UUID
    seat: int


class AnswerRequest(Wire):
    game_id: UUID
    question_index: int
    value: str = Field(max_length=40)


class ResetRequest(Wire):
    """Names only the game: a question that closes behind the dialog must not void the reset."""

    expected_game_id: UUID
    idempotency_key: UUID


class HostCommand(ResetRequest):
    """What the host's screen showed when they confirmed. The server derives the target itself."""

    expected_phase: Phase
    expected_question_index: int
    expected_revision: int


class StartRequest(HostCommand):
    set_id: UUID
    absent_seats: list[int] = Field(default=[], max_length=50)


# --- Responses ---
class StatusResponse(Wire):
    """The only anonymous view: no names, no game content."""

    enabled: bool
    session: Literal["none", "entered", "seated"] = "none"
    name: str | None = None


class SeatView(Wire):
    seat: int
    name: str
    state: Literal["free", "taken", "mine"]
    is_host: bool
    connected: bool
    in_lot: bool


class MeView(Wire):
    seat: int
    name: str
    is_host: bool
    in_lot: bool


class RoundView(Wire):
    number: int
    total: int
    title: str


class SetView(Wire):
    """A question set the host can start, in numbers."""

    id: UUID
    name: str
    questions: int
    demo: bool
    played: bool  # some of its answers were already shown in a game


class QuestionView(Wire):
    prompt: str
    hint: str | None
    unit: str


class ResultRow(Wire):
    seat: int
    name: str
    value: str | None
    error_label: str | None
    points: int


class StandingRow(Wire):
    place: int
    seat: int
    name: str
    points: int
    exact: int


class ResultView(Wire):
    correct: str
    max_points: int  # for a perfect game so far
    fact: str
    source_title: str
    source_url: str
    reference_date: date
    rows: list[ResultRow]
    standings: list[StandingRow]
    round_standings: list[StandingRow] | None  # only on the last question of a round


class Snapshot(Wire):
    game_id: UUID
    game_number: int
    seq: int
    revision: int
    phase: Phase
    demo: bool
    sets: list[SetView]  # for the host, in the lobby
    server_now: float  # epoch milliseconds, like the two below
    opens_at: float | None
    closes_at: float | None
    round: RoundView | None
    question_index: int
    total: int  # 0 until a set is chosen by starting
    lot_size: int
    answered_count: int
    roster: list[SeatView]
    me: MeView | None
    question: QuestionView | None
    own_submission: str | None
    result: ResultView | None
    allowed_actions: list[Action]
