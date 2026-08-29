"""Свой анализ аудио: темп, тональность, сетка битов, энергия.

Нужен, чтобы работать с папкой музыки напрямую, без rekordbox. Там, где rekordbox
доступен, его данные всегда лучше — он считает дольше и точнее. Этот модуль их
заменяет, когда взять неоткуда.

Всё на numpy, без librosa и прочих тяжёлых пакетов. Задачи здесь узкие и хорошо
известные, а лишняя зависимость на несколько сотен мегабайт того не стоит.

Точность измерена на 349 треках коллекции, где ответы rekordbox известны, — цифры
приведены в README. Коротко: темп совпадает почти всегда, тональность примерно в двух
третях случаев, и это нормальный уровень для автоматического определения.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)

# Частота, на которой считаем. Выше не нужно: и бочка, и гармоники, по которым
# определяется тональность, лежат сильно ниже.
SAMPLE_RATE = 22050
WINDOW = 2048
# Шаг 256, а не 512. При 43 кадрах в секунду соседние варианты периода отличаются
# сразу на пять процентов, и попасть в темп точнее просто нечем.
HOP = 256
FRAME_RATE = SAMPLE_RATE / HOP  # ~86 кадров в секунду

# Диапазон темпа. Ниже 70 и выше 180 танцевальной музыки практически не бывает,
# а сужение диапазона резко уменьшает число ошибок вдвое и вполовину.
MIN_BPM = 70.0
MAX_BPM = 180.0
# Окно сглаживания для вычитания «фона» из кривой начал. Две секунды — это заведомо
# несколько битов на любом танцевальном темпе, так что сам бит фильтр не трогает.
BASELINE_SEC = 2.0
# Если найденный темп ниже этого, скорее всего сработала ошибка вдвое.
FOLD_BELOW = 90.0

PITCH_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

# Профили Крумхансл — усреднённая «важность» каждой ступени в мажоре и миноре.
# Классика определения тональности: чужой профиль коррелирует хуже своего.
MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
)
MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
)


@dataclass
class Detected:
    """Что удалось понять про трек из самого звука."""

    duration_sec: float = 0.0
    bpm: float | None = None
    bpm_confidence: float = 0.0
    key_raw: str | None = None
    key_confidence: float = 0.0
    # Насколько можно верить сетке битов. У своего анализа она заметно грубее, чем
    # у rekordbox: по замерам попадание в долю около пятой части бита. Для подбора
    # треков это неважно, для советов «начинай ровно на этой секунде» — важно.
    grid_confidence: float = 0.0
    first_downbeat_sec: float = 0.0
    bar_sec: float = 0.0
    total_bars: int = 0
    energy_curve: list[float] = field(default_factory=list)
    band_curve: list[tuple[float, float, float]] = field(default_factory=list)
    intro_bars: int = 0
    outro_bars: int = 0

    @property
    def ok(self) -> bool:
        return self.bpm is not None and self.total_bars > 0


# --- спектр -------------------------------------------------------------


def spectrogram(samples: np.ndarray) -> np.ndarray:
    """Магнитудная спектрограмма, форма (кадры, бины)."""
    mono = samples.mean(axis=0) if samples.ndim > 1 else samples
    mono = np.asarray(mono, dtype=np.float32)
    if mono.size < WINDOW:
        return np.zeros((0, WINDOW // 2 + 1), dtype=np.float32)

    frames = 1 + (mono.size - WINDOW) // HOP
    strided = np.lib.stride_tricks.as_strided(
        mono,
        shape=(frames, WINDOW),
        strides=(mono.strides[0] * HOP, mono.strides[0]),
        writeable=False,
    )
    windowed = strided * np.hanning(WINDOW).astype(np.float32)
    return np.abs(np.fft.rfft(windowed, axis=1)).astype(np.float32)


# Частота, выше которой при поиске фазы спектр не смотрим. Кривая по всему спектру
# ловит в основном хай-хэты: они бьют вдвое и вчетверо чаще бочки и перебивают её.
# По замерам переход на низ улучшил попадание в долю в полтора раза.
BEAT_BAND_HZ = 120.0

# Поправка на то, что кадр спектрограммы относят к его началу, хотя звук размазан по
# всему окну, а разность берётся со следующим кадром. Без неё сетка уезжает на
# постоянные шесть сотых секунды — на замерах ошибка была одинаковой при любой фазе,
# что как раз и выдаёт систематический сдвиг, а не шум.
ANALYSIS_LAG_SEC = (WINDOW / 2 + HOP) / SAMPLE_RATE


def onset_envelope(spec: np.ndarray, max_hz: float | None = None) -> np.ndarray:
    """Кривая «начал звуков»: насколько спектр прибавил по сравнению с прошлым кадром.

    Считается только рост, падение отбрасывается: удар — это резкое прибавление
    энергии, а затухание после него ничего не говорит о том, где следующий удар.

    `max_hz` ограничивает полосу. Для поиска темпа берём весь спектр, для поиска
    фазы — только низ, где бьёт бочка.
    """
    if spec.shape[0] < 2:
        return np.zeros(0, dtype=np.float32)

    if max_hz is not None:
        freqs = np.fft.rfftfreq(WINDOW, 1.0 / SAMPLE_RATE)
        mask = (freqs > 30.0) & (freqs < max_hz)
        spec = spec[:, mask] if mask.any() else spec

    log_spec = np.log1p(spec)
    flux = np.diff(log_spec, axis=0)
    envelope = np.maximum(flux, 0.0).sum(axis=1)
    # Вычитаем скользящее среднее: иначе громкие места дают ложные пики просто
    # потому, что они громкие.
    #
    # Окно обязано быть заметно длиннее одного бита. При окне около полусекунды оно
    # совпадает с периодом биения на привычных темпах, и фильтр вырезает ровно ту
    # частоту, которую мы ищем: темп ещё находится, а фаза становится случайной.
    window = int(FRAME_RATE * BASELINE_SEC)
    if window > 1 and envelope.size > window:
        kernel = np.ones(window, dtype=np.float32) / window
        baseline = np.convolve(envelope, kernel, mode="same")
        envelope = np.maximum(envelope - baseline, 0.0)
    return envelope.astype(np.float32)


# --- темп ---------------------------------------------------------------


# Ожидаемый темп танцевальной музыки и разброс в октавах. Нужны, чтобы гасить
# главную беду определения темпа — ответ вдвое быстрее или вдвое медленнее верного.
# Автокорреляция одинаково любит и настоящий период, и кратный ему, различить их
# по самому сигналу нельзя: и то и другое честные периоды. Выбор делает этот приор.
TEMPO_PRIOR_BPM = 124.0
TEMPO_PRIOR_OCTAVES = 0.85


def detect_tempo(envelope: np.ndarray) -> tuple[float | None, float]:
    """Темп по автокорреляции с приором на привычный диапазон.

    Возвращает (BPM, уверенность 0..1).
    """
    if envelope.size < FRAME_RATE * 8:
        return None, 0.0

    centred = envelope - envelope.mean()
    correlation = np.correlate(centred, centred, mode="full")[centred.size - 1 :]
    if correlation.size < 2 or correlation[0] <= 0:
        return None, 0.0
    correlation = correlation / correlation[0]

    min_lag = max(1, int(round(60.0 * FRAME_RATE / MAX_BPM)))
    max_lag = min(correlation.size - 1, int(round(60.0 * FRAME_RATE / MIN_BPM)))
    if max_lag <= min_lag:
        return None, 0.0

    lags = np.arange(min_lag, max_lag + 1)
    candidates = 60.0 * FRAME_RATE / lags

    # Гребёнка только по степеням двойки. С множителями 3 и 6 период в полтора раза
    # длиннее верного набирает почти такой же отклик, и вместо 126 получается 83 —
    # это была самая частая ошибка на замерах.
    scores = np.zeros(lags.size, dtype=np.float64)
    for multiple in (1, 2, 4, 8):
        multiplied = lags * multiple
        inside = multiplied < correlation.size
        scores[inside] += correlation[multiplied[inside]] / multiple

    prior = np.exp(-0.5 * (np.log2(candidates / TEMPO_PRIOR_BPM) / TEMPO_PRIOR_OCTAVES) ** 2)
    weighted = scores * prior

    best = int(np.argmax(weighted))
    lag = _refine_lag(correlation, int(lags[best]))
    bpm = 60.0 * FRAME_RATE / lag

    others = np.delete(weighted, best)
    confidence = float(
        np.clip((weighted[best] - others.mean()) / (others.std() + 1e-9) / 6.0, 0.0, 1.0)
    )
    return round(bpm, 2), confidence


def _refine_lag(correlation: np.ndarray, lag: int) -> float:
    """Уточняет период между соседними кадрами по вершине параболы.

    Задержка считается целыми кадрами, а между двумя соседними разница по темпу
    доходит до процента. Настоящая вершина почти никогда не попадает ровно в кадр,
    и её положение восстанавливается по трём точкам вокруг.
    """
    if lag <= 0 or lag + 1 >= correlation.size:
        return float(lag)
    left, middle, right = (
        float(correlation[lag - 1]),
        float(correlation[lag]),
        float(correlation[lag + 1]),
    )
    denominator = left - 2 * middle + right
    if abs(denominator) < 1e-12:
        return float(lag)
    shift = 0.5 * (left - right) / denominator
    return float(lag) + float(np.clip(shift, -0.5, 0.5))


def detect_beat_phase(envelope: np.ndarray, bpm: float) -> float:
    """Сдвиг сетки: когда приходится первая доля, в секундах.

    Считается через фазу разложения Фурье на частоте бита. Складывать кривую
    кусками нельзя: длина куска в кадрах не целая, округление копится по треку и
    к концу уводит сетку на целую долю.
    """
    if envelope.size == 0 or bpm <= 0:
        return 0.0
    period = 60.0 / bpm * FRAME_RATE
    if period < 2 or envelope.size < period * 4:
        return 0.0

    index = np.arange(envelope.size)
    projection = np.sum(envelope * np.exp(-2j * np.pi * index / period))
    if projection == 0:
        return 0.0

    # Максимум приходится туда, где фаза обнуляется.
    phase = float(np.angle(projection))
    offset = (-phase / (2 * np.pi)) * period
    seconds = offset / FRAME_RATE + ANALYSIS_LAG_SEC

    beat_sec = 60.0 / bpm
    return float(seconds % beat_sec)


def detect_downbeat(
    bands: np.ndarray, bpm: float, phase_sec: float, beats_per_bar: int = 4
) -> float:
    """Какая из четырёх долей сильная. Ищем по низу: бочка бьёт на «раз»."""
    if bands.size == 0 or bpm <= 0:
        return phase_sec
    beat_sec = 60.0 / bpm
    low = bands[:, 0]

    best_offset, best_score = 0, -1.0
    for offset in range(beats_per_bar):
        total = 0.0
        count = 0
        time = phase_sec + offset * beat_sec
        while time < len(low) / FRAME_RATE:
            index = int(time * FRAME_RATE)
            if index < low.size:
                total += float(low[index])
                count += 1
            time += beat_sec * beats_per_bar
        score = total / count if count else 0.0
        if score > best_score:
            best_offset, best_score = offset, score
    return phase_sec + best_offset * beat_sec


# --- тональность --------------------------------------------------------


# Для тональности нужно своё окно, гораздо длиннее. При 2048 отсчётах шаг по частоте
# получается 10.8 Гц, а между соседними полутонами в басовом регистре всего около 3 Гц —
# ноты просто сливаются в один бин. Здесь шаг 2.7 Гц, и они наконец различимы.
CHROMA_WINDOW = 8192
CHROMA_HOP = 4096


def chroma_frames(mono: np.ndarray) -> np.ndarray:
    """Хрома по кадрам: доля энергии на каждую из двенадцати нот, форма (кадры, 12)."""
    mono = np.asarray(mono, dtype=np.float32)
    if mono.size < CHROMA_WINDOW:
        return np.zeros((0, 12))

    frames = 1 + (mono.size - CHROMA_WINDOW) // CHROMA_HOP
    strided = np.lib.stride_tricks.as_strided(
        mono,
        shape=(frames, CHROMA_WINDOW),
        strides=(mono.strides[0] * CHROMA_HOP, mono.strides[0]),
        writeable=False,
    )
    spec = np.abs(np.fft.rfft(strided * np.hanning(CHROMA_WINDOW).astype(np.float32), axis=1))

    freqs = np.fft.rfftfreq(CHROMA_WINDOW, 1.0 / SAMPLE_RATE)
    # Снизу отсекаем гул, сверху — призвуки тарелок, которые тональности не несут.
    usable = (freqs > 60.0) & (freqs < 1600.0)
    if not usable.any():
        return np.zeros((0, 12))

    midi = 69 + 12 * np.log2(freqs[usable] / 440.0)
    pitch_class = np.round(midi).astype(int) % 12
    band = spec[:, usable]

    # Берём только выраженные частоты. Шумовой «пол» размазан по всем нотам ровно и
    # только портит картину, а тональность несут заметные пики.
    floor = np.percentile(band, 80, axis=1, keepdims=True)
    band = np.maximum(band - floor, 0.0)

    result = np.zeros((band.shape[0], 12), dtype=np.float64)
    for pitch in range(12):
        mask = pitch_class == pitch
        if mask.any():
            result[:, pitch] = band[:, mask].sum(axis=1)

    totals = result.sum(axis=1, keepdims=True)
    # Каждый кадр приводим к единице отдельно: иначе громкий припев решает за весь трек.
    return np.divide(result, totals, out=np.zeros_like(result), where=totals > 0)


def chroma(mono: np.ndarray) -> np.ndarray:
    """Усреднённая хрома трека. Медиана, а не среднее: она устойчива к всплескам."""
    frames = chroma_frames(mono)
    if frames.size == 0:
        return np.zeros(12)
    vector = np.median(frames, axis=0)
    total = vector.sum()
    return vector / total if total > 0 else vector


def detect_key(mono: np.ndarray) -> tuple[str | None, float]:
    """Тональность в классической записи, например «Am» или «F#»."""
    vector = chroma(mono)
    if vector.sum() <= 0:
        return None, 0.0

    scores: list[tuple[float, str]] = []
    for tonic in range(12):
        rotated = np.roll(vector, -tonic)
        for profile, suffix in ((MAJOR_PROFILE, ""), (MINOR_PROFILE, "m")):
            correlation = float(np.corrcoef(rotated, profile)[0, 1])
            if not np.isnan(correlation):
                scores.append((correlation, PITCH_NAMES[tonic] + suffix))

    if not scores:
        return None, 0.0
    scores.sort(reverse=True)
    best, name = scores[0]
    runner_up = scores[1][0] if len(scores) > 1 else 0.0
    confidence = float(np.clip((best - runner_up) * 4.0, 0.0, 1.0))
    return name, confidence


