"""The private question pack: format and validation.

A pack is loaded into Postgres through the CLI and is never committed: this repo is public and the
organizer plays too. Validation messages name a position and a field, never the content.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.alias_generators import to_camel

from .scoring import canonical, parse_estimate

ROUND_TITLES: tuple[str, ...] = (
    "Welcome to Egypt",
    "Useless Knowledge",
    "The Price Is Right",
    "What the Actual Fuck?!",
)
QUESTIONS_PER_ROUND = 5
TOTAL_QUESTIONS = QUESTIONS_PER_ROUND * len(ROUND_TITLES)


def round_of(position: int) -> int:
    """1-based round of a 1-based question position."""
    return (position - 1) // QUESTIONS_PER_ROUND + 1


class PackError(ValueError):
    """The pack is unusable. The message is safe to print (no question content)."""


class Question(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", hide_input_in_errors=True)

    id: str = Field(min_length=1, max_length=80)
    round: int = Field(ge=1, le=len(ROUND_TITLES))
    position: int = Field(ge=1, le=TOTAL_QUESTIONS)
    prompt_ro: str = Field(min_length=10, max_length=240)
    unit: str = Field(min_length=1, max_length=24)
    correct_decimal: str
    source_title: str = Field(min_length=3, max_length=200)
    source_url: str = Field(pattern=r"^https://[^\s]+$", max_length=600)
    reference_date: date
    fact_ro: str = Field(min_length=10, max_length=320)

    @field_validator("prompt_ro", "unit", "fact_ro")
    @classmethod
    def _plain_ascii(cls, value: str) -> str:
        if not value.isascii() or not value.isprintable():
            raise ValueError("must be printable ASCII (Romanian without diacritics)")
        if value != value.strip():
            raise ValueError("must not have surrounding whitespace")
        return value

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
    demo: bool
    questions: list[Question]

    @model_validator(mode="after")
    def _complete_and_unique(self) -> Pack:
        positions = sorted(q.position for q in self.questions)
        if positions != list(range(1, TOTAL_QUESTIONS + 1)):
            raise ValueError(f"needs exactly the positions 1..{TOTAL_QUESTIONS}")
        misplaced = [q.position for q in self.questions if q.round != round_of(q.position)]
        if misplaced:
            raise ValueError(f"round does not match position at {misplaced}")
        for field in ("id", "prompt_ro"):
            repeated = Counter(getattr(q, field).casefold() for q in self.questions)
            if max(repeated.values()) > 1:
                raise ValueError(f"duplicate {field}")
        self.questions.sort(key=lambda q: q.position)
        return self

    @property
    def digest(self) -> str:
        """Content hash; tells a harmless re-import from a changed pack with a reused version."""
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(payload.encode()).hexdigest()


def load_pack(raw: bytes) -> Pack:
    """Parse and validate pack JSON (UTF-8, BOM tolerated: PowerShell pipes may add one)."""
    try:
        return Pack.model_validate(json.loads(raw.decode("utf-8-sig")))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise PackError("the pack is not valid UTF-8 JSON") from None
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in error['loc']) or 'pack'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        raise PackError("invalid pack\n  " + "\n  ".join(problems)) from None
