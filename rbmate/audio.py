"""Чтение аудиофайлов через ffmpeg.

Почему не soundfile или librosa. Коллекция смешанная: mp3, m4a, wav. У каждой
библиотеки свой набор кодеков, и m4a обычно отваливается первым. ffmpeg читает всё
одинаково, поэтому декодируем им и получаем на выходе всегда одно и то же:
float32 в диапазоне -1..1, нужная частота дискретизации, нужное число каналов.

Бинарник ffmpeg приезжает пакетом imageio-ffmpeg прямо в venv: ставить его в систему
и просить права администратора не нужно.

Файлы открываются только на чтение. Ни теги, ни содержимое не меняются никогда.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

from .errors import DependencyMissingError, RbmateError

logger = logging.getLogger(__name__)

DEFAULT_SAMPLE_RATE = 44100


def no_console() -> int:
    """Флаг запуска «без окна консоли».

    В окне приложения консоли нет, и Windows на каждый запуск ffmpeg открывает
    новую. При разборе коллекции ffmpeg вызывается по разу на трек — примерно раз
    в секунду поверх всего выскакивало чёрное окно и тут же пропадало.

    Флаг существует только в Windows. На остальных системах возвращается ноль, и
    это ровно то значение, которое там разрешено передать.
    """
    if sys.platform != "win32":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


class AudioDecodeError(RbmateError):
    """Аудиофайл не удалось прочитать."""


@lru_cache(maxsize=1)
def ffmpeg_path() -> str:
    """Путь к бинарнику ffmpeg. Сначала свой, из пакета, потом системный."""
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        pass

    import shutil

    system = shutil.which("ffmpeg")
    if system:
        return system

    raise DependencyMissingError(
        "Не найден ffmpeg, без него не прочитать mp3 и m4a.",
        "pip install imageio-ffmpeg",
    )


def decode(
    path: Path | str,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = 2,
    start_sec: float | None = None,
    duration_sec: float | None = None,
) -> np.ndarray:
    """Читает аудио в массив формы (каналы, отсчёты), float32 в диапазоне -1..1.

    `start_sec` и `duration_sec` позволяют взять только нужный кусок трека, не
    декодируя его целиком.
    """
    source = Path(path)
    if not source.is_file():
        raise AudioDecodeError(
            f"Аудиофайл не найден: {source}",
            "Возможно, файл переместили после последнего rbmate scan. Повтори scan.",
        )

    command = [ffmpeg_path(), "-nostdin", "-loglevel", "error"]
    # -ss перед -i означает быструю перемотку по контейнеру, без декодирования начала.
    if start_sec is not None:
        command += ["-ss", f"{max(0.0, start_sec):.3f}"]
    command += ["-i", str(source)]
    if duration_sec is not None:
        command += ["-t", f"{max(0.0, duration_sec):.3f}"]
    command += [
        "-map", "a:0",
        "-f", "f32le",
        "-acodec", "pcm_f32le",
        "-ar", str(sample_rate),
        "-ac", str(channels),
        "-",
    ]

    try:
        result = subprocess.run(
            command, capture_output=True, check=False, creationflags=no_console()
        )
    except OSError as exc:
        raise AudioDecodeError(f"Не удалось запустить ffmpeg: {exc}") from exc

    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        detail = message[-1] if message else "без подробностей"
        raise AudioDecodeError(f"ffmpeg не прочитал {source.name}: {detail}")

    samples = np.frombuffer(result.stdout, dtype=np.float32)
    if samples.size == 0:
        raise AudioDecodeError(f"В файле {source.name} не нашлось звука")

    usable = (samples.size // channels) * channels
    return samples[:usable].reshape(-1, channels).T.copy()


def rms_per_window(
    samples: np.ndarray, boundaries_sec: list[float], sample_rate: int
) -> list[float]:
    """Среднеквадратичная громкость на каждом отрезке между границами.

    `boundaries_sec` это начала отрезков; последний тянется до конца сигнала.
    """
    if samples.size == 0 or not boundaries_sec:
        return []

    mono = samples.mean(axis=0) if samples.ndim > 1 else samples
    total = mono.size
    result: list[float] = []

    for i, start in enumerate(boundaries_sec):
        end = boundaries_sec[i + 1] if i + 1 < len(boundaries_sec) else None
        lo = max(0, int(start * sample_rate))
        hi = total if end is None else min(total, int(end * sample_rate))
        chunk = mono[lo:hi]
        result.append(float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0)
    return result
