"""Чтение файлов анализа rekordbox (ANLZ0000.DAT и .EXT).

rekordbox уже посчитал для каждого трека сетку битов, разметку фраз и кривую
энергии — всё это лежит рядом с базой в share/PIONEER/USBANLZ. Нам остаётся это
прочитать, а не пересчитывать заново.

Почему свой ридер, а не `pyrekordbox.anlz`. Тот разбирает файл целиком и падает,
если хоть один тег не совпал с ожидаемой структурой: на коллекции пользователя так
теряется тег PQT2 у 16 треков, а вместе с ним и нужные нам PSSI с PWV5 из того же
файла. Здесь теги разбираются поодиночке, незнакомые и битые пропускаются.

Формат контейнера. Заголовок `PMAI`, дальше подряд теги, у каждого четыре байта
имени, длина заголовка и полная длина. Все числа big-endian.

Ссылка на разбор формата: https://djl-analysis.deepsymmetry.org/rekordbox-export-analysis/anlz.html
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

FILE_MAGIC = b"PMAI"

# Тип фразы зависит от «настроения» трека, которое rekordbox выбирает сам.
# Внутри одного mood номера означают разное, поэтому таблица двумерная.
MOOD_HIGH, MOOD_MID, MOOD_LOW = 1, 2, 3

INTRO, VERSE, BUILD, BREAKDOWN, CHORUS, BRIDGE, OUTRO = (
    "intro", "verse", "build", "breakdown", "chorus", "bridge", "outro",
)

_PHRASE_KINDS: dict[int, dict[int, str]] = {
    MOOD_HIGH: {1: INTRO, 2: BUILD, 3: BREAKDOWN, 5: CHORUS, 6: OUTRO},
    MOOD_MID: {
        1: INTRO, 2: VERSE, 3: VERSE, 4: VERSE, 5: VERSE, 6: VERSE, 7: VERSE,
        8: BRIDGE, 9: CHORUS, 10: OUTRO,
    },
    MOOD_LOW: {1: INTRO, 2: VERSE, 3: VERSE, 4: BRIDGE, 5: CHORUS, 6: OUTRO},
}

PHRASE_NAMES_RU: dict[str, str] = {
    INTRO: "интро",
    VERSE: "куплет",
    BUILD: "подъём",
    BREAKDOWN: "спад",
    CHORUS: "припев",
    BRIDGE: "бридж",
    OUTRO: "аутро",
}


class AnlzError(Exception):
    """Файл анализа не удалось прочитать."""


@dataclass(frozen=True)
class Beat:
    """Один бит сетки. `number` идёт по кругу 1..4, единица это доля такта."""

    number: int
    tempo: float  # BPM в этой точке
    time_sec: float


@dataclass(frozen=True)
class Phrase:
    """Фраза из разметки rekordbox."""

    index: int
    kind: str
    start_beat: int

    @property
    def name_ru(self) -> str:
        return PHRASE_NAMES_RU.get(self.kind, self.kind)


@dataclass
class AnlzData:
    """Всё, что удалось вытащить из пары файлов анализа одного трека."""

    beats: list[Beat] = field(default_factory=list)
    phrases: list[Phrase] = field(default_factory=list)
    end_beat: int = 0
    mood: int = 0
    # Кривая энергии: высота волны 0..1 и три полосы (низ, середина, верх), 0..1.
    energy: list[float] = field(default_factory=list)
    bands: list[tuple[float, float, float]] = field(default_factory=list)
    energy_rate_hz: float = 150.0

    @property
    def has_beats(self) -> bool:
        return len(self.beats) > 1

    @property
    def has_phrases(self) -> bool:
        return bool(self.phrases)

    @property
    def has_energy(self) -> bool:
        return bool(self.energy)

    def beat_time(self, beat_number: int) -> float | None:
        """Время в секундах для бита с номером `beat_number`, считая от единицы."""
        if not 1 <= beat_number <= len(self.beats):
            return None
        return self.beats[beat_number - 1].time_sec


def iter_tags(data: bytes) -> list[tuple[str, bytes]]:
    """Разбивает файл ANLZ на теги, не разбирая их содержимое.

    Возвращает пары (имя тега, полные байты тега вместе с заголовком).
    """
    if len(data) < 12 or data[:4] != FILE_MAGIC:
        raise AnlzError("Файл не похож на ANLZ: нет заголовка PMAI")

    len_header, len_file = struct.unpack_from(">II", data, 4)
    end = min(len_file, len(data))

    tags: list[tuple[str, bytes]] = []
    offset = len_header
    while offset + 12 <= end:
        name = data[offset : offset + 4].decode("ascii", errors="replace")
        _, len_tag = struct.unpack_from(">II", data, offset + 4)
        if len_tag < 12 or offset + len_tag > end:
            # Длина не бьётся — дальше идти небезопасно, отдаём что успели.
            logger.debug("Тег %s в ANLZ имеет некорректную длину %d", name, len_tag)
            break
        tags.append((name, data[offset : offset + len_tag]))
        offset += len_tag
    return tags


def parse_pqtz(tag: bytes) -> list[Beat]:
    """Сетка битов: номер доли, темп и время каждого бита."""
    if len(tag) < 24:
        return []
    (count,) = struct.unpack_from(">I", tag, 20)
    beats: list[Beat] = []
    offset = 24
    for _ in range(count):
        if offset + 8 > len(tag):
            break
        number, tempo, time_ms = struct.unpack_from(">HHI", tag, offset)
        beats.append(Beat(number=number, tempo=tempo / 100.0, time_sec=time_ms / 1000.0))
        offset += 8
    return beats


def parse_pssi(tag: bytes) -> tuple[list[Phrase], int, int]:
    """Разметка фраз. Возвращает (фразы, последний бит трека, mood)."""
    if len(tag) < 32:
        return [], 0, 0
    entry_size, count, mood = struct.unpack_from(">IHH", tag, 12)
    (end_beat,) = struct.unpack_from(">H", tag, 26)
    if entry_size != 24:
        logger.debug("Неожиданный размер записи PSSI: %d", entry_size)
        return [], end_beat, mood

    table = _PHRASE_KINDS.get(mood, {})
    phrases: list[Phrase] = []
    offset = 32
    for _ in range(count):
        if offset + entry_size > len(tag):
            break
        index, beat, kind = struct.unpack_from(">HHH", tag, offset)
        phrases.append(Phrase(index=index, kind=table.get(kind, VERSE), start_beat=beat))
        offset += entry_size

    phrases.sort(key=lambda p: p.start_beat)
    return phrases, end_beat, mood


def parse_pwv5(tag: bytes) -> tuple[list[float], list[tuple[float, float, float]]]:
    """Цветная детальная волна: громкость и разбиение на три полосы.

    Каждый отсчёт упакован в два байта: три бита на красный (низ), три на зелёный
    (середина), три на синий (верх) и пять бит на высоту волны.
    """
    if len(tag) < 24:
        return [], []
    entry_bytes, count = struct.unpack_from(">II", tag, 12)
    if entry_bytes != 2:
        logger.debug("Неожиданный размер записи PWV5: %d", entry_bytes)
        return [], []

    heights: list[float] = []
    bands: list[tuple[float, float, float]] = []
    offset = 24
    for _ in range(count):
        if offset + 2 > len(tag):
            break
        (word,) = struct.unpack_from(">H", tag, offset)
        red = (word >> 13) & 0x07
        green = (word >> 10) & 0x07
        blue = (word >> 7) & 0x07
        height = (word >> 2) & 0x1F
        heights.append(height / 31.0)
        bands.append((red / 7.0, green / 7.0, blue / 7.0))
        offset += 2
    return heights, bands


def read_analysis(dat_path: Path) -> AnlzData:
    """Читает пару файлов анализа трека: .DAT и лежащий рядом .EXT.

    Битые и незнакомые теги пропускаются, поэтому частично повреждённый файл всё
    равно отдаёт то, что в нём читается.
    """
    result = AnlzData()

    for path in (dat_path, dat_path.with_suffix(".EXT")):
        if not path.is_file():
            continue
        try:
            tags = iter_tags(path.read_bytes())
        except (AnlzError, OSError) as exc:
            logger.debug("Не читается %s: %s", path, exc)
            continue

        for name, blob in tags:
            try:
                if name == "PQTZ" and not result.beats:
                    result.beats = parse_pqtz(blob)
                elif name == "PSSI" and not result.phrases:
                    result.phrases, result.end_beat, result.mood = parse_pssi(blob)
                elif name == "PWV5" and not result.energy:
                    result.energy, result.bands = parse_pwv5(blob)
            except (struct.error, ValueError) as exc:
                logger.debug("Тег %s в %s не разобран: %s", name, path.name, exc)

    return result


def analysis_path(share_dir: Path, analysis_data_path: str) -> Path | None:
    """Превращает AnalysisDataPath из базы в путь на диске.

    В базе путь хранится в виде /PIONEER/USBANLZ/xxx/yyy/ANLZ0000.DAT относительно
    каталога share.
    """
    relative = (analysis_data_path or "").strip().lstrip("/\\")
    if not relative:
        return None
    path = share_dir / relative
    return path if path.is_file() else None
