"""Тесты декодирования аудио. Тестовый сигнал генерируем сами, чужих файлов нет."""

from __future__ import annotations

import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from rbmate.audio import AudioDecodeError, decode, ffmpeg_path, rms_per_window

SAMPLE_RATE = 44100


def write_wav(path: Path, seconds: float = 2.0, freq: float = 440.0, channels: int = 2) -> Path:
    """Пишет синусоиду в 16-битный wav: его прочитает любой ffmpeg."""
    count = int(SAMPLE_RATE * seconds)
    t = np.arange(count) / SAMPLE_RATE
    wave_data = (0.5 * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)

    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        frames = np.repeat(wave_data, channels) if channels > 1 else wave_data
        handle.writeframes(frames.tobytes())
    return path


@pytest.fixture(scope="module")
def ffmpeg_available() -> bool:
    try:
        ffmpeg_path()
    except Exception:
        pytest.skip("ffmpeg недоступен")
    return True


@pytest.fixture
def tone(tmp_path: Path) -> Path:
    return write_wav(tmp_path / "tone.wav")


def test_ffmpeg_is_found(ffmpeg_available: bool) -> None:
    path = ffmpeg_path()
    assert Path(path).exists()


def test_ffmpeg_runs(ffmpeg_available: bool) -> None:
    result = subprocess.run([ffmpeg_path(), "-version"], capture_output=True)
    assert result.returncode == 0
    assert b"ffmpeg version" in result.stdout


def test_decode_returns_channels_first(ffmpeg_available: bool, tone: Path) -> None:
    samples = decode(tone)
    assert samples.shape[0] == 2
    assert samples.dtype == np.float32
    assert samples.shape[1] == pytest.approx(2 * SAMPLE_RATE, rel=0.01)


def test_decode_is_in_unit_range(ffmpeg_available: bool, tone: Path) -> None:
    samples = decode(tone)
    assert 0.4 < float(np.abs(samples).max()) <= 1.0


def test_decode_can_downmix_to_mono(ffmpeg_available: bool, tone: Path) -> None:
    assert decode(tone, channels=1).shape[0] == 1


def test_decode_resamples(ffmpeg_available: bool, tone: Path) -> None:
    samples = decode(tone, sample_rate=22050)
    assert samples.shape[1] == pytest.approx(2 * 22050, rel=0.01)


def test_decode_slice_takes_only_requested_part(ffmpeg_available: bool, tmp_path: Path) -> None:
    source = write_wav(tmp_path / "long.wav", seconds=6.0)
    samples = decode(source, start_sec=2.0, duration_sec=1.0)
    assert samples.shape[1] == pytest.approx(SAMPLE_RATE, rel=0.02)


def test_decode_missing_file_explains(tmp_path: Path) -> None:
    with pytest.raises(AudioDecodeError) as info:
        decode(tmp_path / "нет.mp3")
    assert info.value.hint


def test_decode_rejects_non_audio(ffmpeg_available: bool, tmp_path: Path) -> None:
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"this is not audio at all")
    with pytest.raises(AudioDecodeError):
        decode(junk)


# --- громкость по окнам -------------------------------------------------


def test_rms_per_window_splits_by_boundaries() -> None:
    quiet = np.zeros((1, SAMPLE_RATE), dtype=np.float32)
    loud = np.full((1, SAMPLE_RATE), 0.5, dtype=np.float32)
    signal = np.concatenate([quiet, loud], axis=1)

    values = rms_per_window(signal, [0.0, 1.0], SAMPLE_RATE)
    assert values[0] == pytest.approx(0.0, abs=1e-6)
    assert values[1] == pytest.approx(0.5, abs=1e-3)


def test_rms_per_window_averages_channels() -> None:
    signal = np.stack(
        [np.full(SAMPLE_RATE, 1.0, dtype=np.float32), np.zeros(SAMPLE_RATE, dtype=np.float32)]
    )
    assert rms_per_window(signal, [0.0], SAMPLE_RATE)[0] == pytest.approx(0.5, abs=1e-3)


@pytest.mark.parametrize(
    "samples,boundaries",
    [(np.zeros((1, 0), dtype=np.float32), [0.0]), (np.zeros((1, 10), dtype=np.float32), [])],
)
def test_rms_per_window_on_empty_input(samples: np.ndarray, boundaries: list[float]) -> None:
    assert rms_per_window(samples, boundaries, SAMPLE_RATE) == []


def test_rms_per_window_handles_boundary_past_end() -> None:
    signal = np.full((1, SAMPLE_RATE), 0.5, dtype=np.float32)
    values = rms_per_window(signal, [0.0, 5.0], SAMPLE_RATE)
    assert values[1] == 0.0


def test_ffmpeg_runs_without_a_console_window(monkeypatch, tmp_path) -> None:
    """В окне приложения консоли нет, и каждый ffmpeg открывал бы свою.

    При разборе коллекции ffmpeg запускается по разу на трек — экран мигал
    чёрными окнами примерно раз в секунду.
    """
    import subprocess as sp

    from rbmate import audio

    seen: dict[str, object] = {}

    class Result:
        returncode = 0
        stdout = np.zeros(1024, dtype=np.float32).tobytes()
        stderr = b""

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return Result()

    monkeypatch.setattr(audio.subprocess, "run", fake_run)
    monkeypatch.setattr(audio, "ffmpeg_path", lambda: "ffmpeg")
    track = tmp_path / "t.mp3"
    track.write_bytes(b"x")
    audio.decode(track, channels=1)

    if sys.platform == "win32":
        assert seen.get("creationflags") == sp.CREATE_NO_WINDOW
    else:
        assert seen.get("creationflags") == 0


def test_no_console_is_zero_outside_windows(monkeypatch) -> None:
    """На не-Windows ноль — единственное разрешённое значение этого аргумента."""
    from rbmate import audio

    monkeypatch.setattr(audio.sys, "platform", "linux")
    assert audio.no_console() == 0
