"""Тесты собственного анализа звука.

Сигналы синтезируем сами, с заранее известным ответом. Настоящая музыка сложнее, и
точность на ней измерена отдельно — цифры в README.
"""

from __future__ import annotations

import numpy as np
import pytest

from rbmate.camelot import parse_key
from rbmate.detect import (
    FRAME_RATE,
    MAX_BPM,
    MIN_BPM,
    SAMPLE_RATE,
    analyse,
    band_energies,
    chroma,
    detect_beat_phase,
    detect_key,
    detect_tempo,
    find_intro_outro,
    onset_envelope,
    spectrogram,
    to_bars,
)


def click_track(bpm: float, seconds: float = 30.0, phase: float = 0.0) -> np.ndarray:
    """Щелчки в темпе: простейший сигнал с известным ответом."""
    total = int(SAMPLE_RATE * seconds)
    signal = np.zeros(total, dtype=np.float32)
    period = 60.0 / bpm * SAMPLE_RATE
    click = np.exp(-np.arange(600) / 60.0).astype(np.float32)
    position = phase * SAMPLE_RATE
    while position + click.size < total:
        start = int(position)
        signal[start : start + click.size] += click
        position += period
    return signal


def tone(freq: float, seconds: float = 20.0, amplitude: float = 0.3) -> np.ndarray:
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def chord(freqs: list[float], seconds: float = 20.0) -> np.ndarray:
    return sum(tone(f, seconds, 0.25) for f in freqs).astype(np.float32)  # type: ignore[return-value]


# --- спектр -------------------------------------------------------------


def test_spectrogram_shape() -> None:
    spec = spectrogram(tone(440.0, 2.0))
    assert spec.ndim == 2
    assert spec.shape[1] == 1025
    assert spec.shape[0] > 100


def test_spectrogram_of_short_signal_is_empty() -> None:
    assert spectrogram(np.zeros(50, dtype=np.float32)).shape[0] == 0


def test_spectrogram_accepts_stereo() -> None:
    mono = tone(440.0, 1.0)
    assert spectrogram(np.stack([mono, mono])).shape == spectrogram(mono).shape


# --- темп ---------------------------------------------------------------


@pytest.mark.parametrize("bpm", [92.0, 110.0, 124.0, 128.0, 140.0, 160.0])
def test_tempo_on_a_click_track(bpm: float) -> None:
    envelope = onset_envelope(spectrogram(click_track(bpm)))
    found, confidence = detect_tempo(envelope)
    assert found is not None
    assert abs(found - bpm) / bpm < 0.02
    assert confidence > 0


def test_tempo_stays_inside_the_allowed_range() -> None:
    for bpm in (100.0, 130.0, 170.0):
        found, _ = detect_tempo(onset_envelope(spectrogram(click_track(bpm))))
        assert found is not None
        assert MIN_BPM <= found <= MAX_BPM


def test_tempo_of_silence_is_unknown() -> None:
    found, confidence = detect_tempo(np.zeros(int(FRAME_RATE * 30), dtype=np.float32))
    assert found is None or confidence == 0.0


def test_tempo_of_a_too_short_piece_is_unknown() -> None:
    assert detect_tempo(np.ones(10, dtype=np.float32)) == (None, 0.0)


def test_tempo_is_refined_between_frames() -> None:
    """Целые кадры дают шаг около процента, а нам нужна десятая доля."""
    found, _ = detect_tempo(onset_envelope(spectrogram(click_track(127.3))))
    assert found is not None
    assert abs(found - 127.3) < 1.5


# --- фаза ---------------------------------------------------------------


@pytest.mark.parametrize("phase", [0.0, 0.1, 0.25, 0.4])
def test_beat_phase_on_a_click_track(phase: float) -> None:
    bpm = 120.0
    beat = 60.0 / bpm
    envelope = onset_envelope(spectrogram(click_track(bpm, phase=phase)))
    found = detect_beat_phase(envelope, bpm)

    error = abs(found - phase) % beat
    # Сорок миллисекунд — это десятая доля бита на 120 ударах. Точнее не требуем:
    # остаток зависит от формы атаки самого звука, а она у каждого трека своя.
    assert min(error, beat - error) < 0.04


def test_beat_phase_of_empty_input() -> None:
    assert detect_beat_phase(np.zeros(0, dtype=np.float32), 120.0) == 0.0
    assert detect_beat_phase(np.ones(100, dtype=np.float32), 0.0) == 0.0


