"""Тесты скоринга совместимости."""

from __future__ import annotations

import pytest

from rbmate.camelot import CamelotKey, parse_key
from rbmate.scoring import (
    DEFAULT_WEIGHTS,
    VOCAL_CLASH,
    VOCAL_OVERLAP,
    Track,
    bpm_delta_percent,
    rank_candidates,
    score_bpm,
    score_energy,
    score_freshness,
    score_key,
    score_pair,
    score_rating,
    score_vocals,
)


def track(track_id: str = "1", bpm: float | None = 128.0, key: str | None = "8A", **kw) -> Track:
    return Track(track_id=track_id, title=f"Track {track_id}", bpm=bpm, key_raw=key, **kw)


# --- темп ---------------------------------------------------------------


def test_bpm_delta_sign_and_value() -> None:
    assert bpm_delta_percent(100.0, 105.0) == pytest.approx(5.0)
    assert bpm_delta_percent(100.0, 95.0) == pytest.approx(-5.0)
    assert bpm_delta_percent(128.0, 128.0) == 0.0


def test_bpm_delta_rejects_zero_source() -> None:
    with pytest.raises(ValueError):
        bpm_delta_percent(0.0, 128.0)


@pytest.mark.parametrize(
    "bpm_b,expected",
    [
        (128.0, 1.00),   # ровно совпадает
        (129.2, 1.00),   # +0.94%, на границе первой ступени
        (129.3, 0.85),   # +1.02%, ступенью ниже
        (131.8, 0.85),   # +2.97%
        (131.9, 0.60),   # +3.05%
        (135.6, 0.60),   # +5.94%
        (136.0, 0.00),   # +6.25%, за пределами питч-фейдера
        (64.0, 0.50),    # половинный темп
        (256.0, 0.50),   # двойной темп
        (100.0, 0.00),   # ничего общего
    ],
)
def test_bpm_ladder(bpm_b: float, expected: float) -> None:
    assert score_bpm(128.0, bpm_b).value == pytest.approx(expected)


@pytest.mark.parametrize("a,b", [(None, 128.0), (128.0, None), (0.0, 128.0), (128.0, 0.0)])
def test_bpm_missing_is_unavailable(a: float | None, b: float | None) -> None:
    component = score_bpm(a, b)
    assert component.available is False
    assert component.value == 0.0


def test_bpm_reason_mentions_direction() -> None:
    assert "быстрее" in score_bpm(120.0, 125.0).reason
    assert "медленнее" in score_bpm(125.0, 120.0).reason


# --- тональность --------------------------------------------------------


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ("8A", "8A", 1.00),   # та же позиция
        ("8A", "9A", 0.90),   # соседняя, та же буква
        ("8A", "7A", 0.90),
        ("12A", "1A", 0.90),  # соседняя через край колеса
        ("8A", "8B", 0.85),   # та же цифра, другая буква
        ("8A", "3A", 0.60),   # +7 позиций
        ("8A", "10A", 0.50),  # +2
        ("8A", "6A", 0.50),   # -2
        ("8A", "2B", 0.10),   # всё остальное
    ],
)
def test_key_ladder(a: str, b: str, expected: float) -> None:
    assert score_key(parse_key(a), parse_key(b)).value == pytest.approx(expected)


@pytest.mark.parametrize(
    "a,b",
    [(None, CamelotKey(8, "A")), (CamelotKey(8, "A"), None), (None, None)],
)
def test_unknown_key_gets_neutral_score(a, b) -> None:
    component = score_key(a, b)
    assert component.value == pytest.approx(0.30)
    assert component.available is True


def test_plus_seven_beats_plus_two_but_loses_to_neighbour() -> None:
    neighbour = score_key(parse_key("8A"), parse_key("9A")).value
    plus_seven = score_key(parse_key("8A"), parse_key("3A")).value
    plus_two = score_key(parse_key("8A"), parse_key("10A")).value
    assert neighbour > plus_seven > plus_two


# --- свежесть и рейтинг -------------------------------------------------


