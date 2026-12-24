"""Pure scoring rules: parsing an estimate, points, error labels, standings.

Everything is exact (``Decimal`` / ``Fraction``); rounding exists only in :func:`error_label`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

# At most 12 integer digits and 6 decimals; ``[0-9]`` (not ``\d``) keeps out non-ASCII digits.
_NUMBER_RE = re.compile(r"[0-9]{1,12}(?:[.,][0-9]{1,6})?")

# (max error in percent, points), strictest first. Bounds are inclusive.
_BANDS: tuple[tuple[int, int], ...] = ((5, 4), (20, 3), (30, 2), (50, 1))
EXACT_POINTS = 7
_LABEL_BOUNDS = (0, *(bound for bound, _ in _BANDS))
_LABEL_MAX_DECIMALS = 6


class InvalidEstimate(ValueError):
    """The submitted text is not a plain non-negative decimal number."""


def parse_estimate(raw: str) -> Decimal:
    """Parse ``12``, ``12.5`` or ``12,5``. No sign, exponent, or thousands separator."""
    text = raw.strip()
    if not _NUMBER_RE.fullmatch(text):
        raise InvalidEstimate("not a plain decimal number")
    return Decimal(text.replace(",", "."))


def canonical(value: Decimal) -> str:
    """Plain notation without trailing zeros (``2.50`` → ``2.5``, ``100`` → ``100``)."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def score(correct: Decimal, estimate: Decimal | None) -> int:
    """Symmetric precision score; an over-estimate is worth the same as an under-estimate."""
    if correct <= 0:
        raise ValueError("the correct value must be strictly positive")
    if estimate is None:
        return 0
    if estimate == correct:
        return EXACT_POINTS
    scaled_error = 100 * abs(estimate - correct)
    for percent, points in _BANDS:
        if scaled_error <= percent * correct:
            return points
    return 0


def error_label(correct: Decimal, estimate: Decimal) -> str:
    """The relative error for display, never rounded across a scoring boundary.

    ``5.0001`` must not read "5%", and an inexact answer must not read "0%": decimals are added
    until the rounded figure sits on the same side of every boundary as the exact one.
    """
    exact = 100 * abs(Fraction(estimate) - Fraction(correct)) / Fraction(correct)
    for decimals in range(1, _LABEL_MAX_DECIMALS + 1):
        quantum = Decimal(1).scaleb(-decimals)
        # 60 significant digits are plenty for any value _NUMBER_RE admits.
        scaled = exact * 10**decimals
        rounded = Decimal(int((scaled + Fraction(1, 2)) // 1)) * quantum
        rounded = rounded.quantize(quantum, rounding=ROUND_HALF_UP)
        if all(_side(Fraction(rounded), b) == _side(exact, b) for b in _LABEL_BOUNDS):
            return canonical(rounded).replace(".", ",") + "%"
    nearest = min(_LABEL_BOUNDS, key=lambda b: abs(exact - b))
    if nearest == 0:
        return "sub 0,000001%"
    return f"{'peste' if exact > nearest else 'sub'} {nearest}%"


def _side(value: Fraction, bound: int) -> int:
    return (value > bound) - (value < bound)


@dataclass(frozen=True)
class Standing:
    place: int
    seat: int
    points: int
    exact: int


def standings(results: Iterable[tuple[int, int]]) -> list[Standing]:
    """Rank ``(seat, points)`` results. Equal points share a place (1, 1, 3).

    The number of exact answers is informative only: it never breaks a tie.
    """
    points: dict[int, int] = {}
    exact: dict[int, int] = {}
    for seat, earned in results:
        points[seat] = points.get(seat, 0) + earned
        exact[seat] = exact.get(seat, 0) + (earned == EXACT_POINTS)
    ordered = sorted(points, key=lambda seat: (-points[seat], seat))
    return [
        Standing(
            place=1 + sum(1 for other in points.values() if other > points[seat]),
            seat=seat,
            points=points[seat],
            exact=exact[seat],
        )
        for seat in ordered
    ]
