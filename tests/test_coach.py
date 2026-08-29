"""Тесты разбора сессии. Журнал событий собираем сами, с известной истиной."""

from __future__ import annotations

import pytest

from rbmate.analysis import Section, TrackAnalysis
from rbmate.anlz import CHORUS, INTRO, OUTRO
from rbmate.coach import (
    BEATS_PER_BAR,
    Deck,
    analyse_session,
    analyse_transition,
    beat_offset_between,
    build_decks,
    phrase_offset_bars,
)
from rbmate.scoring import Track

BPM = 120.0
BAR_SEC = 2.0  # 120 BPM, четыре доли


def make_analysis(bars: int = 120, first_downbeat: float = 0.0,
                  bass: float = 0.7) -> TrackAnalysis:
    analysis = TrackAnalysis(
        grid_bpm=BPM, bar_sec=BAR_SEC, first_downbeat_sec=first_downbeat,
        total_bars=bars, duration_sec=bars * BAR_SEC,
    )
    analysis.energy_curve = [0.5] * bars
    analysis.band_curve = [(bass, 0.3, 0.2)] * bars
    analysis.sections = [
        Section(0.0, 16 * BAR_SEC, 1, 16, INTRO),
        Section(16 * BAR_SEC, 96 * BAR_SEC, 65, 80, CHORUS),
        Section(96 * BAR_SEC, bars * BAR_SEC, 385, bars - 96, OUTRO),
    ]
    analysis.intro = analysis.sections[0]
    analysis.outro = analysis.sections[2]
    return analysis


def make_track(track_id: str, bpm: float = BPM) -> Track:
    return Track(track_id=track_id, title=f"Track {track_id}", bpm=bpm, duration_sec=240)


def events_for(
    track_id: str, start_sec: float, first_at: float, last_at: float,
    step: float = 4.0, tempo_shift: float = 0.0,
) -> list[dict[str, object]]:
    """Журнал так, как его писал бы слушатель: позиция едет по часам."""
    rate = 1.0 / (1.0 + tempo_shift / 100.0)
    result = []
    at = first_at
    while at <= last_at:
        result.append(
            {
                "at_sec": at,
                "rekordbox_id": track_id,
                "position_sec": (at - start_sec) * rate,
                "tempo_shift": tempo_shift,
                "votes": 200,
                "distinct_hashes": 150,
                "rank": 0,
            }
        )
        at += step
    return result


# --- восстановление дек -------------------------------------------------


def test_deck_start_is_recovered_from_positions() -> None:
    """Главный приём модуля: когда дека стартовала, видно из позиции внутри трека."""
    events = events_for("a", start_sec=12.5, first_at=20.0, last_at=60.0)
    deck = build_decks(events)[0]
    assert deck.start_sec == pytest.approx(12.5, abs=0.01)
    assert deck.rate == pytest.approx(1.0)


def test_deck_start_survives_a_bad_reading() -> None:
    """Один промах распознавания не должен сдвинуть всю разметку: берётся медиана."""
    events = events_for("a", start_sec=10.0, first_at=20.0, last_at=60.0)
    events[3]["position_sec"] = 999.0  # промах
    deck = build_decks(events)[0]
    assert deck.start_sec == pytest.approx(10.0, abs=0.5)


def test_deck_rate_reflects_the_pitch_fader() -> None:
    deck = build_decks(events_for("a", 0.0, 10.0, 50.0, tempo_shift=-5.66))[0]
    assert deck.rate == pytest.approx(1.06, abs=0.01)


def test_decks_are_ordered_by_first_heard() -> None:
    events = events_for("b", 40.0, 50.0, 80.0) + events_for("a", 0.0, 10.0, 60.0)
    assert [d.track_id for d in build_decks(events)] == ["a", "b"]


def test_deck_time_conversion_round_trips() -> None:
    deck = Deck("a", start_sec=30.0, rate=1.06, first_heard=40.0, last_heard=90.0)
    assert deck.session_to_track(deck.track_to_session(75.0)) == pytest.approx(75.0)


# --- разъезд даунбитов --------------------------------------------------


def test_perfectly_aligned_decks_have_no_offset() -> None:
    analysis = make_analysis()
    first = Deck("a", start_sec=0.0, rate=1.0, first_heard=0.0, last_heard=100.0)
    # Вторая дека стартовала ровно через целое число тактов.
    second = Deck("b", start_sec=10 * BAR_SEC, rate=1.0, first_heard=20.0, last_heard=100.0)
    assert beat_offset_between(first, analysis, second, analysis, 40.0) == pytest.approx(
        0.0, abs=0.01
    )