# --- энергия ------------------------------------------------------------


def band_energies(spec: np.ndarray) -> np.ndarray:
    """Три полосы — низ, середина, верх — в каждом кадре, приведённые к 0..1."""
    if spec.size == 0:
        return np.zeros((0, 3), dtype=np.float32)

    freqs = np.fft.rfftfreq(WINDOW, 1.0 / SAMPLE_RATE)
    edges = ((20, 250), (250, 2000), (2000, 8000))
    bands = np.zeros((spec.shape[0], 3), dtype=np.float32)
    for i, (low, high) in enumerate(edges):
        mask = (freqs >= low) & (freqs < high)
        if mask.any():
            bands[:, i] = spec[:, mask].mean(axis=1)

    peak = bands.max()
    return bands / peak if peak > 0 else bands


def to_bars(values: np.ndarray, bar_sec: float, first_sec: float, bars: int) -> list[float]:
    """Сжимает покадровую кривую до одного значения на такт."""
    if values.size == 0 or bar_sec <= 0 or bars <= 0:
        return []
    result: list[float] = []
    for index in range(bars):
        start = int((first_sec + index * bar_sec) * FRAME_RATE)
        end = int((first_sec + (index + 1) * bar_sec) * FRAME_RATE)
        chunk = values[max(0, start) : min(values.size, max(start + 1, end))]
        result.append(float(chunk.mean()) if chunk.size else 0.0)
    return result