def test_freshness_without_data_is_unavailable() -> None:
    assert score_freshness(0, 0).available is False


def test_freshness_rewards_forgotten_tracks() -> None:
    assert score_freshness(0, 10).value == pytest.approx(1.0)
    assert score_freshness(10, 10).value == pytest.approx(0.0)
    assert score_freshness(5, 10).value == pytest.approx(0.5)


def test_freshness_clamps_above_maximum() -> None:
    assert score_freshness(50, 10).value == pytest.approx(0.0)


def test_rating_without_stars_is_unavailable() -> None:
    assert score_rating(0).available is False


def test_rating_normalizes_to_unit_range() -> None:
    assert score_rating(5).value == pytest.approx(1.0)
    assert score_rating(3).value == pytest.approx(0.6)
    assert score_rating(9).value == pytest.approx(1.0)


# --- энергия ------------------------------------------------------------


@pytest.mark.parametrize("a,b", [(None, 0.5), (0.5, None), (None, None)])
def test_energy_without_data_is_unavailable(a: float | None, b: float | None) -> None:
    assert score_energy(a, b).available is False


@pytest.mark.parametrize(
    "outro,intro,expected",
    [
        (0.50, 0.50, 1.00),   # совпадает
        (0.50, 0.54, 1.00),   # в пределах допуска
        (0.50, 0.58, 0.85),   # чуть плотнее
        (0.50, 0.42, 0.85),   # чуть спокойнее
        (0.50, 0.66, 0.70),   # заметно энергичнее
        (0.50, 0.34, 0.45),   # заметно тише
        (0.20, 0.90, 0.45),   # рывок вверх
        (0.90, 0.20, 0.20),   # обвал вниз
    ],
)
def test_energy_ladder(outro: float, intro: float, expected: float) -> None:
    assert score_energy(outro, intro).value == pytest.approx(expected)


def test_energy_drop_is_punished_harder_than_equal_rise() -> None:
    """Падение энергии слышно сильнее, чем такой же по величине подъём."""
    rise = score_energy(0.40, 0.70).value
    drop = score_energy(0.70, 0.40).value
    assert rise > drop


def test_energy_reason_is_readable() -> None:
    assert "танцпол" in score_energy(0.9, 0.2).reason
    assert score_energy(0.5, 0.5).reason == "энергия совпадает"


# --- вокал --------------------------------------------------------------


@pytest.mark.parametrize("a,b", [(None, 0.5), (0.5, None), (None, None)])
def test_vocals_without_data_are_unavailable(a: float | None, b: float | None) -> None:
    assert score_vocals(a, b).available is False


@pytest.mark.parametrize(
    "outro,intro,expected",
    [
        (0.9, 0.9, 0.10),   # оба поют
        (0.6, 0.5, 0.10),
        (0.9, 0.35, 0.10),  # ровно на пороге конфликта
        (0.9, 0.28, 0.50),  # частично
        (0.9, 0.25, 0.50),  # ровно на пороге пересечения
        (0.9, 0.2, 1.00),   # входящий почти без голоса
        (0.9, 0.1, 1.00),   # входящий инструментальный
        (0.0, 0.0, 1.00),
    ],
)
def test_vocal_ladder(outro: float, intro: float, expected: float) -> None:
    assert score_vocals(outro, intro).value == pytest.approx(expected)


def test_vocal_thresholds_match_the_collection() -> None:
    """Пороги выставлены по распределению реальной коллекции, а не на глаз.

    Медиана доли вокала в интро около 0.33, в хвосте около 0.22. Порог конфликта
    обязан быть выше медианы, иначе «каша» срабатывала бы на каждом втором переходе.
    """
    assert VOCAL_CLASH > 0.33
    assert VOCAL_OVERLAP < VOCAL_CLASH


def test_instrumental_intro_saves_a_vocal_outro() -> None:
    """Если у входящего трека интро без голоса, конфликта нет даже при вокале сзади."""
    assert score_vocals(1.0, 0.0).value == pytest.approx(1.0)


