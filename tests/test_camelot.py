"""Тесты модуля камелота: чистые функции, покрываем плотно."""

from __future__ import annotations

import pytest

from rbmate.camelot import CamelotKey, describe_relation, parse_key, wheel_distance

# Полное соответствие классической нотации и колеса Камелота.
CLASSIC_TO_CAMELOT = [
    ("Abm", "1A"), ("G#m", "1A"),
    ("Ebm", "2A"), ("D#m", "2A"),
    ("Bbm", "3A"), ("A#m", "3A"),
    ("Fm", "4A"),
    ("Cm", "5A"),
    ("Gm", "6A"),
    ("Dm", "7A"),
    ("Am", "8A"),
    ("Em", "9A"),
    ("Bm", "10A"),
    ("F#m", "11A"), ("Gbm", "11A"),
    ("Dbm", "12A"), ("C#m", "12A"),
    ("B", "1B"),
    ("F#", "2B"), ("Gb", "2B"),
    ("Db", "3B"), ("C#", "3B"),
    ("Ab", "4B"), ("G#", "4B"),
    ("Eb", "5B"), ("D#", "5B"),
    ("Bb", "6B"), ("A#", "6B"),
    ("F", "7B"),
    ("C", "8B"),
    ("G", "9B"),
    ("D", "10B"),
    ("A", "11B"),
    ("E", "12B"),
]


@pytest.mark.parametrize("classic,camelot", CLASSIC_TO_CAMELOT)
def test_classic_notation(classic: str, camelot: str) -> None:
    assert str(parse_key(classic)) == camelot


@pytest.mark.parametrize("classic,camelot", CLASSIC_TO_CAMELOT)
def test_case_and_spacing_insensitive(classic: str, camelot: str) -> None:
    for variant in (classic.lower(), classic.upper(), f" {classic} ", classic.replace("#", "#")):
        assert str(parse_key(variant)) == camelot


@pytest.mark.parametrize("raw", ["9A", "9a", "10B", "12A", "1B", "A9", "b10"])
def test_camelot_codes_pass_through(raw: str) -> None:
    key = parse_key(raw)
    assert key is not None
    assert str(key) in ("9A", "10B", "12A", "1B")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Amin", "8A"),
        ("A min", "8A"),
        ("A minor", "8A"),
        ("Cmaj", "8B"),
        ("C major", "8B"),
        ("F#min", "11A"),
        ("Eb-maj", "5B"),
    ],
)
def test_verbose_mode_suffixes(raw: str, expected: str) -> None:
    assert str(parse_key(raw)) == expected


@pytest.mark.parametrize(
    "raw",
    [None, "", "   ", "H", "Xm", "13A", "0B", "99", "-", "???", "Кириллица", "A#x"],
)
def test_broken_input_returns_none(raw: str | None) -> None:
    assert parse_key(raw) is None


def test_non_string_input_returns_none() -> None:
    assert parse_key(42) is None  # type: ignore[arg-type]


def test_enharmonic_equivalents_match() -> None:
    assert parse_key("Dbm") == parse_key("C#m")
    assert parse_key("Gb") == parse_key("F#")
    assert parse_key("Abm") == parse_key("G#m")


def test_relative_major_minor_share_number() -> None:
    assert parse_key("Am").number == parse_key("C").number == 8
    assert parse_key("Em").number == parse_key("G").number == 9


def test_shift_wraps_around_wheel() -> None:
    assert str(CamelotKey(12, "A").shift(1)) == "1A"
    assert str(CamelotKey(1, "A").shift(-1)) == "12A"
    assert str(CamelotKey(5, "B").shift(7)) == "12B"
    assert CamelotKey(3, "A").shift(12) == CamelotKey(3, "A")


def test_flip_switches_mode() -> None:
    assert str(CamelotKey(8, "A").flip()) == "8B"
    assert CamelotKey(8, "A").flip().flip() == CamelotKey(8, "A")


def test_wheel_distance_is_circular() -> None:
    assert wheel_distance(CamelotKey(1, "A"), CamelotKey(12, "A")) == 1
    assert wheel_distance(CamelotKey(1, "A"), CamelotKey(7, "A")) == 6
    assert wheel_distance(CamelotKey(3, "A"), CamelotKey(3, "B")) == 0


@pytest.mark.parametrize("number,letter", [(0, "A"), (13, "A"), (5, "C"), (-1, "B")])
def test_invalid_camelot_key_rejected(number: int, letter: str) -> None:
    with pytest.raises(ValueError):
        CamelotKey(number, letter)


def test_describe_relation_wording() -> None:
    a = CamelotKey(9, "A")
    assert describe_relation(a, a) == "та же тональность"
    assert describe_relation(a, CamelotKey(9, "B")) == "смена лада, минор и мажор одного номера"
    assert describe_relation(a, CamelotKey(10, "A")) == "соседняя тональность"
    assert describe_relation(a, CamelotKey(4, "A")) == "энергетический скачок на +7"
    assert describe_relation(a, CamelotKey(11, "A")) == "через одну по колесу"
    assert describe_relation(a, CamelotKey(3, "B")) == "далёкая тональность"


def test_every_key_from_real_collection_parses() -> None:
    """Все 39 значений ScaleName, реально встречающиеся в master.db пользователя."""
    observed = [
        "Bm", "Abm", "Ebm", "Fm", "Em", "Gm", "Am", "9A", "2A", "10B", "1A", "4A",
        "5A", "9B", "3A", "11A", "10A", "7B", "C#m", "F#m", "G", "G#m", "Gb", "Ab",
        "Bbm", "Dm", "D", "Cm", "A", "Dbm", "C", "F#", "E", "C#", "Db", "Bb", "Eb",
        "B", "F",
    ]
    assert len(observed) == 39
    unparsed = [k for k in observed if parse_key(k) is None]
    assert unparsed == []
