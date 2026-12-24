"""Cupa Faraonului pure rules: scoring, parsing, labels, standings, pack validation, codes."""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Settings
from app.cupa import access
from app.cupa.access import FailureLimiter, code_matches, config_problem
from app.cupa.pack import PackError, load_pack
from app.cupa.scoring import InvalidEstimate, error_label, parse_estimate, score, standings

CASES = json.loads((Path(__file__).parent / "data/cupa_accuracy_cases.json").read_text())
DEMO = Path(__file__).parent.parent / "app/cupa/demo_pack.json"


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['correct']}~{c['estimate']}")
def test_kit_accuracy_cases(case):
    estimate = None if case["estimate"] is None else parse_estimate(case["estimate"])
    assert score(Decimal(case["correct"]), estimate) == case["expectedPoints"]


@pytest.mark.parametrize(
    ("estimate", "points"),
    [
        ("100", 7),
        ("95", 4),
        ("105", 4),
        ("94.9999", 3),
        ("105.0001", 3),
        ("80", 3),
        ("120", 3),
        ("79.9999", 2),
        ("120.0001", 2),
        ("70", 2),
        ("130", 2),
        ("69.9999", 1),
        ("130.0001", 1),
        ("50", 1),
        ("150", 1),
        ("49.9999", 0),
        ("150.0001", 0),
        ("0", 0),
        ("999999999999.999999", 0),
    ],
)
def test_thresholds_are_inclusive_and_symmetric(estimate, points):
    assert score(Decimal(100), parse_estimate(estimate)) == points


def test_scoring_is_exact_at_the_largest_and_smallest_magnitudes():
    big = Decimal("999999999999.999999")
    assert score(big, big) == 7
    assert score(big, big - Decimal("0.000001")) == 4
    tiny = Decimal("0.000001")
    assert score(tiny, tiny) == 7
    assert score(tiny, Decimal("0.000002")) == 0


def test_a_real_answer_of_zero_is_rejected():
    with pytest.raises(ValueError):
        score(Decimal(0), Decimal(0))


@pytest.mark.parametrize(
    ("raw", "value"),
    [("12,5", "12.5"), ("12.5", "12.5"), (" 0 ", "0"), ("007", "7"), ("1.000", "1")],
)
def test_parse_accepts_comma_and_dot(raw, value):
    assert parse_estimate(raw) == Decimal(value)


@pytest.mark.parametrize(
    "raw",
    ["", " ", "-1", "+1", "1e3", "NaN", "inf", "1,2,3", "1.000,5", "1 000", ".5", "5.", "0x1"]
    + ["1" * 13, "1.1234567", "١٢", "1_000", "12\n3"],
)
def test_parse_rejects_everything_else(raw):
    with pytest.raises(InvalidEstimate):
        parse_estimate(raw)


@pytest.mark.parametrize(
    ("correct", "estimate", "label"),
    [
        ("100", "100", "0%"),
        ("100", "105", "5%"),
        ("100", "105.0001", "5,0001%"),
        ("100", "94.9999", "5,0001%"),
        ("100", "104.99", "4,99%"),
        ("100", "150", "50%"),
        ("100", "150.0001", "50,0001%"),
        ("100", "100.01", "0,01%"),
        ("3", "4", "33,3%"),
        ("1", "3", "200%"),
        ("100", "0", "100%"),
        ("999999999999", "999999999999.000001", "sub 0,000001%"),
        ("999999999999.999999", "1049999999999.999999", "peste 5%"),
    ],
)
def test_error_label_never_crosses_a_boundary(correct, estimate, label):
    correct, estimate = Decimal(correct), Decimal(estimate)
    assert error_label(correct, estimate) == label


def test_equal_scores_share_a_place_whatever_the_exact_count():
    # Seat 1: 7 + 1. Seat 2: 4 + 4. Seat 3: 2. Seat 4: nothing.
    table = standings([(1, 7), (1, 1), (2, 4), (2, 4), (3, 2), (4, 0)])
    assert [(s.place, s.seat, s.points, s.exact) for s in table] == [
        (1, 1, 8, 1),
        (1, 2, 8, 0),
        (3, 3, 2, 0),
        (4, 4, 0, 0),
    ]


# --- pack ------------------------------------------------------------------------------------


def _demo() -> dict:
    return json.loads(DEMO.read_text())


def test_demo_pack_is_valid_even_with_a_bom():
    pack = load_pack(b"\xef\xbb\xbf" + DEMO.read_bytes())
    assert pack.demo and len(pack.questions) == 26 and pack.rounds == 5