def find_intro_outro(energy: list[float], threshold: float = 0.45) -> tuple[int, int]:
    """Сколько тактов занимают разгон в начале и затухание в конце.

    Границей считаем момент, где энергия впервые и в последний раз переваливает
    через долю от типичной по треку. Это грубее разметки rekordbox, но по смыслу
    то же самое: где трек ещё не набрал и где уже отпустил.
    """
    if not energy:
        return 0, 0
    reference = float(np.median(energy))
    if reference <= 0:
        return 0, 0
    limit = reference * threshold

    intro = 0
    while intro < len(energy) and energy[intro] < limit:
        intro += 1
    outro_start = len(energy)
    while outro_start > intro and energy[outro_start - 1] < limit:
        outro_start -= 1

    # Совсем без разгона тоже не бывает: минимум четыре такта считаем интро.
    return max(4, intro), max(4, len(energy) - outro_start)


# --- всё вместе ---------------------------------------------------------


def analyse(samples: np.ndarray) -> Detected:
    """Полный разбор трека из звука. Вход — моно на SAMPLE_RATE."""
    result = Detected()
    mono = samples.mean(axis=0) if samples.ndim > 1 else samples
    result.duration_sec = mono.size / SAMPLE_RATE
    if mono.size < SAMPLE_RATE * 5:
        return result

    spec = spectrogram(mono)
    if spec.size == 0:
        return result

    envelope = onset_envelope(spec)
    beat_envelope = onset_envelope(spec, max_hz=BEAT_BAND_HZ)
    bands = band_energies(spec)

    bpm, confidence = detect_tempo(envelope)
    result.bpm = bpm
    result.bpm_confidence = confidence
    result.key_raw, result.key_confidence = detect_key(mono)

    if bpm is None or bpm <= 0:
        return result

    phase = detect_beat_phase(beat_envelope, bpm)
    result.first_downbeat_sec = detect_downbeat(bands, bpm, phase)
    # Сетка не лучше того, насколько уверенно найден сам темп.
    result.grid_confidence = round(confidence * 0.5, 3)
    result.bar_sec = 60.0 / bpm * 4
    result.total_bars = max(
        0, int((result.duration_sec - result.first_downbeat_sec) / result.bar_sec)
    )

    loudness = bands.mean(axis=1)
    result.energy_curve = to_bars(
        loudness, result.bar_sec, result.first_downbeat_sec, result.total_bars
    )
    per_band = [
        to_bars(bands[:, i], result.bar_sec, result.first_downbeat_sec, result.total_bars)
        for i in range(3)
    ]
    result.band_curve = list(zip(per_band[0], per_band[1], per_band[2], strict=False))
    result.intro_bars, result.outro_bars = find_intro_outro(result.energy_curve)
    return result
