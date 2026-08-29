"""Разметка вокала: где в треке поёт голос.

Единственный признак, который rekordbox не считает и который приходится добывать
самим. Трек разделяется на стемы моделью Hybrid Demucs, из четырёх дорожек берётся
вокальная, и по ней считается присутствие голоса в каждом такте.

Модель берём из torchaudio, а не из пакета demucs: там та же самая обученная сеть,
но без отдельного дерева зависимостей, которое конфликтует с современным torch.

Важное про меру. Считаем не громкость вокала саму по себе, а её долю от общей
громкости такта. Иначе тихий трек с вокалом выглядел бы инструментальным, а
инструментальный, но громкий — наоборот. Доля не зависит от уровня мастеринга.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from .audio import DEFAULT_SAMPLE_RATE
from .errors import DependencyMissingError

logger = logging.getLogger(__name__)

# Длина куска, который модель обрабатывает за раз. Целый трек в память видеокарты
# не помещается, а слишком мелкие куски теряют контекст и звучат рвано.
SEGMENT_SEC = 15.0
# Куски перекрываются и сшиваются плавно, иначе на стыках слышны щелчки.
OVERLAP_SEC = 0.5

_EPS = 1e-9


@dataclass
class VocalResult:
    """Доля вокала в каждом такте, значения примерно в диапазоне 0..1."""

    per_bar: list[float]
    device: str
    seconds_processed: float


def _require_torch():  # type: ignore[no-untyped-def]
    try:
        import torch

        return torch
    except ImportError as exc:
        raise DependencyMissingError(
            "Не установлен torch, без него не разделить трек на стемы.",
            "pip install torch torchaudio --index-url "
            "https://download.pytorch.org/whl/cu124",
        ) from exc


def pick_device(requested: str | None = None) -> str:
    """Выбирает, на чём считать. Видеокарта быстрее процессора примерно на порядок."""
    torch = _require_torch()
    if requested:
        return requested
    return "cuda" if torch.cuda.is_available() else "cpu"


class VocalSeparator:
    """Обёртка над моделью разделения. Модель грузится один раз и переиспользуется."""

    def __init__(self, device: str | None = None, segment_sec: float = SEGMENT_SEC) -> None:
        self.torch = _require_torch()
        self.device = pick_device(device)
        self.segment_sec = segment_sec
        self._model = None
        self._sources: list[str] = []
        self._sample_rate = DEFAULT_SAMPLE_RATE

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            from torchaudio.pipelines import HDEMUCS_HIGH_MUSDB_PLUS as bundle
        except ImportError as exc:
            raise DependencyMissingError(
                "В torchaudio нет модели разделения на стемы.",
                "Обнови torchaudio: pip install -U torchaudio",
            ) from exc

        logger.info("Загружаю модель разделения на стемы, устройство %s", self.device)
        model = bundle.get_model()
        model.to(self.device)
        model.eval()

        self._model = model
        self._sources = list(model.sources)
        self._sample_rate = int(bundle.sample_rate)

    def separate_vocals(self, waveform: np.ndarray) -> np.ndarray:
        """Возвращает вокальную дорожку той же формы, что и вход.

        Вход и выход — массивы (каналы, отсчёты) на частоте `self.sample_rate`.
        """
        self._load()
        torch = self.torch
        assert self._model is not None

        audio = torch.from_numpy(np.ascontiguousarray(waveform, dtype=np.float32))
        if audio.ndim == 1:
            audio = audio.unsqueeze(0)
        if audio.shape[0] == 1:
            audio = audio.repeat(2, 1)  # модель ждёт стерео

        # Модель обучена на нормализованном входе, поэтому приводим и возвращаем обратно.
        mean = audio.mean(dim=(0, 1), keepdim=True)
        std = audio.std(dim=(0, 1), keepdim=True).clamp_min(_EPS)
        audio = (audio - mean) / std

        vocal_index = self._sources.index("vocals")
        total = audio.shape[1]
        segment = int(self.segment_sec * self._sample_rate)
        overlap = int(OVERLAP_SEC * self._sample_rate)
        step = max(1, segment - overlap)

        output = torch.zeros_like(audio)
        weights = torch.zeros(total, dtype=torch.float32)
        # Треугольное окно: в середине куска доверяем результату полностью,
        # к краям вес спадает, и соседние куски плавно перетекают друг в друга.
        window = torch.ones(segment, dtype=torch.float32)
        if overlap > 0:
            ramp = torch.linspace(0.0, 1.0, overlap)
            window[:overlap] = ramp
            window[-overlap:] = ramp.flip(0)

        with torch.no_grad():
            for start in range(0, total, step):
                end = min(start + segment, total)
                chunk = audio[:, start:end].unsqueeze(0).to(self.device)
                separated = self._model(chunk)[0, vocal_index].cpu()

                length = end - start
                weight = window[:length].clone()
                if start == 0:
                    weight[: min(overlap, length)] = 1.0
                if end >= total:
                    weight[-min(overlap, length) :] = 1.0

                output[:, start:end] += separated[:, :length] * weight
                weights[start:end] += weight
                if end >= total:
                    break

        output = output / weights.clamp_min(_EPS)
        result = (output * std + mean).numpy()
        return np.asarray(result, dtype=np.float32)

    def close(self) -> None:
        """Освобождает память видеокарты."""
        self._model = None
        if self.device.startswith("cuda"):
            self.torch.cuda.empty_cache()


# Такт тише этой доли от типичной громкости трека считаем тишиной. Там доля вокала
# ничего не значит: в затухании и в паузе шум разделения делится на такой же шум и
# даёт единицу на ровном месте.
SILENCE_FLOOR = 0.1


def vocal_ratio_per_bar(
    mix: np.ndarray,
    vocals: np.ndarray,
    sample_rate: int,
    downbeats: list[float],
    silence_floor: float = SILENCE_FLOOR,
) -> list[float]:
    """Доля вокала в общей громкости для каждого такта.

    Ноль означает «голоса нет», значения около половины и выше — «поёт в полный
    голос». Единица это не ошибка: в брейкдауне барабаны и бас уходят, и вокал
    действительно составляет почти весь трек.
    """
    if not downbeats or mix.size == 0:
        return []

    mix_mono = mix.mean(axis=0) if mix.ndim > 1 else mix
    voc_mono = vocals.mean(axis=0) if vocals.ndim > 1 else vocals
    total = min(mix_mono.size, voc_mono.size)
    bar_sec = (
        (downbeats[-1] - downbeats[0]) / (len(downbeats) - 1) if len(downbeats) > 1 else 2.0
    )

    levels: list[tuple[float, float]] = []
    for i, start in enumerate(downbeats):
        end = downbeats[i + 1] if i + 1 < len(downbeats) else start + bar_sec
        lo = max(0, int(start * sample_rate))
        hi = min(total, int(end * sample_rate))
        if hi <= lo:
            levels.append((0.0, 0.0))
            continue
        levels.append(
            (
                float(np.sqrt(np.mean(np.square(mix_mono[lo:hi])))),
                float(np.sqrt(np.mean(np.square(voc_mono[lo:hi])))),
            )
        )

    audible = [mix_rms for mix_rms, _ in levels if mix_rms > 0]
    # Ориентир — медиана, а не максимум: один громкий такт не должен задирать порог.
    reference = float(np.median(audible)) if audible else 0.0
    threshold = reference * silence_floor

    result: list[float] = []
    for mix_rms, voc_rms in levels:
        if mix_rms <= threshold:
            result.append(0.0)
        else:
            result.append(min(1.0, voc_rms / (mix_rms + _EPS)))
    return result