def test_half_beat_error_is_measured() -> None:
    analysis = make_analysis()
    first = Deck("a", 0.0, 1.0, 0.0, 100.0)
    half_beat = BAR_SEC / BEATS_PER_BAR / 2
    second = Deck("b", 10 * BAR_SEC + half_beat, 1.0, 20.0, 100.0)
    offset = beat_offset_between(first, analysis, second, analysis, 40.0)
    assert offset == pytest.approx(0.5, abs=0.02)


def test_offset_wraps_around_the_bar() -> None:
    """Расхождение на 0.9 такта — это на самом деле 0.1 в другую сторону."""
    analysis = make_analysis()
    first = Deck("a", 0.0, 1.0, 0.0, 100.0)
    second = Deck("b", 10 * BAR_SEC + BAR_SEC * 0.9, 1.0, 20.0, 100.0)
    offset = beat_offset_between(first, analysis, second, analysis, 40.0)
    assert offset == pytest.approx(0.4, abs=0.02)


def test_offset_needs_a_grid() -> None:
    empty = TrackAnalysis()
    deck = Deck("a", 0.0, 1.0, 0.0, 10.0)
    assert beat_offset_between(deck, empty, deck, empty, 5.0) is None


# --- границы фразы ------------------------------------------------------


def test_phrase_offset_is_zero_on_a_boundary() -> None:
    analysis = make_analysis()
    deck = Deck("a", start_sec=0.0, rate=1.0, first_heard=0.0, last_heard=300.0)
    # Фраза начинается на 16-м такте.
    assert phrase_offset_bars(deck, analysis, 16 * BAR_SEC) == pytest.approx(0.0, abs=0.01)


def test_phrase_offset_counts_bars_from_the_boundary() -> None:
    analysis = make_analysis()
    deck = Deck("a", 0.0, 1.0, 0.0, 300.0)
    assert phrase_offset_bars(deck, analysis, 19 * BAR_SEC) == pytest.approx(3.0, abs=0.01)


def test_phrase_offset_needs_sections() -> None:
    deck = Deck("a", 0.0, 1.0, 0.0, 10.0)
    assert phrase_offset_bars(deck, TrackAnalysis(bar_sec=BAR_SEC), 5.0) is None


# --- разбор перехода ----------------------------------------------------


def clean_transition(**kw):  # type: ignore[no-untyped-def]
    analysis = make_analysis()
    first = Deck("a", start_sec=0.0, rate=1.0, first_heard=0.0, last_heard=120.0)
    # 16 тактов — это ровно граница фразы у make_analysis, то есть вход без ошибок.
    second = Deck("b", start_sec=kw.get("second_start", 16 * BAR_SEC), rate=1.0,
                  first_heard=80.0, last_heard=200.0)
    tracks = {"a": make_track("a"), "b": make_track("b", kw.get("bpm_b", BPM))}
    # Низ у входящего тонкий: иначе сработает замечание про конфликт низов,
    # и «чистый» переход перестанет быть чистым.
    analyses = {"a": analysis, "b": make_analysis(bass=kw.get("bass_b", 0.05))}
    return analyse_transition(first, second, tracks, analyses)


def test_clean_transition_has_no_complaints() -> None:
    transition = clean_transition()
    assert transition.severity == "ok"
    assert transition.score == pytest.approx(1.0)


def test_tempo_mismatch_is_reported() -> None:
    transition = clean_transition(bpm_b=126.0)  # +5%
    tempo = [i for i in transition.issues if i.kind == "tempo"][0]
    assert tempo.severity == "bad"
    assert transition.tempo_gap_percent == pytest.approx(5.0, abs=0.1)
    assert tempo.advice


def test_small_tempo_gap_is_only_a_warning() -> None:
    transition = clean_transition(bpm_b=BPM * 1.003)  # +0.3%
    assert [i for i in transition.issues if i.kind == "tempo"][0].severity == "warn"


def test_beat_offset_is_reported() -> None:
    half_beat = BAR_SEC / BEATS_PER_BAR / 2
    transition = clean_transition(second_start=16 * BAR_SEC + half_beat)
    beat = [i for i in transition.issues if i.kind == "beat"][0]
    assert beat.severity == "bad"
    assert transition.beat_offset == pytest.approx(0.5, abs=0.05)


def test_entering_mid_phrase_is_reported() -> None:
    transition = clean_transition(second_start=20 * BAR_SEC)
    phrase = [i for i in transition.issues if i.kind == "phrase"][0]
    assert phrase.severity in ("warn", "bad")