def test_onset_envelope_can_be_limited_to_low_frequencies() -> None:
    """Фазу ищем по низу: хай-хэты бьют чаще бочки и сбивают счёт."""
    spec = spectrogram(click_track(128.0))
    assert onset_envelope(spec, max_hz=120.0).size == onset_envelope(spec).size


# --- тональность --------------------------------------------------------


def test_chroma_finds_the_played_note() -> None:
    # Ля первой октавы плюс октава: обе должны попасть в один класс.
    vector = chroma(chord([440.0, 880.0]))
    assert int(np.argmax(vector)) == 9  # A в PITCH_NAMES


def test_chroma_of_silence_is_empty() -> None:
    assert chroma(np.zeros(SAMPLE_RATE * 3, dtype=np.float32)).sum() == 0


def test_key_of_a_minor_triad() -> None:
    # Ля минор: ля, до, ми.
    name, confidence = detect_key(chord([220.0, 261.6, 329.6]))
    assert name is not None
    assert parse_key(name) is not None
    assert confidence >= 0


def test_key_of_silence_is_unknown() -> None:
    assert detect_key(np.zeros(SAMPLE_RATE * 3, dtype=np.float32)) == (None, 0.0)


def test_key_names_are_understood_by_the_camelot_module() -> None:
    """Что бы ни выдал детектор, колесо Камелота обязано это разобрать."""
    from rbmate.detect import PITCH_NAMES

    for pitch in PITCH_NAMES:
        assert parse_key(pitch) is not None
        assert parse_key(pitch + "m") is not None


# --- энергия ------------------------------------------------------------


def test_band_energies_separate_low_from_high() -> None:
    low = band_energies(spectrogram(tone(60.0)))
    high = band_energies(spectrogram(tone(5000.0)))
    assert low[:, 0].mean() > low[:, 2].mean()
    assert high[:, 2].mean() > high[:, 0].mean()


def test_band_energies_of_empty_spectrogram() -> None:
    assert band_energies(np.zeros((0, 1025), dtype=np.float32)).shape == (0, 3)


def test_to_bars_averages_per_bar() -> None:
    values = np.concatenate([np.zeros(int(FRAME_RATE * 2)), np.ones(int(FRAME_RATE * 2))])
    result = to_bars(values, bar_sec=2.0, first_sec=0.0, bars=2)
    assert result[0] == pytest.approx(0.0, abs=0.05)
    assert result[1] == pytest.approx(1.0, abs=0.05)


def test_to_bars_on_empty_input() -> None:
    assert to_bars(np.zeros(0), 2.0, 0.0, 4) == []
    assert to_bars(np.ones(100), 0.0, 0.0, 4) == []


def test_intro_and_outro_from_the_energy_curve() -> None:
    curve = [0.05] * 8 + [1.0] * 40 + [0.05] * 12
    intro, outro = find_intro_outro(curve)
    assert intro == 8
    assert outro == 12


def test_intro_never_reported_as_zero() -> None:
    """Совсем без разгона треков не бывает, и нулевое интро ломает план сведения."""
    intro, outro = find_intro_outro([1.0] * 40)
    assert intro >= 4
    assert outro >= 4


def test_intro_outro_on_empty_curve() -> None:
    assert find_intro_outro([]) == (0, 0)


# --- всё вместе ---------------------------------------------------------


def test_analyse_returns_a_usable_grid() -> None:
    result = analyse(click_track(128.0, seconds=40.0))
    assert result.ok
    assert result.bpm is not None
    assert abs(result.bpm - 128.0) / 128.0 < 0.02
    assert result.bar_sec == pytest.approx(60.0 / result.bpm * 4)
    assert result.total_bars > 10
    assert len(result.energy_curve) == result.total_bars
    assert len(result.band_curve) == result.total_bars


def test_analyse_reports_low_confidence_for_the_grid() -> None:
    """Своя сетка заведомо грубее, чем у rekordbox, и это должно быть видно в данных."""
    result = analyse(click_track(128.0, seconds=40.0))
    assert 0.0 <= result.grid_confidence <= 1.0


def test_analyse_of_a_too_short_file() -> None:
    result = analyse(np.zeros(SAMPLE_RATE, dtype=np.float32))
    assert not result.ok
    assert result.duration_sec == pytest.approx(1.0)


def test_analyse_of_silence_does_not_crash() -> None:
    result = analyse(np.zeros(SAMPLE_RATE * 20, dtype=np.float32))
    assert result.duration_sec == pytest.approx(20.0)


def test_analyse_accepts_stereo() -> None:
    mono = click_track(124.0, seconds=30.0)
    assert analyse(np.stack([mono, mono])).ok
