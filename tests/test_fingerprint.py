"""Тесты акустического отпечатка. Сигналы синтезируем сами."""

from __future__ import annotations

import numpy as np
import pytest

from rbmate.fingerprint import (
    DELTA_BUCKET_FRAMES,
    MAX_BIN,
    MIN_BIN,
    MIN_DISTINCT_HASHES,
    MIN_VOTES,
    SAMPLE_RATE,
    Match,
    Peak,
    find_peaks,
    fingerprint,
    frames_to_seconds,
    hashes_from_peaks,
    pack_hash,
    resample_for_tempo,
    seconds_to_frames,
    spectrogram,
    vote,
)


def chirp(seconds: float, seed: int = 0) -> np.ndarray:
    """Заменитель музыки: непрерывный поток коротких тонов разных частот.

    Плотность важна. Разреженный сигнал даёт единицы хэшей в секунду и на нём
    нельзя проверить ни плотность, ни узнавание: настоящая музыка даёт около
    пятидесяти.
    """
    rng = np.random.RandomState(seed)
    total = int(SAMPLE_RATE * seconds)
    signal = np.zeros(total, dtype=np.float32)

    # Каждое событие считается только в своём окне, а не по всему сигналу: иначе
    # генератор становится квадратичным и тесты идут минутами.
    burst_len = int(SAMPLE_RATE * 0.12)
    local_t = np.arange(burst_len) / SAMPLE_RATE
    envelope = np.exp(-(local_t**2) / 0.0015).astype(np.float32)

    step = int(SAMPLE_RATE * 0.08)
    for start in range(0, max(1, total - burst_len), step):
        for _ in range(3):
            freq = rng.uniform(120, 4200)
            burst = np.sin(2 * np.pi * freq * local_t).astype(np.float32) * envelope
            signal[start : start + burst_len] += burst
    return signal / (np.abs(signal).max() + 1e-9)


def build_lookup(tracks: dict[str, np.ndarray]) -> dict[int, list[tuple[str, int]]]:
    lookup: dict[int, list[tuple[str, int]]] = {}
    for track_id, samples in tracks.items():
        for hash_value, frame in fingerprint(samples):
            lookup.setdefault(hash_value, []).append((track_id, frame))
    return lookup


# --- спектрограмма ------------------------------------------------------


def test_spectrogram_shape() -> None:
    spec = spectrogram(chirp(1.0))
    assert spec.ndim == 2
    assert spec.shape[1] == 513  # WINDOW // 2 + 1
    assert spec.shape[0] > 30  # примерно 43 кадра в секунду


def test_spectrogram_of_too_short_signal_is_empty() -> None:
    assert spectrogram(np.zeros(100, dtype=np.float32)).shape[0] == 0


def test_spectrogram_accepts_stereo() -> None:
    mono = chirp(1.0)
    stereo = np.stack([mono, mono])
    assert spectrogram(stereo).shape == spectrogram(mono).shape


# --- пики ---------------------------------------------------------------


def test_peaks_are_within_the_working_band() -> None:
    peaks = find_peaks(spectrogram(chirp(3.0)))
    assert peaks
    assert all(MIN_BIN <= p.bin < MAX_BIN for p in peaks)


def test_peak_density_is_capped() -> None:
    """Без ограничения плотности индекс распухает, а хэши перестают различать."""
    seconds = 6.0
    peaks = find_peaks(spectrogram(chirp(seconds)), peaks_per_second=10)
    assert len(peaks) <= 10 * (seconds + 1)


def test_peaks_are_found_in_quiet_passages() -> None:
    """Тихий кусок обязан отдать пики: по брейкдауну трек тоже надо узнавать."""
    loud = chirp(2.0, seed=1)
    quiet = chirp(2.0, seed=2) * 0.02
    peaks = find_peaks(spectrogram(np.concatenate([loud, quiet])))
    boundary = seconds_to_frames(2.0)
    assert any(p.frame > boundary for p in peaks)


def test_silence_gives_no_useful_peaks() -> None:
    peaks = find_peaks(spectrogram(np.zeros(SAMPLE_RATE * 2, dtype=np.float32)))
    assert len(peaks) == 0


def test_peaks_are_sorted_by_time() -> None:
    peaks = find_peaks(spectrogram(chirp(3.0)))
    assert peaks == sorted(peaks, key=lambda p: (p.frame, p.bin))


# --- хэши ---------------------------------------------------------------


def test_pack_hash_is_deterministic() -> None:
    assert pack_hash(100, 200, 10) == pack_hash(100, 200, 10)


def test_pack_hash_distinguishes_all_three_parts() -> None:
    base = pack_hash(100, 200, 10)
    assert pack_hash(101, 200, 10) != base
    assert pack_hash(100, 201, 10) != base
    assert pack_hash(100, 200, 10 + DELTA_BUCKET_FRAMES) != base


def test_delta_is_bucketed_for_tempo_tolerance() -> None:
    """Небольшой сдвиг расстояния не должен менять хэш: иначе питч-фейдер всё ломает."""
    assert pack_hash(100, 200, 10) == pack_hash(100, 200, 10 + DELTA_BUCKET_FRAMES - 1)


