"""Живое распознавание: что играет прямо сейчас и на какой оно секунде.

Источник звука сменный, и это принципиально. Возвратный канал FLX4 — лишь один из
вариантов; без контроллера ровно та же логика работает от системной петли (Стерео
микшер) или от файла, проигрываемого в реальном времени. Распознаватель не знает,
откуда пришли отсчёты.

Позиция внутри трека берётся не только из распознавания. Опознание идёт раз в
несколько секунд, а между опознаниями позиция просто едет по часам — с поправкой на
питч-фейдер. Поэтому обратный отсчёт до точки сведения обновляется плавно, а не
скачками.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .errors import RbmateError
from .fingerprint import SAMPLE_RATE, Match
from .fpindex import FingerprintIndex

logger = logging.getLogger(__name__)

# Окно распознавания. Пятнадцать секунд выбраны по замерам: на десяти позиция
# иногда промахивалась на минуту, на пятнадцати худшая ошибка — две десятых секунды.
WINDOW_SEC = 15.0
# Как часто пересчитывать. Чаще смысла нет: между опознаниями позиция едет по часам.
INTERVAL_SEC = 4.0
# Сколько подряд опознаний другого трека нужно, чтобы признать смену. Одиночное
# срабатывание во время сведения — это второй трек, а не смена.
SWITCH_CONFIRMATIONS = 2
# Ниже этого уровня в окне нет музыки. Это не абсолютная тишина: у линейного входа
# всегда есть шум, а у петли — фон системы. Порог взят с большим запасом вниз от
# любой музыки и с запасом вверх от шума простаивающего входа.
SILENCE_LEVEL = 0.004


class AudioSourceError(RbmateError):
    """Источник звука не открылся."""


class AudioSource(Protocol):
    """Любой источник отдаёт моно на частоте SAMPLE_RATE."""

    name: str

    def start(self) -> None: ...
    def read(self) -> np.ndarray: ...
    def stop(self) -> None: ...


def resample_to_index_rate(samples: np.ndarray, source_rate: int) -> np.ndarray:
    """Приводит звук к частоте, на которой считаются отпечатки."""
    mono = samples.mean(axis=1) if samples.ndim > 1 else samples
    if source_rate == SAMPLE_RATE or mono.size == 0:
        return mono.astype(np.float32)
    target = int(mono.size * SAMPLE_RATE / source_rate)
    if target <= 1:
        return np.zeros(0, dtype=np.float32)
    positions = np.linspace(0, mono.size - 1, target)
    return np.interp(positions, np.arange(mono.size), mono).astype(np.float32)


def _device_name(device: int | str | None) -> str:
    """Читаемое имя входа. Не падает, если звуковой подсистемы нет вовсе."""
    default = "устройство по умолчанию" if device is None else str(device)
    try:
        import sounddevice as sd

        return str(sd.query_devices(device, "input")["name"])
    except Exception:
        return default


class DeviceSource:
    """Звук со звуковой карты: петля, линейный вход, возвратный канал контроллера."""

    def __init__(self, device: int | str | None = None, block_sec: float = 0.5) -> None:
        self.device = device
        self.block_sec = block_sec
        # Имя узнаём сразу, а не при старте потока: его показывают пользователю
        # раньше, чем поток открывается, и номер устройства ему ничего не говорит.
        self.name = _device_name(device)
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=64)
        self._stream: Any = None
        self._rate = SAMPLE_RATE

    def start(self) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise AudioSourceError(
                "Не установлен sounddevice, слушать звук нечем.",
                "pip install sounddevice",
            ) from exc

        try:
            info = sd.query_devices(self.device, "input")
        except Exception as exc:
            raise AudioSourceError(
                f"Устройство {self.device!r} не найдено или не умеет записывать.",
                "Посмотри список: rbmate devices",
            ) from exc

        self.name = str(info["name"])
        self._rate = int(info["default_samplerate"])
        channels = min(2, int(info["max_input_channels"]))

        def callback(indata, _frames, _time, status):  # type: ignore[no-untyped-def]
            if status:
                logger.debug("состояние потока: %s", status)
            try:
                self._queue.put_nowait(indata.copy())
            except queue.Full:
                # Отстали от потока: свежий звук важнее старого.
                logger.debug("очередь захвата переполнена, кадр отброшен")

        self._stream = sd.InputStream(
            device=self.device,
            channels=channels,
            samplerate=self._rate,
            blocksize=int(self._rate * self.block_sec),
            callback=callback,
        )
        self._stream.start()

    def read(self) -> np.ndarray:
        try:
            block = self._queue.get(timeout=2.0)
        except queue.Empty:
            return np.zeros(0, dtype=np.float32)
        return resample_to_index_rate(block, self._rate)

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None


class FileSource:
    """Файл, проигрываемый в реальном времени. Виртуальная дека для тренировки.

    Нужна не только для тестов. Пока контроллера нет, это единственный способ
    посмотреть, как ассистент ведёт себя на живом потоке.
    """

    def __init__(self, path: Path, block_sec: float = 0.5, speed: float = 1.0,
                 start_sec: float = 0.0, realtime: bool = True) -> None:
        self.path = Path(path)
        self.block_sec = block_sec
        self.speed = speed
        self.start_sec = start_sec
        self.realtime = realtime
        self.name = self.path.name
        self._samples = np.zeros(0, dtype=np.float32)
        self._position = 0
        self._next_block_at = 0.0

    def start(self) -> None:
        from .audio import decode

        self._samples = decode(self.path, sample_rate=SAMPLE_RATE, channels=1)[0]
        self._position = int(self.start_sec * SAMPLE_RATE)
        self._next_block_at = time.monotonic()

    def read(self) -> np.ndarray:
        size = int(SAMPLE_RATE * self.block_sec)
        if self._position >= self._samples.size:
            return np.zeros(0, dtype=np.float32)

        if self.realtime:
            delay = self._next_block_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._next_block_at += self.block_sec / max(self.speed, 1e-6)

        block = self._samples[self._position : self._position + size]
        self._position += size
        return block

    def stop(self) -> None:
        self._samples = np.zeros(0, dtype=np.float32)

    @property
    def exhausted(self) -> bool:
        return self._position >= self._samples.size


@dataclass
class NowPlaying:
    """Что звучит сейчас, по мнению распознавателя."""

    track_id: str
    position_sec: float
    detected_at: float
    votes: int
    distinct_hashes: int
    tempo_shift: float = 0.0
    duration_sec: float = 0.0

    @property
    def playback_rate(self) -> float:
        """Во сколько раз дека быстрее оригинала.

        Распознавание подбирает, насколько растянуть живой звук, чтобы он совпал с
        записью. Обратная величина и есть скорость деки.
        """
        return 1.0 / (1.0 + self.tempo_shift / 100.0)

    def position_at(self, now: float) -> float:
        """Позиция в треке с учётом времени, прошедшего с последнего опознания."""
        elapsed = max(0.0, now - self.detected_at)
        return self.position_sec + elapsed * self.playback_rate

    def remaining_at(self, now: float) -> float | None:
        if not self.duration_sec:
            return None
        return max(0.0, self.duration_sec - self.position_at(now))


@dataclass
class ListenerState:
    """Состояние слушателя, которое отдаётся наружу — в консоль или в веб."""

    playing: NowPlaying | None = None
    # Второй распознанный трек: во время сведения их честно два.
    also_playing: NowPlaying | None = None
    last_attempt_at: float = 0.0
    attempts: int = 0
    recognized: int = 0
    source_name: str = ""
    history: list[str] = field(default_factory=list)
    # Громкость последнего окна. Нужна, чтобы отличить паузу от «играет, но не
    # узнаю»: в первом случае на входе тишина, во втором звук есть.
    level: float = 0.0

    @property
    def silent(self) -> bool:
        return self.level < SILENCE_LEVEL


class Listener:
    """Крутит окно звука и раз в несколько секунд спрашивает индекс, что это."""

    def __init__(
        self,
        index: FingerprintIndex,
        source: AudioSource,
        durations: dict[str, float] | None = None,
        window_sec: float = WINDOW_SEC,
        interval_sec: float = INTERVAL_SEC,
    ) -> None:
        self.index = index
        self.source = source
        self.durations = durations or {}
        self.window_sec = window_sec
        self.interval_sec = interval_sec

        self.state = ListenerState(source_name=getattr(source, "name", ""))
        self._buffer: deque[np.ndarray] = deque()
        self._buffered = 0
        self._pending_switch: list[str] = []
        self._stop = threading.Event()

    # --- накопление ------------------------------------------------------

    def feed(self, block: np.ndarray) -> None:
        if block.size == 0:
            return
        self._buffer.append(block)
        self._buffered += block.size
        limit = int(self.window_sec * SAMPLE_RATE)
        while self._buffered - self._buffer[0].size >= limit:
            self._buffered -= self._buffer.popleft().size

    @property
    def buffered_sec(self) -> float:
        return self._buffered / SAMPLE_RATE

    @property
    def ready(self) -> bool:
        # Раньше половины окна опознавать бессмысленно: голосов не наберётся.
        return self.buffered_sec >= self.window_sec * 0.6

    def window(self) -> np.ndarray:
        if not self._buffer:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(list(self._buffer))

    # --- распознавание ---------------------------------------------------

    def _to_now_playing(self, match: Match, now: float, window_sec: float) -> NowPlaying:
        rate = 1.0 / (1.0 + match.tempo_shift / 100.0)
        # Смещение указывает на начало окна, а нас интересует текущий момент.
        position = match.offset_sec + window_sec * rate
        return NowPlaying(
            track_id=match.track_id,
            position_sec=position,
            detected_at=now,
            votes=match.votes,
            distinct_hashes=match.distinct_hashes,
            tempo_shift=match.tempo_shift,
            duration_sec=self.durations.get(match.track_id, 0.0),
        )

    def identify_now(self) -> NowPlaying | None:
        """Один проход распознавания по накопленному окну."""
        samples = self.window()
        if samples.size == 0:
            return None

        now = time.monotonic()
        self.state.last_attempt_at = now
        self.state.attempts += 1
        # Громкость окна считаем всегда, даже когда узнать не удалось: именно она
        # отвечает на вопрос «деку поставили на паузу или просто не разобрал».
        self.state.level = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))

        window_sec = samples.size / SAMPLE_RATE
        candidates = self.index.identify_candidates(samples)
        if not candidates or not candidates[0].confident:
            return None

        match = candidates[0]
        self.state.recognized += 1
        current = self._to_now_playing(match, now, window_sec)

        # Второй трек в сведении: следующий по голосам кандидат того же прогона.
        self.state.also_playing = next(
            (
                self._to_now_playing(other, now, window_sec)
                for other in candidates[1:]
                if other.track_id != match.track_id and other.confident
            ),
            None,
        )

        self._apply(current)
        return self.state.playing

    def _apply(self, candidate: NowPlaying) -> None:
        """Меняет текущий трек не сразу: одиночное срабатывание может быть сведением."""
        playing = self.state.playing
        if playing is None or playing.track_id == candidate.track_id:
            self._pending_switch.clear()
            self.state.playing = candidate
            if playing is None or playing.track_id != candidate.track_id:
                self._remember(candidate.track_id)
            return

        self._pending_switch.append(candidate.track_id)
        if len(self._pending_switch) >= SWITCH_CONFIRMATIONS and all(
            t == candidate.track_id for t in self._pending_switch[-SWITCH_CONFIRMATIONS:]
        ):
            self._pending_switch.clear()
            self.state.playing = candidate
            self._remember(candidate.track_id)

    def _remember(self, track_id: str) -> None:
        if not self.state.history or self.state.history[-1] != track_id:
            self.state.history.append(track_id)
            del self.state.history[:-50]

    # --- цикл ------------------------------------------------------------

    def stop(self) -> None:
        self._stop.set()

    def run(self, on_update: object = None) -> None:
        """Основной цикл: читает звук, копит окно, раз в интервал опознаёт."""
        self.source.start()
        last_identify = 0.0
        try:
            while not self._stop.is_set():
                block = self.source.read()
                if block.size == 0 and getattr(self.source, "exhausted", False):
                    break
                self.feed(block)

                now = time.monotonic()
                if self.ready and now - last_identify >= self.interval_sec:
                    last_identify = now
                    self.identify_now()
                    if callable(on_update):
                        on_update(self.state)
        finally:
            self.source.stop()