def test_a_bare_list_is_a_real_set_versioned_by_its_content():
    questions = _demo()["questions"]
    questions[1]["correctDecimal"] = 2.5
    questions[2]["correctDecimal"] = 5  # numbers are as good as text, and stay exact
    questions[3]["conversion"] = {"unitsPerEuro": "4.97"}
    questions[4]["contextSources"] = [{"sourceTitle": "x"}]
    questions[5]["promptRo"] = "Intrebare demo 6 despre „Café Müller” in m²?"
    questions.reverse()  # the order in the file does not matter
    with pytest.raises(PackError):  # the host picks by name, so there must be one
        load_pack(json.dumps(questions).encode())
    pack = load_pack(json.dumps(questions).encode(), "Setul 1")
    assert pack.name == "Setul 1" and not pack.demo and pack.version.startswith("set-")
    assert [q.id for q in pack.questions] == [f"demo-{i:02}" for i in range(1, 27)]
    assert [q.correct_decimal for q in pack.questions[1:3]] == ["2.5", "5"]
    renamed = load_pack(json.dumps(questions).encode(), "Rezerva")
    assert (renamed.version, renamed.digest) == (pack.version, pack.digest)
    questions[0]["factRo"] += " Altfel."
    assert load_pack(json.dumps(questions).encode(), "Setul 1").version != pack.version


@pytest.mark.parametrize("sizes", [(1,), (3, 1), (7, 7, 7)])
def test_a_set_can_have_any_shape(sizes):
    raw = _demo()
    shape = [(r, p) for r, size in enumerate(sizes, 1) for p in range(1, size + 1)]
    raw["questions"] = raw["questions"][: len(shape)]
    for question, (number, position) in zip(raw["questions"], shape, strict=True):
        question.update(round=number, position=position, roundTitleRo=f"Runda {number}")
    assert load_pack(json.dumps(raw).encode()).rounds == len(sizes)


@pytest.mark.parametrize(
    ("position", "field", "value"),
    [
        (3, "correctDecimal", "0"),
        (3, "correctDecimal", "-4"),
        (3, "correctDecimal", "1,5"),
        (3, "correctDecimal", True),
        (3, "correctDecimal", 1e30),
        (3, "hintRo", ""),
        (3, "roundTitleRo", "Alta runda"),
        (3, "unit", ""),
        (3, "sourceUrl", "http://example.com"),
        (3, "referenceDate", "ieri"),
        (3, "promptRo", "Ce lungime are SECRETUL în kilometri?"),
        (3, "round", 1),
        (3, "round", 6),
        (3, "position", 2),
        (3, "id", "demo-01"),
        (3, "surprise", "x"),
    ],
)
def test_bad_packs_are_rejected_without_echoing_content(position, field, value):
    raw = copy.deepcopy(_demo())
    raw["questions"][position - 1][field] = value
    with pytest.raises(PackError) as caught:
        load_pack(json.dumps(raw).encode())
    assert "SECRETUL" not in str(caught.value)
    assert "Intrebare demo" not in str(caught.value)


def test_gaps_empty_sets_and_broken_json_are_rejected():
    raw = _demo()
    missing_question = {**raw, "questions": raw["questions"][:4] + raw["questions"][5:]}
    missing_round = {**raw, "questions": raw["questions"][2:]}
    for bad in (
        missing_question,
        missing_round,
        {**raw, "questions": []},
        {**raw, "name": " "},
        [],
    ):
        with pytest.raises(PackError):
            load_pack(json.dumps(bad).encode())
    with pytest.raises(PackError):
        load_pack(b"{")


# --- access ----------------------------------------------------------------------------------

GOOD = {
    "cupa_enabled": True,
    "cupa_roster": "Ana,Bob,Gazda",
    "cupa_host_name": "Gazda",
    "cupa_group_code": "piramida",
    "cupa_host_code": "sarcofag-42",
}


def test_config_is_off_by_default_and_complete_when_filled():
    assert Settings().cupa_enabled is False
    assert config_problem(Settings(**GOOD)) is None


@pytest.mark.parametrize(
    "change",
    [
        {"cupa_roster": ""},
        {"cupa_roster": "Ana,ana"},
        {"cupa_host_name": "Altcineva"},
        {"cupa_group_code": ""},
        {"cupa_host_code": "scurt"},
        {"cupa_host_code": "PIRAMIDA"},
        {"cupa_group_code": "# SECRET, at least 4 characters"},
    ],
)
def test_incomplete_config_is_named_without_values(change):
    problem = config_problem(Settings(**{**GOOD, **change}))
    assert problem and "sarcofag" not in problem and "piramida" not in problem.lower()


@pytest.mark.parametrize(
    ("raw", "enabled"), [("true ", True), ("TRUE", True), ("da", False), ("", False), ("0", False)]
)
def test_a_mistyped_switch_leaves_the_quiz_off_and_the_service_bootable(raw, enabled):
    assert Settings(cupa_enabled=raw).cupa_enabled is enabled


def test_codes_ignore_case_and_padding_but_an_empty_code_never_matches():
    assert code_matches("Piramida", " piramida ")
    assert not code_matches("Piramida", "piramid")
    assert not code_matches("", "")


def test_only_failures_count_towards_the_limit(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(access.time, "monotonic", lambda: now[0])
    limiter = FailureLimiter(2)
    assert not limiter.blocked("a")
    limiter.record_failure("a")
    limiter.record_failure("a")
    assert limiter.blocked("a") and not limiter.blocked("b")
    now[0] = 61.0
    assert not limiter.blocked("a")
