"""Тесты живого распознавания. Звуковая карта не нужна: источник подставной."""

from __future__ import annotations

import time
import wave
from pathlib import Path

import numpy as np
import pytest

from rbmate.fingerprint import SAMPLE_RATE, Match, fingerprint
from rbmate.fpindex import FingerprintIndex
from rbmate.listen import (
    SWITCH_CONFIRMATIONS,
    FileSource,
    Listener,
    NowPlaying,
    resample_to_index_rate,
)
from tests.test_fingerprint import chirp


class ScriptedSource:
    """Отдаёт заранее заданные куски звука. Заменяет звуковую карту."""

    name = "подставной источник"

    def __init__(self, blocks: list[np.ndarray]) -> None:
        self.blocks = list(blocks)
        self.started = False
        self.stopped = False

    def start(self) -> None:
        self.started = True

    def read(self) -> np.ndarray:
        return self.blocks.pop(0) if self.blocks else np.zeros(0, dtype=np.float32)

    def stop(self) -> None:
        self.stopped = True

    @property
    def exhausted(self) -> bool:
        return not self.blocks


@pytest.fixture(scope="module")
def tracks() -> dict[str, np.ndarray]:
    return {"one": chirp(20.0, seed=1), "two": chirp(20.0, seed=2)}


@pytest.fixture(scope="module")
def index(tracks: dict[str, np.ndarray]) -> FingerprintIndex:
    return FingerprintIndex.build([(tid, fingerprint(s)) for tid, s in tracks.items()])


def blocks_of(samples: np.ndarray, seconds: float = 0.5) -> list[np.ndarray]:
    size = int(SAMPLE_RATE * seconds)
    return [samples[i : i + size] for i in range(0, samples.size, size)]


# --- приведение частоты -------------------------------------------------


def test_resample_from_card_rate() -> None:
    source = np.zeros((44100, 2), dtype=np.float32)
    assert resample_to_index_rate(source, 44100).size == pytest.approx(SAMPLE_RATE, rel=0.01)


def test_resample_leaves_matching_rate_alone() -> None:
    source = np.arange(100, dtype=np.float32)
    assert np.array_equal(resample_to_index_rate(source, SAMPLE_RATE), source)


def test_resample_mixes_stereo_to_mono() -> None:
    stereo = np.stack([np.ones(1000), np.zeros(1000)], axis=1).astype(np.float32)
    assert resample_to_index_rate(stereo, SAMPLE_RATE)[0] == pytest.approx(0.5)


def test_resample_of_empty_block() -> None:
    assert resample_to_index_rate(np.zeros(0, dtype=np.float32), 44100).size == 0


# --- окно ---------------------------------------------------------------


def test_window_grows_then_stops(index: FingerprintIndex, tracks) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=4.0)
    for block in blocks_of(tracks["one"][: SAMPLE_RATE * 10]):
        listener.feed(block)
    assert listener.buffered_sec <= 4.5
    assert listener.ready


def test_listener_is_not_ready_on_a_short_buffer(index: FingerprintIndex, tracks) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=10.0)
    listener.feed(tracks["one"][: SAMPLE_RATE])
    assert not listener.ready


def test_empty_blocks_are_ignored(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]))
    listener.feed(np.zeros(0, dtype=np.float32))
    assert listener.buffered_sec == 0


# --- распознавание ------------------------------------------------------


def test_identifies_the_playing_track(index: FingerprintIndex, tracks) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=10.0)
    start = SAMPLE_RATE * 5
    listener.feed(tracks["two"][start : start + SAMPLE_RATE * 10])

    playing = listener.identify_now()
    assert playing is not None
    assert playing.track_id == "two"
    # Позиция указывает на конец окна, а не на его начало.
    assert playing.position_sec == pytest.approx(15.0, abs=1.5)


def test_unknown_audio_is_not_reported(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=10.0)
    listener.feed(chirp(10.0, seed=999))
    assert listener.identify_now() is None
    assert listener.state.playing is None


def test_silence_is_not_reported(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=10.0)
    listener.feed(np.zeros(SAMPLE_RATE * 10, dtype=np.float32))
    assert listener.identify_now() is None


def test_attempts_are_counted(index: FingerprintIndex, tracks) -> None:
    listener = Listener(index, ScriptedSource([]), window_sec=10.0)
    listener.feed(tracks["one"][: SAMPLE_RATE * 10])
    listener.identify_now()
    assert listener.state.attempts == 1
    assert listener.state.recognized == 1


# --- смена трека --------------------------------------------------------


def make_playing(track_id: str, position: float = 10.0) -> NowPlaying:
    return NowPlaying(
        track_id=track_id, position_sec=position, detected_at=time.monotonic(),
        votes=100, distinct_hashes=80,
    )


def test_single_detection_does_not_switch_tracks(index: FingerprintIndex) -> None:
    """Во время сведения второй трек мелькает — это не повод считать его текущим."""
    listener = Listener(index, ScriptedSource([]))
    listener._apply(make_playing("one"))
    listener._apply(make_playing("two"))
    assert listener.state.playing is not None
    assert listener.state.playing.track_id == "one"


def test_repeated_detection_switches_tracks(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]))
    listener._apply(make_playing("one"))
    for _ in range(SWITCH_CONFIRMATIONS):
        listener._apply(make_playing("two"))
    assert listener.state.playing is not None
    assert listener.state.playing.track_id == "two"