def test_pack_hash_stays_within_bit_budget() -> None:
    assert 0 <= pack_hash(511, 511, 10_000) < (1 << 22)


def test_hashes_respect_fan_out() -> None:
    peaks = [Peak(frame=i * 3, bin=50 + i) for i in range(12)]
    assert len(hashes_from_peaks(peaks, fan_out=2)) <= len(peaks) * 2


def test_hashes_skip_pairs_that_are_too_far() -> None:
    peaks = [Peak(frame=0, bin=50), Peak(frame=10_000, bin=60)]
    assert hashes_from_peaks(peaks) == []


def test_hashes_skip_pairs_that_are_too_close() -> None:
    peaks = [Peak(frame=0, bin=50), Peak(frame=1, bin=60)]
    assert hashes_from_peaks(peaks) == []


def test_fingerprint_is_stable() -> None:
    signal = chirp(4.0)
    assert fingerprint(signal) == fingerprint(signal.copy())


def test_fingerprint_density_is_sane() -> None:
    """Порядок величины важен: тысяча хэшей в секунду ломает и память, и поиск."""
    seconds = 8.0
    count = len(fingerprint(chirp(seconds)))
    assert 5 < count / seconds < 200


# --- время --------------------------------------------------------------


def test_frames_and_seconds_round_trip() -> None:
    assert frames_to_seconds(seconds_to_frames(12.5)) == pytest.approx(12.5, abs=0.03)


# --- голосование --------------------------------------------------------


def test_query_finds_its_own_track() -> None:
    tracks = {"a": chirp(12.0, seed=1), "b": chirp(12.0, seed=2), "c": chirp(12.0, seed=3)}
    lookup = build_lookup(tracks)

    start = int(SAMPLE_RATE * 4.0)
    query = tracks["b"][start : start + int(SAMPLE_RATE * 5.0)]
    matches = vote(fingerprint(query), lookup)

    assert matches
    assert matches[0].track_id == "b"
    assert matches[0].offset_sec == pytest.approx(4.0, abs=0.5)


def test_query_of_unknown_audio_is_not_confident() -> None:
    lookup = build_lookup({"a": chirp(12.0, seed=1)})
    matches = vote(fingerprint(chirp(5.0, seed=99)), lookup)
    assert not matches or not matches[0].confident


def test_empty_query_returns_nothing() -> None:
    assert vote([], build_lookup({"a": chirp(5.0)})) == []


def test_query_against_empty_index_returns_nothing() -> None:
    assert vote(fingerprint(chirp(5.0)), {}) == []


def test_distinct_hashes_are_counted_separately_from_votes() -> None:
    """Один и тот же хэш может совпасть много раз, но разнообразия это не добавляет."""
    lookup = {7: [("a", 10), ("a", 10), ("a", 10)]}
    matches = vote([(7, 0), (7, 0)], lookup)
    assert matches[0].votes > matches[0].distinct_hashes


# --- уверенность --------------------------------------------------------


def test_confident_needs_both_votes_and_variety() -> None:
    enough = Match("a", 0.0, votes=MIN_VOTES, total_hashes=100,
                   distinct_hashes=MIN_DISTINCT_HASHES)
    assert enough.confident

    many_votes_no_variety = Match("a", 0.0, votes=500, total_hashes=100, distinct_hashes=5)
    assert not many_votes_no_variety.confident

    variety_but_few_votes = Match("a", 0.0, votes=3, total_hashes=100, distinct_hashes=3)
    assert not variety_but_few_votes.confident


def test_confidence_thresholds_sit_inside_the_measured_gap() -> None:
    """Замеры: у настоящих совпадений разных хэшей не меньше 29, у чужого звука не больше 5."""
    assert 5 < MIN_DISTINCT_HASHES < 29
    assert MIN_VOTES < 32


def test_margin_reports_the_runner_up() -> None:
    match = Match("a", 0.0, votes=100, total_hashes=200, runner_up_votes=25)
    assert match.margin == pytest.approx(4.0)
    assert match.score == pytest.approx(0.5)


def test_margin_without_runner_up_does_not_divide_by_zero() -> None:
    assert Match("a", 0.0, votes=10, total_hashes=10).margin == pytest.approx(10.0)


def test_score_of_empty_query_is_zero() -> None:
    assert Match("a", 0.0, votes=0, total_hashes=0).score == 0.0


# --- сдвиг темпа --------------------------------------------------------


def test_resample_changes_length_the_right_way() -> None:
    signal = chirp(4.0)
    faster = resample_for_tempo(signal, 6.0)
    slower = resample_for_tempo(signal, -6.0)
    assert faster.size < signal.size < slower.size
    assert faster.size == pytest.approx(signal.size / 1.06, rel=0.01)


def test_resample_without_shift_returns_input() -> None:
    signal = chirp(2.0)
    assert resample_for_tempo(signal, 0.0) is signal


def test_resample_of_tiny_signal_does_not_crash() -> None:
    tiny = np.zeros(50, dtype=np.float32)
    assert resample_for_tempo(tiny, 5.0).size > 0