def test_vocal_clash_is_reported() -> None:
    analysis_a, analysis_b = make_analysis(), make_analysis()
    analysis_a.vocal_curve = [0.9] * 120
    analysis_b.vocal_curve = [0.9] * 120
    first = Deck("a", 0.0, 1.0, 0.0, 120.0)
    second = Deck("b", 32 * BAR_SEC, 1.0, 80.0, 200.0)

    transition = analyse_transition(
        first, second, {"a": make_track("a"), "b": make_track("b")},
        {"a": analysis_a, "b": analysis_b},
    )
    vocal = [i for i in transition.issues if i.kind == "vocal"][0]
    assert vocal.severity == "bad"


def test_bass_clash_is_reported() -> None:
    transition = clean_transition(bass_b=0.9)
    bass = [i for i in transition.issues if i.kind == "bass"][0]
    assert bass.severity == "warn"


def test_thin_bass_does_not_clash() -> None:
    bass = [i for i in clean_transition().issues if i.kind == "bass"][0]
    assert bass.severity == "ok"


def test_transition_score_drops_with_each_problem() -> None:
    good = clean_transition().score
    bad = clean_transition(bpm_b=140.0, second_start=21 * BAR_SEC + 0.4).score
    assert bad < good


def test_transition_without_analysis_says_nothing_wrong() -> None:
    first = Deck("a", 0.0, 1.0, 0.0, 100.0)
    second = Deck("b", 60.0, 1.0, 70.0, 150.0)
    transition = analyse_transition(first, second, {}, {})
    assert transition.issues == []


# --- разбор сессии ------------------------------------------------------


def full_session() -> list[dict[str, object]]:
    return (
        events_for("a", start_sec=0.0, first_at=10.0, last_at=120.0)
        + events_for("b", start_sec=100.0, first_at=125.0, last_at=240.0)
        + events_for("c", start_sec=220.0, first_at=245.0, last_at=360.0)
    )


def test_session_finds_every_transition() -> None:
    tracks = {name: make_track(name) for name in "abc"}
    analyses = {name: make_analysis() for name in "abc"}
    report = analyse_session(1, full_session(), tracks, analyses)

    assert len(report.decks) == 3
    assert len(report.transitions) == 2
    assert [t.from_deck.track_id for t in report.transitions] == ["a", "b"]


def test_session_orders_transitions_by_deck_start() -> None:
    """Во время наложения треки опознаются вперемешку, порядок задаёт старт деки."""
    events = full_session()
    events.reverse()
    report = analyse_session(1, events, {}, {})
    starts = [t.from_deck.start_sec for t in report.transitions]
    assert starts == sorted(starts)


def test_empty_session_says_so() -> None:
    report = analyse_session(1, [], {}, {})
    assert report.transitions == []
    assert report.notes


def test_single_track_session_says_so() -> None:
    report = analyse_session(1, events_for("a", 0.0, 10.0, 120.0), {}, {})
    assert report.transitions == []
    assert any("один трек" in note for note in report.notes)


def test_brief_blips_are_not_counted_as_played() -> None:
    """Мимолётное срабатывание во время сведения — не сыгранный трек."""
    events = full_session() + [
        {"at_sec": 60.0, "rekordbox_id": "мусор", "position_sec": 5.0,
         "tempo_shift": 0.0, "votes": 30, "distinct_hashes": 20, "rank": 1}
    ]
    report = analyse_session(1, events, {}, {})
    assert "мусор" not in [d.track_id for d in report.decks]


def test_session_score_averages_transitions() -> None:
    tracks = {name: make_track(name) for name in "abc"}
    analyses = {name: make_analysis() for name in "abc"}
    report = analyse_session(1, full_session(), tracks, analyses)
    assert 0.0 <= report.score <= 1.0
    assert report.score == pytest.approx(
        sum(t.score for t in report.transitions) / len(report.transitions)
    )


def test_issue_summary_counts_by_kind() -> None:
    tracks = {name: make_track(name, bpm=BPM + 10 * i) for i, name in enumerate("abc")}
    analyses = {name: make_analysis() for name in "abc"}
    report = analyse_session(1, full_session(), tracks, analyses)
    counts = report.issues_by_kind()
    assert counts.get("tempo", 0) >= 1


def test_session_notes_missing_structure() -> None:
    report = analyse_session(1, full_session(), {}, {})
    assert any("структуры" in note for note in report.notes)