def test_history_records_the_order_of_tracks(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]))
    listener._apply(make_playing("one"))
    for _ in range(SWITCH_CONFIRMATIONS):
        listener._apply(make_playing("two"))
    assert listener.state.history == ["one", "two"]


def test_history_does_not_repeat_the_same_track(index: FingerprintIndex) -> None:
    listener = Listener(index, ScriptedSource([]))
    for _ in range(5):
        listener._apply(make_playing("one"))
    assert listener.state.history == ["one"]


# --- позиция ------------------------------------------------------------


def test_position_advances_with_the_clock() -> None:
    playing = NowPlaying("a", position_sec=30.0, detected_at=100.0, votes=50,
                         distinct_hashes=40)
    assert playing.position_at(110.0) == pytest.approx(40.0)


def test_position_accounts_for_the_pitch_fader() -> None:
    """Дека разогнана: за десять секунд по часам трек проходит больше десяти."""
    faster = NowPlaying("a", 30.0, detected_at=100.0, votes=50, distinct_hashes=40,
                        tempo_shift=-5.66)
    assert faster.playback_rate == pytest.approx(1.06, abs=0.01)
    assert faster.position_at(110.0) == pytest.approx(40.6, abs=0.1)


def test_position_never_goes_backwards() -> None:
    playing = NowPlaying("a", 30.0, detected_at=100.0, votes=50, distinct_hashes=40)
    assert playing.position_at(90.0) == pytest.approx(30.0)


def test_remaining_time_needs_a_duration() -> None:
    without = NowPlaying("a", 30.0, detected_at=100.0, votes=1, distinct_hashes=1)
    assert without.remaining_at(100.0) is None

    with_duration = NowPlaying("a", 30.0, detected_at=100.0, votes=1,
                               distinct_hashes=1, duration_sec=200.0)
    assert with_duration.remaining_at(100.0) == pytest.approx(170.0)


def test_remaining_time_stops_at_zero() -> None:
    playing = NowPlaying("a", 190.0, detected_at=100.0, votes=1, distinct_hashes=1,
                         duration_sec=200.0)
    assert playing.remaining_at(400.0) == 0.0


def test_duration_is_taken_from_the_cache(index: FingerprintIndex, tracks) -> None:
    listener = Listener(index, ScriptedSource([]), durations={"one": 123.0}, window_sec=10.0)
    listener.feed(tracks["one"][: SAMPLE_RATE * 10])
    playing = listener.identify_now()
    assert playing is not None
    assert playing.duration_sec == pytest.approx(123.0)


# --- цикл ---------------------------------------------------------------


def test_run_stops_when_the_source_dries_up(index: FingerprintIndex, tracks) -> None:
    source = ScriptedSource(blocks_of(tracks["one"][: SAMPLE_RATE * 12]))
    listener = Listener(index, source, window_sec=8.0, interval_sec=0.0)
    updates: list[str] = []

    listener.run(on_update=lambda state: updates.append(
        state.playing.track_id if state.playing else ""
    ))

    assert source.started and source.stopped
    assert "one" in updates


def test_run_releases_the_source_even_after_a_failure(index: FingerprintIndex) -> None:
    class Broken(ScriptedSource):
        def read(self) -> np.ndarray:
            raise RuntimeError("устройство отвалилось")

    source = Broken([np.zeros(10, dtype=np.float32)])
    listener = Listener(index, source)
    with pytest.raises(RuntimeError):
        listener.run()
    assert source.stopped


# --- файловый источник --------------------------------------------------


def write_wav(path: Path, samples: np.ndarray) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes((samples * 32000).astype(np.int16).tobytes())
    return path


def test_file_source_reads_from_the_requested_second(tmp_path: Path, tracks) -> None:
    path = write_wav(tmp_path / "deck.wav", tracks["one"])
    source = FileSource(path, start_sec=5.0, realtime=False)
    source.start()
    assert source.read().size > 0
    source.stop()


def test_file_source_reports_when_it_runs_out(tmp_path: Path, tracks) -> None:
    path = write_wav(tmp_path / "deck.wav", tracks["one"][: SAMPLE_RATE])
    source = FileSource(path, block_sec=0.5, realtime=False)
    source.start()
    while not source.exhausted:
        source.read()
    assert source.read().size == 0


def test_file_source_recognises_its_own_track(
    tmp_path: Path, index: FingerprintIndex, tracks
) -> None:
    """Сквозная проверка: файл как виртуальная дека, распознавание, позиция."""
    path = write_wav(tmp_path / "deck.wav", tracks["two"])
    source = FileSource(path, block_sec=1.0, start_sec=3.0, realtime=False)
    listener = Listener(index, source, window_sec=8.0, interval_sec=0.0)

    source.start()
    for _ in range(9):
        listener.feed(source.read())
    playing = listener.identify_now()
    source.stop()

    assert playing is not None
    assert playing.track_id == "two"
    assert playing.position_sec == pytest.approx(11.0, abs=1.5)


def test_match_confidence_gates_the_listener(index: FingerprintIndex) -> None:
    """Слушатель обязан молчать, пока совпадение не уверенное."""
    weak = Match("one", 10.0, votes=3, total_hashes=100, distinct_hashes=2)
    assert not weak.confident
