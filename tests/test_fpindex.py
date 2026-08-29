"""Тесты индекса отпечатков."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rbmate.fingerprint import SAMPLE_RATE, fingerprint, vote
from rbmate.fpindex import INDEX_VERSION, MAX_HASH_OCCURRENCES, FingerprintIndex
from tests.test_fingerprint import build_lookup, chirp


# Область module: сигналы и индекс строятся один раз на весь файл, иначе каждый
# тест пересчитывает отпечатки заново и набор идёт минутами.
@pytest.fixture(scope="module")
def tracks() -> dict[str, np.ndarray]:
    return {name: chirp(14.0, seed=i) for i, name in enumerate("abcde", start=1)}


@pytest.fixture(scope="module")
def index(tracks: dict[str, np.ndarray]) -> FingerprintIndex:
    return FingerprintIndex.build([(tid, fingerprint(s)) for tid, s in tracks.items()])


def chunk(samples: np.ndarray, start_sec: float, length_sec: float = 5.0) -> np.ndarray:
    start = int(SAMPLE_RATE * start_sec)
    return samples[start : start + int(SAMPLE_RATE * length_sec)]


# --- построение ---------------------------------------------------------


def test_index_is_sorted_by_hash(index: FingerprintIndex) -> None:
    """Весь поиск держится на двоичном: массив обязан быть отсортирован."""
    assert np.all(np.diff(index.hashes) >= 0)


def test_index_knows_its_tracks(index: FingerprintIndex, tracks) -> None:
    assert index.track_count == len(tracks)
    assert set(index.track_ids) == set(tracks)


def test_index_arrays_have_the_same_length(index: FingerprintIndex) -> None:
    assert len(index) == index.track_idx.size == index.frames.size


def test_empty_index_is_allowed() -> None:
    empty = FingerprintIndex.build([])
    assert len(empty) == 0
    assert empty.lookup([(1, 0)]) == []


def test_track_without_hashes_does_not_break_building() -> None:
    built = FingerprintIndex.build([("silent", []), ("real", fingerprint(chirp(8.0)))])
    assert built.track_count == 2
    assert len(built) > 0


# --- поиск --------------------------------------------------------------


def test_lookup_finds_the_right_track_and_offset(
    index: FingerprintIndex, tracks: dict[str, np.ndarray]
) -> None:
    matches = index.lookup(fingerprint(chunk(tracks["c"], 6.0)))
    assert matches
    assert matches[0].track_id == "c"
    assert matches[0].offset_sec == pytest.approx(6.0, abs=0.5)


def test_lookup_agrees_with_the_reference_implementation(
    index: FingerprintIndex, tracks: dict[str, np.ndarray]
) -> None:
    """Векторизованный поиск обязан давать то же, что простой перебор на словаре."""
    lookup = build_lookup(tracks)
    query = fingerprint(chunk(tracks["d"], 3.0))

    fast = index.lookup(query)[0]
    slow = vote(query, lookup)[0]

    assert fast.track_id == slow.track_id
    assert fast.votes == slow.votes
    assert fast.distinct_hashes == slow.distinct_hashes
    assert fast.offset_sec == pytest.approx(slow.offset_sec)


def test_lookup_returns_one_row_per_track(index: FingerprintIndex, tracks) -> None:
    matches = index.lookup(fingerprint(chunk(tracks["a"], 5.0)))
    ids = [m.track_id for m in matches]
    assert len(ids) == len(set(ids))


def test_lookup_ranks_by_votes(index: FingerprintIndex, tracks) -> None:
    matches = index.lookup(fingerprint(chunk(tracks["b"], 4.0)))
    assert [m.votes for m in matches] == sorted((m.votes for m in matches), reverse=True)


def test_lookup_of_unknown_audio_is_not_confident(index: FingerprintIndex) -> None:
    matches = index.lookup(fingerprint(chirp(6.0, seed=777)))
    assert not matches or not matches[0].confident


def test_lookup_of_empty_query(index: FingerprintIndex) -> None:
    assert index.lookup([]) == []


def test_lookup_of_hashes_that_are_absent(index: FingerprintIndex) -> None:
    assert index.lookup([(1 << 21, 0), ((1 << 21) + 1, 5)]) == []


def test_overly_common_hashes_are_ignored() -> None:
    """Хэш, встречающийся всюду, ничего не различает и только шумит в голосовании."""
    noisy = 12345
    entries = [
        ("spam", [(noisy, frame) for frame in range(MAX_HASH_OCCURRENCES + 50)]),
        ("real", [(500, 10), (501, 20), (502, 30)]),
    ]
    built = FingerprintIndex.build(entries)
    assert built.lookup([(noisy, 0)]) == []
    assert built.lookup([(500, 0)])[0].track_id == "real"


# --- перебор темпа ------------------------------------------------------


def test_identify_survives_tempo_change(
    index: FingerprintIndex, tracks: dict[str, np.ndarray]
) -> None:
    from rbmate.fingerprint import resample_for_tempo

    original = chunk(tracks["e"], 4.0, length_sec=8.0)
    for shift in (-6.0, -3.0, 3.0, 6.0):
        match = index.identify(resample_for_tempo(original, shift))
        assert match is not None, f"не опознан при сдвиге {shift}%"
        assert match.track_id == "e"


def test_identify_reports_the_winning_tempo_shift(
    index: FingerprintIndex, tracks: dict[str, np.ndarray]
) -> None:
    match = index.identify(chunk(tracks["a"], 5.0, length_sec=8.0))
    assert match is not None
    assert match.tempo_shift == pytest.approx(0.0)


def test_identify_of_silence_returns_nothing_confident(index: FingerprintIndex) -> None:
    match = index.identify(np.zeros(SAMPLE_RATE * 6, dtype=np.float32))
    assert match is None or not match.confident


def test_identify_of_pure_tone_is_not_confident(index: FingerprintIndex) -> None:
    """Постоянный тон набирает голоса повторяющимися хэшами — это не музыка."""
    t = np.arange(SAMPLE_RATE * 8) / SAMPLE_RATE
    tone = (0.4 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    match = index.identify(tone)
    assert match is None or not match.confident


# --- хранение -----------------------------------------------------------


def test_index_round_trips_through_disk(
    index: FingerprintIndex, tmp_path: Path, tracks
) -> None:
    path = tmp_path / "fp.npz"
    index.save(path)
    loaded = FingerprintIndex.load(path)

    assert loaded.track_ids == index.track_ids
    assert np.array_equal(loaded.hashes, index.hashes)
    assert np.array_equal(loaded.frames, index.frames)

    query = fingerprint(chunk(tracks["c"], 6.0))
    assert loaded.lookup(query)[0].track_id == index.lookup(query)[0].track_id


def test_index_creates_missing_directories(index: FingerprintIndex, tmp_path: Path) -> None:
    path = tmp_path / "deep" / "nested" / "fp.npz"
    index.save(path)
    assert path.is_file()


def test_index_of_wrong_version_is_rejected(
    index: FingerprintIndex, tmp_path: Path
) -> None:
    path = tmp_path / "fp.npz"
    np.savez_compressed(
        path,
        version=np.array([INDEX_VERSION + 1]),
        hashes=index.hashes,
        track_idx=index.track_idx,
        frames=index.frames,
        track_ids=np.array(index.track_ids, dtype=object),
    )
    with pytest.raises(ValueError, match="index|индекс|Индекс"):
        FingerprintIndex.load(path)
