"""Тесты перевода сырого анализа в подсказки по сведению."""

from __future__ import annotations

import pytest

from rbmate.analysis import (
    STANDARD_MIX_BARS,
    Section,
    TrackAnalysis,
    average_bar_seconds,
    bars_ru,
    build_analysis,
    downbeat_times,
    plan_mix,
    resample_to_bars,
    snap_to_phrase,
)
from rbmate.anlz import CHORUS, INTRO, OUTRO, AnlzData, Beat, Phrase

BPM = 120.0
BEAT_SEC = 60.0 / BPM  # 0.5 c
BAR_SEC = BEAT_SEC * 4  # 2.0 c


def make_beats(count: int) -> list[Beat]:
    return [
        Beat(number=(i % 4) + 1, tempo=BPM, time_sec=i * BEAT_SEC) for i in range(count)
    ]


def make_data(
    beat_count: int = 160,
    phrases: list[tuple[int, str]] | None = None,
    energy: list[float] | None = None,
    bands: list[tuple[float, float, float]] | None = None,
) -> AnlzData:
    data = AnlzData(beats=make_beats(beat_count))
    if phrases:
        data.phrases = [
            Phrase(index=i, kind=kind, start_beat=beat)
            for i, (beat, kind) in enumerate(phrases, 1)
        ]
        data.end_beat = beat_count
    if energy is not None:
        data.energy = energy
        data.bands = bands or [(0.0, 0.0, 0.0)] * len(energy)
    return data


# --- сетка --------------------------------------------------------------


def test_downbeats_are_every_fourth_beat() -> None:
    data = make_data(beat_count=16)
    assert len(downbeat_times(data)) == 4


def test_average_bar_seconds() -> None:
    assert average_bar_seconds([0.0, 2.0, 4.0, 6.0]) == pytest.approx(2.0)
    assert average_bar_seconds([1.0]) == 0.0
    assert average_bar_seconds([]) == 0.0


def test_build_analysis_recovers_tempo_from_grid() -> None:
    analysis = build_analysis(make_data(beat_count=160))
    assert analysis.grid_bpm == pytest.approx(BPM, abs=0.1)
    assert analysis.bar_sec == pytest.approx(BAR_SEC)
    assert analysis.total_bars == 40


def test_build_analysis_without_beats_is_empty() -> None:
    analysis = build_analysis(AnlzData())
    assert not analysis.has_structure
    assert analysis.total_bars == 0


# --- фразы --------------------------------------------------------------


def test_sections_convert_beats_to_seconds_and_bars() -> None:
    data = make_data(phrases=[(1, INTRO), (33, CHORUS), (129, OUTRO)])
    analysis = build_analysis(data)
    intro, chorus, outro = analysis.sections

    assert intro.kind == INTRO
    assert intro.start_sec == pytest.approx(0.0)
    assert intro.bars == 8  # 32 бита это 8 тактов
    assert chorus.start_sec == pytest.approx(32 * BEAT_SEC)
    assert outro.bars == 8


def test_intro_and_outro_are_picked() -> None:
    data = make_data(phrases=[(1, INTRO), (33, CHORUS), (129, OUTRO)])
    analysis = build_analysis(data)
    assert analysis.intro is not None and analysis.intro.bars == 8
    assert analysis.outro is not None
    assert analysis.mix_in_sec == pytest.approx(32 * BEAT_SEC)


def test_intro_in_the_middle_is_not_treated_as_intro() -> None:
    """Метка intro у пятой фразы это не разгон трека, а вставка внутри."""
    phrases = [(1, CHORUS), (33, CHORUS), (65, CHORUS), (97, INTRO), (129, OUTRO)]
    analysis = build_analysis(make_data(phrases=phrases))
    assert analysis.intro is None


def test_fallbacks_when_phrases_are_missing() -> None:
    analysis = build_analysis(make_data(beat_count=160))
    assert analysis.intro_bars == 8
    assert analysis.outro_bars == 16
    assert analysis.mix_out_sec is not None


# --- кривая энергии -----------------------------------------------------


def test_resample_averages_curve_per_bar() -> None:
    # 4 отсчёта в секунду, такт длится 2 секунды -> 8 отсчётов на такт
    values = [0.0] * 8 + [1.0] * 8
    result = resample_to_bars(values, rate_hz=4.0, downbeats=[0.0, 2.0])
    assert result == pytest.approx([0.0, 1.0])


def test_resample_on_empty_input() -> None:
    assert resample_to_bars([], 150.0, [0.0]) == []
    assert resample_to_bars([1.0], 150.0, []) == []
    assert resample_to_bars([1.0], 0.0, [0.0]) == []


def test_energy_curve_is_one_value_per_bar() -> None:
    beat_count = 64  # 16 тактов
    samples = int(beat_count * BEAT_SEC * 150)
    data = make_data(beat_count=beat_count, energy=[0.5] * samples)
    analysis = build_analysis(data)
    assert len(analysis.energy_curve) == 16


