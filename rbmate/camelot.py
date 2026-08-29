"""Колесо Камелота: разбор тональности и расстояния между тональностями.

Чистый модуль без зависимостей и побочных эффектов.

Зачем он нужен новичку. Камелот это способ пронумеровать тональности так, чтобы
соседние номера гарантированно звучали вместе. 9A и 10A сведутся, 9A и 4A —
почти наверняка нет. Диджейские программы показывают именно эти коды.

В master.db тональности лежат в одной колонке ScaleName сразу в двух видах:
классическом ("Em", "F#m", "Dbm", "Ab") и уже камелотовском ("9A", "10B").
Разбираем оба.
"""

from __future__ import annotations

from dataclasses import dataclass

WHEEL_SIZE = 12


@dataclass(frozen=True, order=True)
class CamelotKey:
    """Позиция на колесе Камелота: число 1..12 и буква A (минор) или B (мажор)."""

    number: int
    letter: str

    def __post_init__(self) -> None:
        if not 1 <= self.number <= WHEEL_SIZE:
            raise ValueError(f"Номер камелота должен быть 1..12, получено {self.number}")
        if self.letter not in ("A", "B"):
            raise ValueError(f"Буква камелота должна быть A или B, получено {self.letter!r}")

    def __str__(self) -> str:
        return f"{self.number}{self.letter}"

    @property
    def is_minor(self) -> bool:
        return self.letter == "A"

    def shift(self, steps: int) -> CamelotKey:
        """Сдвиг по колесу на `steps` позиций с сохранением буквы."""
        number = (self.number - 1 + steps) % WHEEL_SIZE + 1
        return CamelotKey(number, self.letter)

    def flip(self) -> CamelotKey:
        """Переход между минором и мажором на том же номере."""
        return CamelotKey(self.number, "B" if self.letter == "A" else "A")


# Классическая нотация -> камелот. Ключи нормализованы: без пробелов, тоника в
# верхнем регистре, "m" на конце означает минор.
_MINOR_ROOTS: dict[str, int] = {
    "AB": 1, "G#": 1,
    "EB": 2, "D#": 2,
    "BB": 3, "A#": 3,
    "F": 4,
    "C": 5,
    "G": 6,
    "D": 7,
    "A": 8,
    "E": 9,
    "B": 10, "CB": 10,
    "F#": 11, "GB": 11,
    "DB": 12, "C#": 12,
}

_MAJOR_ROOTS: dict[str, int] = {
    "B": 1, "CB": 1,
    "F#": 2, "GB": 2,
    "DB": 3, "C#": 3,
    "AB": 4, "G#": 4,
    "EB": 5, "D#": 5,
    "BB": 6, "A#": 6,
    "F": 7,
    "C": 8,
    "G": 9,
    "D": 10,
    "A": 11,
    "E": 12,
}

# Суффиксы, которыми в разных программах помечают лад. Порядок важен: длинные
# варианты проверяются раньше коротких, иначе "minor" схлопнется в "min".
_MINOR_SUFFIXES = ("MINOR", "MIN", "MOL", "M")
_MAJOR_SUFFIXES = ("MAJOR", "MAJ", "DUR")


def _normalize(raw: str) -> str:
    return raw.strip().replace(" ", "").replace("-", "").replace("_", "").upper()


def _parse_camelot_code(text: str) -> CamelotKey | None:
    """Разбирает уже готовые коды вида "9A", "10B", а также перевёрнутые "A9"."""
    if len(text) < 2:
        return None

    if text[-1] in ("A", "B") and text[:-1].isdigit():
        number, letter = int(text[:-1]), text[-1]
    elif text[0] in ("A", "B") and text[1:].isdigit():
        number, letter = int(text[1:]), text[0]
    else:
        return None

    if not 1 <= number <= WHEEL_SIZE:
        return None
    return CamelotKey(number, letter)


def _split_root_and_mode(text: str) -> tuple[str, bool] | None:
    """Делит "F#MIN" на ("F#", True). Возвращает (тоника, минор_ли) или None."""
    for suffix in _MAJOR_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)], False
    for suffix in _MINOR_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)], True
    # Суффикса нет вообще: голая тоника, по традиции это мажор.
    return text, False


def parse_key(raw: str | None) -> CamelotKey | None:
    """Разбирает тональность в любом встречающемся написании.

    Возвращает None на пустом, битом или нераспознанном входе. Не бросает исключений:
    в коллекции хватает мусорных значений, и падать из-за них нельзя.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        return None

    text = _normalize(raw)
    if not text:
        return None

    code = _parse_camelot_code(text)
    if code is not None:
        return code

    parts = _split_root_and_mode(text)
    if parts is None:
        return None
    root, is_minor = parts

    table = _MINOR_ROOTS if is_minor else _MAJOR_ROOTS
    number = table.get(root)
    if number is None:
        return None
    return CamelotKey(number, "A" if is_minor else "B")


def wheel_distance(a: CamelotKey, b: CamelotKey) -> int:
    """Кратчайшее расстояние между номерами по кругу, 0..6."""
    raw = abs(a.number - b.number)
    return min(raw, WHEEL_SIZE - raw)


def describe_relation(a: CamelotKey, b: CamelotKey) -> str:
    """Человеческое описание перехода из тональности `a` в `b`."""
    if a == b:
        return "та же тональность"
    if a.number == b.number:
        return "смена лада, минор и мажор одного номера"

    distance = wheel_distance(a, b)
    same_letter = a.letter == b.letter
    if same_letter and distance == 1:
        return "соседняя тональность"
    if same_letter and b == a.shift(7):
        return "энергетический скачок на +7"
    if same_letter and distance == 2:
        return "через одну по колесу"
    return "далёкая тональность"
