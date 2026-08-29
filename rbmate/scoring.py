"""Скоринг совместимости двух треков.

Чистый модуль: на вход два трека, на выход число 0..1 и список причин на русском.
Никаких обращений к базе, файлам и времени — всё передаётся аргументами.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .camelot import CamelotKey, describe_relation, parse_key, wheel_distance

# Расхождение темпа, которое ещё вытягивается питч-фейдером FLX4.
PITCH_RANGE_PERCENT = 6.0

# Пороги доли вокала выставлены по реальному распределению коллекции, а не на глаз.
# На 349 треках медиана доли в интро 0.33, в хвосте 0.22. При пороге 0.5 вердикт
# «каша» не срабатывал бы почти никогда: под него попадает 0.2 процента пар.
VOCAL_CLASH = 0.35  # примерно 5 процентов пар, реально опасные переходы
VOCAL_OVERLAP = 0.25  # около трети пар, повод не тянуть наложение

DEFAULT_WEIGHTS: dict[str, float] = {
    # Темп весит меньше тональности не по недосмотру. Коллекция сбита в диапазоне
    # 120-128 BPM, и почти у всех кандидатов расхождение укладывается в один
    # процент, то есть балл за темп у них одинаковый и ничего не различает.
    # Вокал, наоборот, различает сильно и слышен сразу.
    "bpm": 0.30,
    "key": 0.30,
    "energy": 0.15,
    "vocal": 0.10,
    "fresh": 0.10,
    "rating": 0.05,
}


@dataclass
class Track:
    """Минимальное представление трека для скоринга."""

    track_id: str
    title: str
    artist: str = ""
    bpm: float | None = None
    key_raw: str | None = None
    genre: str = ""
    rating: int = 0
    play_count: int = 0
    duration_sec: int = 0
    # Папка на диске, в которой лежит файл. Не для балла, а для отбора: диджей
    # раскладывает музыку по папкам осмысленно и хочет сводить внутри выбранных.
    folder: str = ""

    # Признаки из разбора структуры. None означает «трек ещё не разобран»,
    # и тогда соответствующая составляющая балла просто не участвует.
    energy_intro: float | None = None
    energy_outro: float | None = None
    bass_intro: float | None = None
    bass_outro: float | None = None
    vocal_intro: float | None = None
    vocal_outro: float | None = None

    @property
    def camelot(self) -> CamelotKey | None:
        return parse_key(self.key_raw)

    @property
    def label(self) -> str:
        return f"{self.artist} — {self.title}" if self.artist else self.title


@dataclass
class Component:
    """Одна составляющая итогового балла."""

    name: str
    value: float
    reason: str
    available: bool = True


@dataclass
class MatchResult:
    score: float
    components: list[Component] = field(default_factory=list)
    bpm_delta_percent: float | None = None
    mix_hint: str = ""

    @property
    def reasons(self) -> list[str]:
        return [c.reason for c in self.components if c.reason]

    @property
    def explanation(self) -> str:
        return ", ".join(self.reasons)


def bpm_delta_percent(bpm_a: float, bpm_b: float) -> float:
    """Расхождение темпа в процентах от текущего трека. Может быть отрицательным."""
    if bpm_a <= 0:
        raise ValueError("BPM текущего трека должен быть больше нуля")
    return (bpm_b - bpm_a) / bpm_a * 100.0


def score_bpm(bpm_a: float | None, bpm_b: float | None) -> Component:
    if not bpm_a or not bpm_b or bpm_a <= 0 or bpm_b <= 0:
        return Component("bpm", 0.0, "темп неизвестен", available=False)

    signed = bpm_delta_percent(bpm_a, bpm_b)
    d = abs(signed)
    direction = "быстрее" if signed > 0 else "медленнее"

    if d <= 1.0:
        return Component("bpm", 1.00, f"темп совпадает ({signed:+.1f}%)")
    if d <= 3.0:
        return Component("bpm", 0.85, f"на {d:.1f}% {direction}, питч почти не трогаешь")
    if d <= PITCH_RANGE_PERCENT:
        return Component("bpm", 0.60, f"на {d:.1f}% {direction}, подтяни питч-фейдером")

    # Половинный и двойной темп: 140 и 70 сводятся, если считать доли вдвое.
    for factor, wording in ((2.0, "вдвое медленнее"), (0.5, "вдвое быстрее")):
        if abs(bpm_delta_percent(bpm_a, bpm_b * factor)) <= PITCH_RANGE_PERCENT:
            return Component("bpm", 0.50, f"{wording} по счёту, но ритмически совпадает")

    return Component("bpm", 0.00, f"темп далеко, {d:.0f}% разницы")


def score_key(key_a: CamelotKey | None, key_b: CamelotKey | None) -> Component:
    if key_a is None or key_b is None:
        return Component("key", 0.30, "тональность неизвестна")

    relation = describe_relation(key_a, key_b)
    pair = f"{key_a} → {key_b}"

    if key_a == key_b:
        return Component("key", 1.00, f"та же тональность ({pair})")
    if key_a.letter == key_b.letter and wheel_distance(key_a, key_b) == 1:
        return Component("key", 0.90, f"соседняя тональность ({pair})")
    if key_a.number == key_b.number:
        return Component("key", 0.85, f"минор и мажор одного номера ({pair})")
    if key_a.letter == key_b.letter and key_b == key_a.shift(7):
        return Component("key", 0.60, f"скачок на +7, поднимает энергию ({pair})")
    if key_a.letter == key_b.letter and wheel_distance(key_a, key_b) == 2:
        return Component("key", 0.50, f"через одну по колесу ({pair})")
    return Component("key", 0.10, f"{relation} ({pair})")


def score_freshness(play_count: int, max_play_count: int) -> Component:
    """Чем реже трек играли, тем выше балл. Смысл — вытаскивать забытое."""
    if max_play_count <= 0:
        return Component("fresh", 0.0, "", available=False)
    value = 1.0 - min(play_count, max_play_count) / max_play_count
    if play_count == 0:
        return Component("fresh", 1.0, "ни разу не играл")
    return Component("fresh", value, f"играл {play_count} раз")


def score_energy(outro_energy: float | None, intro_energy: float | None) -> Component:
    """Сравнивает громкость аутро текущего трека и интро следующего.

    Резкое падение энергии на переходе слышно сильнее, чем подъём: танцпол
    останавливается. Поэтому спад штрафуется жёстче, чем такой же по величине рост.
    """
    if outro_energy is None or intro_energy is None:
        return Component("energy", 0.0, "", available=False)

    delta = intro_energy - outro_energy
    size = abs(delta)

    if size <= 0.05:
        return Component("energy", 1.00, "энергия совпадает")
    if size <= 0.12:
        wording = "чуть плотнее" if delta > 0 else "чуть спокойнее"
        return Component("energy", 0.85, f"{wording} по энергии")
    if delta > 0:
        value = 0.70 if size <= 0.22 else 0.45
        return Component("energy", value, "заметно энергичнее, поднимет танцпол")
    value = 0.45 if size <= 0.22 else 0.20
    return Component("energy", value, "заметно тише, танцпол может сесть")


def score_vocals(outro_vocal: float | None, intro_vocal: float | None) -> Component:
    """Штрафует наложение двух вокалов — самую слышную ошибку новичка.

    Два голоса в разных тональностях и с разным ритмом фраз никогда не звучат
    вместе, даже если темп и тональность идеальны.
    """
    if outro_vocal is None or intro_vocal is None:
        return Component("vocal", 0.0, "", available=False)

    both = min(outro_vocal, intro_vocal)
    if both >= VOCAL_CLASH:
        return Component("vocal", 0.10, "вокал на вокал, будет каша")
    if both >= VOCAL_OVERLAP:
        return Component("vocal", 0.50, "вокалы частично пересекаются")
    return Component("vocal", 1.00, "вокалы не мешают друг другу")


def score_rating(rating: int, max_rating: int = 5) -> Component:
    if rating <= 0:
        return Component("rating", 0.0, "", available=False)
    value = min(rating, max_rating) / max_rating
    return Component("rating", value, f"{rating} из {max_rating} звёзд")


def mix_hint(bpm_component: Component, key_component: Component) -> str:
    """Короткая подсказка новичку, что физически сделать с контроллером."""
    if not bpm_component.available:
        return "трек не проанализирован, сначала прогони его через Analyze в rekordbox"
    if bpm_component.value >= 1.00 and key_component.value >= 0.85:
        return "можно сводить длинно, накладывай целую фразу"
    if bpm_component.value >= 0.85:
        return "выставь питч в ноль, поправь на слух, сводить безопасно"
    if bpm_component.value >= 0.60:
        return "подведи питчем, следи за фазой по джог-колесу"
    if bpm_component.value >= 0.50:
        return "сведение на удвоенном счёте, для новичка сложно"
    return "быстрым сведением не возьмёшь, только через эффект или паузу"


def _normalized_weights(weights: dict[str, float], components: list[Component]) -> dict[str, float]:
    """Отбрасывает веса компонентов без данных и раздаёт их вес остальным.

    Это принципиальный момент. В свежей коллекции rekordbox счётчик проигрываний и
    рейтинги пустые, и без нормализации 25 процентов итогового балла превращались бы
    в константу, одинаковую для всех кандидатов, — то есть в шум.
    """
    usable = {c.name for c in components if c.available}
    active = {k: v for k, v in weights.items() if k in usable and v > 0}
    total = sum(active.values())
    if total <= 0:
        return {}
    return {k: v / total for k, v in active.items()}


def score_pair(
    current: Track,
    candidate: Track,
    weights: dict[str, float] | None = None,
    max_play_count: int = 0,
    energy_boost: bool = False,
) -> MatchResult:
    """Считает совместимость перехода `current` -> `candidate`.

    `energy_boost` сдвигает предпочтения в сторону роста темпа и скачка на +7 по
    колесу: это классический приём, когда надо поднять танцпол.
    """
    weights = dict(weights or DEFAULT_WEIGHTS)

    bpm_c = score_bpm(current.bpm, candidate.bpm)
    key_a, key_b = current.camelot, candidate.camelot
    key_c = score_key(key_a, key_b)
    energy_c = score_energy(current.energy_outro, candidate.energy_intro)
    vocal_c = score_vocals(current.vocal_outro, candidate.vocal_intro)
    fresh_c = score_freshness(candidate.play_count, max_play_count)
    rating_c = score_rating(candidate.rating)

    components = [bpm_c, key_c, energy_c, vocal_c, fresh_c, rating_c]

    if energy_boost:
        if current.bpm and candidate.bpm and candidate.bpm > current.bpm:
            bpm_c.value = min(1.0, bpm_c.value + 0.10)
            bpm_c.reason += ", темп растёт"
        if key_a is not None and key_b is not None and key_b == key_a.shift(7):
            key_c.value = min(1.0, key_c.value + 0.30)
            key_c.reason += ", это и есть подъём энергии"

    active = _normalized_weights(weights, components)
    score = sum(active.get(c.name, 0.0) * c.value for c in components)

    delta = None
    if current.bpm and candidate.bpm and current.bpm > 0:
        delta = bpm_delta_percent(current.bpm, candidate.bpm)

    return MatchResult(
        score=round(score, 4),
        components=[c for c in components if c.available and c.reason],
        bpm_delta_percent=delta,
        mix_hint=mix_hint(bpm_c, key_c),
    )


def rank_candidates(
    current: Track,
    candidates: list[Track],
    weights: dict[str, float] | None = None,
    energy_boost: bool = False,
    limit: int | None = None,
) -> list[tuple[Track, MatchResult]]:
    """Сортирует кандидатов по убыванию совместимости, исключая сам текущий трек."""
    pool = [t for t in candidates if t.track_id != current.track_id]
    max_plays = max((t.play_count for t in pool), default=0)

    scored = [
        (track, score_pair(current, track, weights, max_plays, energy_boost)) for track in pool
    ]
    def tiebreak(result: MatchResult) -> float:
        """При равных баллах решает темп.

        В обычном режиме вперёд идёт трек с ближайшим темпом: его проще свести.
        В режиме подъёма энергии — наоборот, самый быстрый из равных.
        """
        delta = result.bpm_delta_percent
        if delta is None:
            return 999.0
        return -delta if energy_boost else abs(delta)

    # Имя в конце — чтобы порядок был воспроизводимым от запуска к запуску.
    scored.sort(key=lambda pair: (-pair[1].score, tiebreak(pair[1]), pair[0].label.lower()))
    return scored[:limit] if limit else scored
