"""The private question set: format and validation.

A set is loaded into Postgres through the CLI and is never committed: this repo is public and the
organizer plays too. Validation messages name a question and a field, never the content.

Two shapes are accepted: ``{"version", "name", "demo", "questions"}``, or just the list of
questions, which is then a real set versioned by its content. The host picks a set by its name.
``position`` counts within its round; rounds can have any size and title.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import groupby
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.alias_generators import to_camel

from .scoring import canonical, parse_estimate

MAX_QUESTIONS = 100
# Beyond ASCII, what the bundled fonts draw and a prompt may need, foreign names included. Romanian
# itself goes without diacritics.
_EXTRA_CHARACTERS = frozenset("²³’„”–€àáäçèéêëíñóôöúü")


def _plain(value: str) -> str:
    if not value.isprintable() or any(
        not c.isascii() and c not in _EXTRA_CHARACTERS for c in value
    ):
        raise ValueError("must be printable text without Romanian diacritics")
    if value != value.strip():
        raise ValueError("must not have surrounding whitespace")
    return value


class PackError(ValueError):
    """The set is unusable. The message is safe to print (no question content)."""


class Question(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", hide_input_in_errors=True)

    id: str = Field(min_length=1, max_length=80)
    round: int = Field(ge=1)
    round_title_ro: str = Field(min_length=1, max_length=40)
    position: int = Field(ge=1)
    prompt_ro: str = Field(min_length=10, max_length=240)
    hint_ro: str | None = Field(default=None, min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=24)
    correct_decimal: str
    source_title: str = Field(min_length=3, max_length=200)
    source_url: str = Field(pattern=r"^https://[^\s]+$", max_length=600)
    reference_date: date
    fact_ro: str = Field(min_length=10, max_length=320)
    # The author's working notes: accepted, but neither stored nor shown.
    conversion: dict[str, Any] | None = Field(default=None, exclude=True)
    context_sources: list[dict[str, Any]] | None = Field(default=None, exclude=True)

    @field_validator("round_title_ro", "prompt_ro", "hint_ro", "unit", "fact_ro")
    @classmethod
    def _plain_text(cls, value: str | None) -> str | None:
        return None if value is None else _plain(value)

    @field_validator("correct_decimal", mode="before")
    @classmethod
    def _number_as_text(cls, value: object) -> object:
        return str(value) if type(value) is int else value

    @field_validator("correct_decimal")
    @classmethod
    def _positive_decimal(cls, value: str) -> str:
        if "," in value or parse_estimate(value) <= 0:
            raise ValueError("must be a strictly positive decimal with a dot separator")
        return canonical(Decimal(value))

    @property
    def correct(self) -> Decimal:
        return Decimal(self.correct_decimal)


class Pack(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    version: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,59}$")
    name: str = Field(min_length=1, max_length=40)
    demo: bool
    questions: list[Question] = Field(min_length=1, max_length=MAX_QUESTIONS)

    _plain_name = field_validator("name")(_plain)

    @model_validator(mode="after")
    def _complete_and_unique(self) -> Pack:
        """Sort into playing order. A question's place in the list is its number in the game."""
        self.questions.sort(key=lambda q: (q.round, q.position))
        rounds = {number: list(group) for number, group in groupby(self.questions, _round)}
        if list(rounds) != list(range(1, len(rounds) + 1)):
            raise ValueError("rounds must be numbered 1, 2, 3… without gaps")
        for number, group in rounds.items():
            if [q.position for q in group] != list(range(1, len(group) + 1)):
                raise ValueError(f"round {number} must have the positions 1..{len(group)}")
            if len({q.round_title_ro for q in group}) > 1:
                raise ValueError(f"round {number} has more than one title")
        for field in ("id", "prompt_ro"):
            repeated = Counter(getattr(q, field).casefold() for q in self.questions)
            if max(repeated.values()) > 1:
                raise ValueError(f"duplicate {field}")
        return self

    @property
    def rounds(self) -> int:
        return self.questions[-1].round

    @property
    def digest(self) -> str:
        """Content hash; tells a harmless re-import from a changed set with a reused version."""
        content = self.model_dump(mode="json", exclude={"name"})
        payload = json.dumps(content, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(payload.encode()).hexdigest()


def _round(question: Question) -> int:
    return question.round


def load_pack(raw: bytes, name: str | None = None) -> Pack:
    """Parse and validate a set (UTF-8 JSON, BOM tolerated: PowerShell pipes may add one).

    ``name`` names a bare list, or overrides the name in the file.
    """
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_float=str)  # 2.5 stays exactly 2.5
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise PackError("the set is not valid UTF-8 JSON") from None
    if isinstance(data, list):
        content = json.dumps(data, sort_keys=True, ensure_ascii=True).encode()
        version = f"set-{hashlib.sha256(content).hexdigest()[:12]}"
        data = {"version": version, "demo": False, "questions": data}
    if name is not None and isinstance(data, dict):
        data["name"] = name
    try:
        return Pack.model_validate(data)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in error['loc']) or 'set'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        raise PackError("invalid set\n  " + "\n  ".join(problems)) from None
