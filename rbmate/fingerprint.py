"""Акустический отпечаток: узнать играющий трек по куску звука.

Зачем это нужно. rekordbox не сообщает наружу, что играет сейчас, а Pro DJ Link у
FLX4 нет. Единственный способ узнать текущий трек — слушать выход и сравнивать с
собственной коллекцией.

Как устроено. Классическая схема «созвездия», та же, что у Shazam.

1. Звук переводится в спектрограмму.
2. В каждом кадре берутся самые громкие точки по нескольким частотным полосам —
   получается разреженная карта пиков. Она переживает эквалайзер, сжатие и шум,
   потому что громкие пики остаются громкими.
3. Каждый пик связывается с несколькими следующими за ним. Пара «частота первого,
   частота второго, расстояние по времени» пакуется в одно число — хэш.
4. Хэши коллекции лежат в индексе. У куска живого звука считаются такие же хэши,
   и совпадения голосуют не только за трек, но и за смещение внутри него.

Голосование за смещение — главное. Случайные совпадения хэшей размазаны по всем
смещениям, а настоящий трек даёт резкий пик в одной точке, и эта точка сразу говорит,
на какой секунде трека мы находимся.

Модуль чистый: ни базы, ни файлов, ни звуковых устройств.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Отпечатку хватает узкой полосы: всё, что нужно, лежит ниже 5 кГц. Низкая частота
# дискретизации делает разбор в несколько раз быстрее.
SAMPLE_RATE = 11025
WINDOW = 1024
HOP = 256
# Один кадр спектрограммы это HOP / SAMPLE_RATE секунды.
FRAME_SEC = HOP / SAMPLE_RATE

# Рабочий диапазон бинов. Ниже — гул и бочка, которые диджей крутит эквалайзером,
# выше — шипение, которое первым умирает при сжатии.
MIN_BIN = 6
MAX_BIN = 400

# Пик должен быть максимумом в этой окрестности. Требование локального максимума —
# то, что делает карту пиков разреженной и устойчивой.
PEAK_NEIGHBOURHOOD_FRAMES = 3
PEAK_NEIGHBOURHOOD_BINS = 5

# Плотность пиков: сколько самых громких оставлять на каждую секунду. Ограничение
# обязательно. Без него громкие места отдают тысячи пиков, индекс распухает, хэши
# перестают быть различимыми, и поиск замедляется на порядки.
PEAKS_PER_SECOND = 12

# Сколько следующих пиков связывать с каждым.
FAN_OUT = 4
# Окно поиска пары, в кадрах.
MIN_DELTA_FRAMES = 2
MAX_DELTA_FRAMES = 42
# Расстояние по времени в хэше огрубляется до корзин. Это и даёт устойчивость к
# питч-фейдеру: при мастер-темпе частоты не меняются, меняются только расстояния,
# и сдвиг на шесть процентов остаётся внутри своей корзины.
DELTA_BUCKET_FRAMES = 5

_FREQ_BITS = 9
_DELTA_BITS = 4
_MAX_FREQ = (1 << _FREQ_BITS) - 1
_MAX_DELTA = (1 << _DELTA_BITS) - 1

# Смещение при голосовании тоже огрубляется: живой звук не совпадает с записью
# кадр в кадр, а при сдвинутом темпе смещение ещё и плывёт по ходу куска.
OFFSET_BUCKET_FRAMES = 8

# Пороги уверенности выставлены по замерам на индексе из 349 треков.
#
#                        настоящие совпадения   шум, тишина, синусоида
#   голоса                  минимум 32              максимум 130
#   разных хэшей            минимум 29              максимум 5
#
# По голосам чужой звук неотличим от музыки: постоянный тон набирает сотню голосов
# от пяти повторяющихся хэшей. Разделяет именно разнообразие, и зазор там шестикратный.
MIN_VOTES = 20
MIN_DISTINCT_HASHES = 15


@dataclass(frozen=True)
class Peak:
    frame: int
    bin: int


@dataclass
class Match:
    """Результат опознания: трек, позиция в нём и насколько мы уверены."""

    track_id: str
    offset_sec: float
    votes: int
    total_hashes: int
    runner_up_votes: int = 0
    tempo_shift: float = 0.0
    # Сколько разных хэшей запроса проголосовало за этот результат. Отличается от
    # votes: один хэш может совпасть много раз.
    distinct_hashes: int = 0

    @property
    def score(self) -> float:
        """Доля хэшей запроса, проголосовавших за это смещение."""
        return self.votes / self.total_hashes if self.total_hashes else 0.0

    @property
    def margin(self) -> float:
        """Во сколько раз победитель убедительнее следующего кандидата.

        Внимание: во время сведения margin честно падает почти до единицы, потому
        что второй трек действительно играет и действительно набирает голоса.
        Поэтому в признак уверенности margin не входит.
        """
        return self.votes / max(1, self.runner_up_votes)

    @property
    def confident(self) -> bool:
        return self.votes >= MIN_VOTES and self.distinct_hashes >= MIN_DISTINCT_HASHES


def to_mono(samples: np.ndarray) -> np.ndarray:
    if samples.ndim > 1:
        return samples.mean(axis=0)
    return samples


def spectrogram(samples: np.ndarray) -> np.ndarray:
    """Магнитудная спектрограмма, форма (кадры, бины)."""
    mono = to_mono(samples).astype(np.float32)
    if mono.size < WINDOW:
        return np.zeros((0, WINDOW // 2 + 1), dtype=np.float32)

    frames = 1 + (mono.size - WINDOW) // HOP
    # Раскладываем сигнал на перекрывающиеся окна без копирования данных.
    strided = np.lib.stride_tricks.as_strided(
        mono,
        shape=(frames, WINDOW),
        strides=(mono.strides[0] * HOP, mono.strides[0]),
        writeable=False,
    )
    windowed = strided * np.hanning(WINDOW).astype(np.float32)
    return np.abs(np.fft.rfft(windowed, axis=1)).astype(np.float32)


def _max_filter(values: np.ndarray, frames: int, bins: int) -> np.ndarray:
    """Максимум в прямоугольной окрестности. Замена scipy.ndimage.maximum_filter."""
    result = values
    for axis, radius in ((0, frames), (1, bins)):
        if radius <= 0:
            continue
        stack = [result]
        for shift in range(1, radius + 1):
            stack.append(np.roll(result, shift, axis=axis))
            stack.append(np.roll(result, -shift, axis=axis))
        result = np.maximum.reduce(stack)
    return result


def find_peaks(spec: np.ndarray, peaks_per_second: int = PEAKS_PER_SECOND) -> list[Peak]:
    """Разреженная карта пиков: локальные максимумы спектрограммы.

    Два требования делают карту устойчивой. Пик обязан быть максимумом в своей
    окрестности по времени и частоте — тогда он выживает после эквалайзера и сжатия.
    И на каждую секунду оставляется лишь несколько самых громких — иначе припев
    отдаёт тысячи пиков, а брейкдаун ни одного.
    """
    if spec.size == 0:
        return []

    # Логарифм уравнивает тихие и громкие места: иначе пики собирались бы только
    # в припевах, и по брейкдауну трек было бы не узнать.
    logspec = np.log1p(spec)
    band = logspec[:, MIN_BIN:MAX_BIN]
    if band.size == 0:
        return []

    local_max = _max_filter(band, PEAK_NEIGHBOURHOOD_FRAMES, PEAK_NEIGHBOURHOOD_BINS)
    # Порог отсекает локальные максимумы в тишине: там максимум это просто шум.
    floor = np.percentile(band, 70.0)
    candidates = (band >= local_max) & (band > floor)

    frame_idx, bin_idx = np.nonzero(candidates)
    if frame_idx.size == 0:
        return []
    strength = band[frame_idx, bin_idx]

    # Ограничение плотности идёт по секундным блокам, а не по всему треку, чтобы
    # громкая середина не выдавила тихое начало.
    frames_per_block = max(1, int(round(1.0 / FRAME_SEC)))
    block = frame_idx // frames_per_block

    peaks: list[Peak] = []
    order = np.lexsort((-strength, block))
    kept_in_block = 0
    current_block = -1
    for i in order:
        if block[i] != current_block:
            current_block = block[i]
            kept_in_block = 0
        if kept_in_block >= peaks_per_second:
            continue
        peaks.append(Peak(frame=int(frame_idx[i]), bin=int(bin_idx[i] + MIN_BIN)))
        kept_in_block += 1

    peaks.sort(key=lambda p: (p.frame, p.bin))
    return peaks


def pack_hash(bin_a: int, bin_b: int, delta: int) -> int:
    """Пакует пару пиков в одно целое: частота, частота, корзина расстояния."""
    a = min(bin_a, _MAX_FREQ)
    b = min(bin_b, _MAX_FREQ)
    d = min(delta // DELTA_BUCKET_FRAMES, _MAX_DELTA)
    return (a << (_FREQ_BITS + _DELTA_BITS)) | (b << _DELTA_BITS) | d


def hashes_from_peaks(peaks: list[Peak], fan_out: int = FAN_OUT) -> list[tuple[int, int]]:
    """Пары пиков в виде (хэш, кадр первого пика)."""
    result: list[tuple[int, int]] = []
    count = len(peaks)
    for i, anchor in enumerate(peaks):
        paired = 0
        for j in range(i + 1, count):
            other = peaks[j]
            delta = other.frame - anchor.frame
            if delta < MIN_DELTA_FRAMES:
                continue
            if delta > MAX_DELTA_FRAMES:
                break
            result.append((pack_hash(anchor.bin, other.bin, delta), anchor.frame))
            paired += 1
            if paired >= fan_out:
                break
    return result


def fingerprint(samples: np.ndarray) -> list[tuple[int, int]]:
    """Отпечаток куска звука: список пар (хэш, номер кадра).

    Звук должен быть на частоте SAMPLE_RATE.
    """
    return hashes_from_peaks(find_peaks(spectrogram(samples)))


def frames_to_seconds(frames: int) -> float:
    return frames * FRAME_SEC


def seconds_to_frames(seconds: float) -> int:
    return int(round(seconds / FRAME_SEC))


def vote(
    query: list[tuple[int, int]],
    lookup: dict[int, list[tuple[str, int]]],
    tempo_shift: float = 0.0,
) -> list[Match]:
    """Считает голоса и возвращает кандидатов, лучший первым.

    Для каждого совпавшего хэша смещение это разница между позицией в треке и
    позицией в запросе. У настоящего трека все совпадения дают одно и то же
    смещение, у случайных совпадений оно разное.
    """
    if not query:
        return []

    # Смещения квантуем: живой звук никогда не совпадает с записью кадр в кадр.
    tally: dict[tuple[str, int], int] = {}
    seen: dict[tuple[str, int], set[int]] = {}
    for hash_value, query_frame in query:
        for track_id, track_frame in lookup.get(hash_value, ()):
            offset = (track_frame - query_frame) // OFFSET_BUCKET_FRAMES
            key = (track_id, offset)
            tally[key] = tally.get(key, 0) + 1
            seen.setdefault(key, set()).add(hash_value)

    if not tally:
        return []

    # Лучший результат каждого трека, чтобы один трек не занял весь список
    # соседними смещениями.
    best_per_track: dict[str, tuple[int, int]] = {}
    for (track_id, offset), votes in tally.items():
        current = best_per_track.get(track_id)
        if current is None or votes > current[1]:
            best_per_track[track_id] = (offset, votes)

    ranked = sorted(best_per_track.items(), key=lambda kv: -kv[1][1])
    total = len(query)
    matches: list[Match] = []
    for i, (track_id, (offset, votes)) in enumerate(ranked):
        runner_up = ranked[i + 1][1][1] if i + 1 < len(ranked) else 0
        matches.append(
            Match(
                track_id=track_id,
                offset_sec=frames_to_seconds(offset * OFFSET_BUCKET_FRAMES),
                votes=votes,
                total_hashes=total,
                runner_up_votes=runner_up,
                tempo_shift=tempo_shift,
                distinct_hashes=len(seen.get((track_id, offset), ())),
            )
        )
    return matches


# Шаги перебора темпа при опознании. Диапазон покрывает питч-фейдер FLX4, шаг взят
# по замерам: при расхождении больше полутора процентов узнавание проваливается.
TEMPO_SHIFTS = (-6.0, -4.5, -3.0, -1.5, 0.0, 1.5, 3.0, 4.5, 6.0)


def identify(
    samples: np.ndarray,
    lookup: dict[int, list[tuple[str, int]]],
    shifts: tuple[float, ...] = TEMPO_SHIFTS,
) -> Match | None:
    """Опознаёт трек, перебирая возможные положения питч-фейдера.

    Варианты темпа считаются по запросу, а не кладутся в индекс. Запрос это десять
    секунд звука, и посчитать его девять раз дешевле, чем раздуть индекс коллекции
    в девять раз. Побочная выгода: сдвиг темпа победившего варианта сам говорит,
    насколько трек сейчас разогнан относительно записи.
    """
    best: Match | None = None
    for shift in shifts:
        scaled = resample_for_tempo(samples, shift) if shift else samples
        candidates = vote(fingerprint(scaled), lookup, tempo_shift=shift)
        if candidates and (best is None or candidates[0].votes > best.votes):
            best = candidates[0]
    return best


def resample_for_tempo(samples: np.ndarray, shift_percent: float) -> np.ndarray:
    """Растягивает сигнал во времени, имитируя сдвиг питч-фейдера.

    Нужно для индекса: диджей крутит темп, и запись перестаёт совпадать с оригиналом
    по расстояниям между пиками. Проще заранее положить в индекс несколько вариантов
    темпа, чем угадывать сдвиг вживую.
    """
    if abs(shift_percent) < 1e-6:
        return samples

    mono = to_mono(samples)
    factor = 1.0 + shift_percent / 100.0
    target = int(mono.size / factor)
    if target < WINDOW:
        return mono
    source = np.linspace(0, mono.size - 1, target)
    return np.interp(source, np.arange(mono.size), mono).astype(np.float32)