def test_window_average_clamps_to_curve_bounds() -> None:
    analysis = TrackAnalysis(bar_sec=BAR_SEC, total_bars=4)
    curve = [0.0, 1.0, 0.0, 1.0]
    assert analysis.window(curve, 0, 4) == pytest.approx(0.5)
    assert analysis.window(curve, 10, 4) == pytest.approx(1.0)
    assert analysis.window(curve, 0, 0) == 0.0
    assert analysis.window([], 0, 4) == 0.0


# --- план сведения ------------------------------------------------------


def loud(bars: int, bass: float = 0.8) -> TrackAnalysis:
    """Трек из `bars` тактов с ровной энергией и заданным уровнем низа."""
    analysis = TrackAnalysis(
        grid_bpm=BPM, bar_sec=BAR_SEC, first_downbeat_sec=0.0, total_bars=bars
    )
    analysis.energy_curve = [0.5] * bars
    analysis.band_curve = [(bass, 0.3, 0.3)] * bars
    analysis.sections = [
        Section(start_sec=i * 8 * BAR_SEC, end_sec=(i + 1) * 8 * BAR_SEC,
                start_beat=i * 32 + 1, bars=8, kind=CHORUS)
        for i in range(bars // 8)
    ]
    return analysis


def test_plan_needs_structure() -> None:
    assert plan_mix(TrackAnalysis(), loud(64)) is None


def test_plan_starts_on_a_phrase_boundary() -> None:
    current = loud(64)
    plan = plan_mix(current, loud(64))
    assert plan is not None
    starts = {s.start_sec for s in current.sections}
    assert plan.start_sec in starts


def test_plan_leaves_room_for_the_overlap() -> None:
    current = loud(64)
    plan = plan_mix(current, loud(64))
    assert plan is not None
    assert current.bars_left_after(plan.start_sec) >= plan.overlap_bars


@pytest.mark.parametrize(
    "bars,expected",
    [
        (32, 32), (40, 32), (31, 16), (16, 16), (15, 8), (8, 8), (7, 4), (4, 4),
        # Ниже четырёх не опускаемся: за такт фейдер не увести, это уже не сведение.
        (3, 4), (1, 4), (0, 4),
    ],
)
def test_snap_to_phrase(bars: int, expected: int) -> None:
    assert snap_to_phrase(bars) == expected


def test_overlap_is_always_a_musical_length() -> None:
    """Наложение в 15 тактов новичку ничего не говорит: фразы кратны четырём."""
    current = loud(64)
    for intro_bars in range(4, 33):
        candidate = loud(64)
        candidate.intro = Section(0.0, intro_bars * BAR_SEC, 1, intro_bars, INTRO)
        candidate.sections[0] = candidate.intro
        plan = plan_mix(current, candidate)
        assert plan is not None
        assert plan.overlap_bars in (4, 8, 16, 32)


def test_overlap_is_limited_by_incoming_intro() -> None:
    candidate = loud(64)
    candidate.intro = Section(0.0, 8 * BAR_SEC, 1, 4, INTRO)
    candidate.sections[0] = candidate.intro

    plan = plan_mix(loud(64), candidate)
    assert plan is not None
    assert plan.overlap_bars == 4
    assert any("интро всего" in step for step in plan.steps)


def test_overlap_never_exceeds_standard_phrase() -> None:
    candidate = loud(200)
    candidate.intro = Section(0.0, 64 * BAR_SEC, 1, 64, INTRO)
    candidate.sections[0] = candidate.intro
    plan = plan_mix(loud(200), candidate)
    assert plan is not None
    assert plan.overlap_bars == STANDARD_MIX_BARS


def test_bass_conflict_is_reported() -> None:
    plan = plan_mix(loud(64, bass=0.9), loud(64, bass=0.9))
    assert plan is not None
    assert plan.bass_conflict
    assert any("низ" in step for step in plan.steps)


def test_no_bass_conflict_when_incoming_is_thin() -> None:
    plan = plan_mix(loud(64, bass=0.9), loud(64, bass=0.05))
    assert plan is not None
    assert not plan.bass_conflict


def test_vocal_conflict_needs_vocal_data() -> None:
    current, candidate = loud(64), loud(64)
    plan = plan_mix(current, candidate)
    assert plan is not None
    assert plan.vocal_conflict is False

    current.vocal_curve = [0.9] * 64
    candidate.vocal_curve = [0.9] * 64
    plan = plan_mix(current, candidate)
    assert plan is not None
    assert plan.vocal_conflict
    assert any("вокал" in step for step in plan.steps)


def test_plan_start_label_is_minutes_and_seconds() -> None:
    plan = plan_mix(loud(120), loud(120))
    assert plan is not None
    assert ":" in plan.start_label


def test_short_track_still_gets_a_plan() -> None:
    plan = plan_mix(loud(8), loud(8))
    assert plan is not None
    assert plan.overlap_bars >= 4


# --- времена перехода ---------------------------------------------------


def test_plan_says_when_the_transition_ends() -> None:
    """Мало знать, когда начать: новичку нужно и когда переход закончен."""
    plan = plan_mix(loud(120), loud(120))
    assert plan is not None
    assert plan.overlap_sec == pytest.approx(plan.overlap_bars * BAR_SEC)
    assert plan.end_sec == pytest.approx(plan.start_sec + plan.overlap_sec)
    assert plan.end_sec > plan.start_sec


def test_plan_cues_the_incoming_track_from_its_first_downbeat() -> None:
    candidate = loud(120)
    candidate.first_downbeat_sec = 3.5

    plan = plan_mix(loud(120), candidate)
    assert plan is not None
    assert plan.cue_sec == pytest.approx(3.5)
    assert plan.cue_from_start is False
    assert plan.cue_end_sec == pytest.approx(3.5 + plan.overlap_sec)
    assert "3:" not in plan.cue_label  # 0:03, а не минуты
    assert plan.cue_label == "0:03"


def test_plan_cue_from_the_very_start_when_there_is_no_lead_in() -> None:
    plan = plan_mix(loud(120), loud(120))
    assert plan is not None
    assert plan.cue_sec == pytest.approx(0.0)
    assert plan.cue_from_start


def test_plan_points_at_the_next_transition() -> None:
    """Второй трек тоже придётся выводить — сказать об этом надо сразу."""
    candidate = loud(120)
    plan = plan_mix(loud(120), candidate)
    assert plan is not None
    assert plan.next_mix_out_sec == pytest.approx(candidate.mix_out_sec)
    assert plan.next_line is not None
    assert plan.next_mix_out_label in plan.next_line


def test_plan_lines_name_the_deck_each_time_belongs_to() -> None:
    """Перепутать деки — самая обидная ошибка, времена обязаны быть подписаны."""
    plan = plan_mix(loud(120), loud(120))
    assert plan is not None
    assert "уходящ" in plan.outgoing_line
    assert plan.start_label in plan.outgoing_line
    assert plan.end_label in plan.outgoing_line
    assert "новому" in plan.incoming_line
    assert plan.cue_end_label in plan.incoming_line


def test_steps_stay_actions_and_do_not_repeat_the_clock() -> None:
    """Часы живут в полях плана: в шагах они дублировались бы в каждом совете."""
    plan = plan_mix(loud(120), loud(120))
    assert plan is not None
    assert not any(plan.start_label in step for step in plan.steps)


# --- волна для рисования ------------------------------------------------


def test_wave_packs_at_the_display_rate() -> None:
    """150 Гц rekordbox прореживаются до того, что реально видно на экране."""
    from rbmate.analysis import WAVE_RATE_HZ, WAVE_STRIDE, pack_wave

    seconds = 10
    heights = [0.5] * (150 * seconds)
    bands = [(0.8, 0.4, 0.2)] * (150 * seconds)

    blob = pack_wave(heights, bands, 150.0)
    assert len(blob) == WAVE_RATE_HZ * seconds * WAVE_STRIDE


def test_wave_keeps_peaks_not_averages() -> None:
    """Усреднение съедает пики, и волна становится ровной колбасой."""
    from rbmate.analysis import pack_wave, unpack_wave

    # Один отсчёт из семи с половиной, попадающих в первую точку экрана.
    heights = [0.0] * 150
    heights[3] = 1.0
    bands = [(0.0, 0.0, 0.0)] * 150

    points = unpack_wave(pack_wave(heights, bands, 150.0))
    assert points[0][0] == 255
    # Соседние точки при этом не размазаны: пик остался там, где был.
    assert points[1][0] == 0


def test_wave_survives_empty_and_broken_input() -> None:
    from rbmate.analysis import pack_wave, unpack_wave

    assert pack_wave([], [], 150.0) == b""
    assert pack_wave([0.5], [(0, 0, 0)], 0) == b""
    assert unpack_wave(None) == []
    assert unpack_wave(b"") == []
    # Хвост короче полной записи не должен превращаться в мусорную точку.
    assert unpack_wave(b"\xff\x00\x00") == []


def test_wave_round_trips_the_bands() -> None:
    """Цвет волны берётся из полос: перепутать их местами нельзя."""
    from rbmate.analysis import pack_wave, unpack_wave

    points = unpack_wave(pack_wave([1.0] * 20, [(1.0, 0.0, 0.5)] * 20, 20.0))
    assert points
    height, low, mid, high = points[0]
    assert (height, low, mid) == (255, 255, 0)
    assert 120 <= high <= 135


# --- склонения ----------------------------------------------------------


@pytest.mark.parametrize(
    "count,expected",
    [
        (1, "1 такт"), (2, "2 такта"), (4, "4 такта"), (5, "5 тактов"),
        (11, "11 тактов"), (12, "12 тактов"), (14, "14 тактов"),
        (16, "16 тактов"), (21, "21 такт"), (22, "22 такта"), (32, "32 такта"),
        (0, "0 тактов"), (100, "100 тактов"), (111, "111 тактов"),
    ],
)
def test_bars_ru_declension(count: int, expected: str) -> None:
    assert bars_ru(count) == expected