# --- итоговый балл ------------------------------------------------------


def test_perfect_match_scores_one() -> None:
    result = score_pair(track("a"), track("b"))
    assert result.score == pytest.approx(1.0)


def test_worst_match_scores_low() -> None:
    result = score_pair(track("a", bpm=128.0, key="8A"), track("b", bpm=90.0, key="2B"))
    assert result.score < 0.1


def test_score_always_within_unit_range() -> None:
    pairs = [(128.0, "8A"), (129.0, "9A"), (64.0, "3A"), (90.0, "2B"), (None, None)]
    for bpm_a, key_a in pairs:
        for bpm_b, key_b in pairs:
            result = score_pair(track("a", bpm_a, key_a), track("b", bpm_b, key_b))
            assert 0.0 <= result.score <= 1.0


def test_missing_components_are_redistributed_not_lost() -> None:
    """Без данных о проигрываниях и рейтинге балл идеальной пары остаётся 1.00."""
    result = score_pair(track("a"), track("b"), max_play_count=0)
    assert {c.name for c in result.components} == {"bpm", "key"}
    assert result.score == pytest.approx(1.0)


def test_available_components_do_participate() -> None:
    played = score_pair(track("a"), track("b", play_count=10), max_play_count=10)
    fresh = score_pair(track("a"), track("b", play_count=0), max_play_count=10)
    assert fresh.score > played.score


def test_energy_boost_prefers_faster_and_plus_seven() -> None:
    current = track("a", bpm=124.0, key="8A")
    candidate = track("b", bpm=127.0, key="3A")  # +2.4% и скачок +7
    plain = score_pair(current, candidate)
    boosted = score_pair(current, candidate, energy_boost=True)
    assert boosted.score > plain.score


def test_explanation_is_human_readable() -> None:
    result = score_pair(track("a", 124.0, "8A"), track("b", 127.0, "9A"))
    assert "%" in result.explanation
    assert "тональность" in result.explanation
    assert result.mix_hint


def test_zero_weights_do_not_divide_by_zero() -> None:
    result = score_pair(track("a"), track("b"), weights={k: 0.0 for k in DEFAULT_WEIGHTS})
    assert result.score == 0.0


# --- ранжирование -------------------------------------------------------


def test_ranking_excludes_current_track() -> None:
    current = track("a")
    ranked = rank_candidates(current, [current, track("b")])
    assert [t.track_id for t, _ in ranked] == ["b"]


def test_ranking_is_sorted_by_score() -> None:
    current = track("a", 128.0, "8A")
    pool = [
        track("far", 100.0, "2B"),
        track("perfect", 128.0, "8A"),
        track("close", 129.0, "9A"),
    ]
    ranked = rank_candidates(current, pool)
    assert [t.track_id for t, _ in ranked] == ["perfect", "close", "far"]


def test_ranking_respects_limit() -> None:
    current = track("a")
    pool = [track(str(i), 128.0 + i, "8A") for i in range(1, 20)]
    assert len(rank_candidates(current, pool, limit=5)) == 5


def test_ranking_is_stable_across_runs() -> None:
    current = track("a", 128.0, "8A")
    pool = [track("x", 128.0, "8A", ), track("y", 128.0, "8A")]
    first = [t.track_id for t, _ in rank_candidates(current, pool)]
    second = [t.track_id for t, _ in rank_candidates(current, list(reversed(pool)))]
    assert first == second


def test_ranking_on_empty_pool() -> None:
    assert rank_candidates(track("a"), []) == []


def test_energy_tiebreak_prefers_faster() -> None:
    current = track("a", 128.0, "8A")
    pool = [track("slow", 127.5, "8A"), track("fast", 128.5, "8A")]
    normal = [t.track_id for t, _ in rank_candidates(current, pool)]
    boosted = [t.track_id for t, _ in rank_candidates(current, pool, energy_boost=True)]
    assert boosted[0] == "fast"
    assert set(normal) == {"slow", "fast"}
