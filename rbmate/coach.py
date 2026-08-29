"""Разбор сессии: что пошло не так и почему.

Чистый модуль. На вход журнал событий, треки и их структура, на выход — список
переходов с разбором каждого.

Главный приём здесь такой. Опознание идёт раз в несколько секунд, и по одним только
отметкам времени нельзя судить о попадании в долю: погрешность была бы больше такта.
Но каждое событие несёт ещё и позицию внутри трека, а она известна с точностью до
десятых долей секунды. Зная позицию и время, когда её измерили, легко посчитать,
когда дека стартовала: это время минус позиция, поделённая на скорость деки. Медиана
по всем событиям трека убирает разброс.

Дальше всё считается уже от этой точки. Сетка битов трека переносится в время
сессии, и разъезд даунбитов двух дек становится измеримым.
"""

from __future__ import annotations

import statistics as st
from dataclasses import dataclass, field
from typing import Any

from .analysis import BEATS_PER_BAR, TrackAnalysis
from .scoring import Track

# Пороги разбора. Взяты из практики сведения, а не из замеров: замерять пока не на
# чем, живых сессий у пользователя ещё не было. Это честные ориентиры, а не истина.
#
# Восьмая доли — примерно 60 мс на 125 BPM. Меньше человек не слышит как «плывёт».
BEAT_OFFSET_OK = 0.125
BEAT_OFFSET_WARN = 0.35
# Расхождение темпа, при котором биты разъезжаются на слышимую величину за фразу.
TEMPO_DRIFT_OK = 0.15
TEMPO_DRIFT_WARN = 0.5
# Насколько далеко от границы фразы допустимо начинать.
PHRASE_OFFSET_OK_BARS = 0.5
PHRASE_OFFSET_WARN_BARS = 2.0
# Доля вокала, выше которой два голоса начинают мешать (та же шкала, что в скоринге).
VOCAL_CLASH = 0.35
BASS_CLASH = 0.45

SEVERITY_ORDER = {"ok": 0, "warn": 1, "bad": 2}


@dataclass
class Issue:
    kind: str
    severity: str
    text: str
    advice: str = ""

    @property
    def bad(self) -> bool:
        return self.severity == "bad"


@dataclass
class Deck:
    """Один трек в сессии, привязанный ко времени сессии."""

    track_id: str
    start_sec: float  # когда playhead был на нуле, во времени сессии
    rate: float  # во сколько раз дека быстрее оригинала
    first_heard: float
    last_heard: float
    events: int = 0

    @property
    def audible_sec(self) -> float:
        return max(0.0, self.last_heard - self.first_heard)

    def session_to_track(self, session_sec: float) -> float:
        return (session_sec - self.start_sec) * self.rate

    def track_to_session(self, track_sec: float) -> float:
        return self.start_sec + track_sec / self.rate


@dataclass
class Transition:
    """Один переход между треками со всем, что о нём удалось узнать."""

    at_sec: float
    from_deck: Deck
    to_deck: Deck
    overlap_sec: float
    beat_offset: float | None = None  # в долях, 0 — идеально
    tempo_gap_percent: float | None = None
    phrase_offset_bars: float | None = None
    issues: list[Issue] = field(default_factory=list)

    @property
    def severity(self) -> str:
        if not self.issues:
            return "ok"
        return max((i.severity for i in self.issues), key=lambda s: SEVERITY_ORDER[s])

    @property
    def score(self) -> float:
        """Оценка перехода 0..1. Каждая ошибка отнимает свою долю."""
        penalty = sum({"ok": 0.0, "warn": 0.15, "bad": 0.35}[i.severity] for i in self.issues)
        return max(0.0, 1.0 - penalty)


@dataclass
class SessionReport:
    session_id: int
    length_sec: float = 0.0
    decks: list[Deck] = field(default_factory=list)
    transitions: list[Transition] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def score(self) -> float:
        if not self.transitions:
            return 0.0
        return sum(t.score for t in self.transitions) / len(self.transitions)

    def issues_by_kind(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for transition in self.transitions:
            for issue in transition.issues:
                if issue.severity != "ok":
                    counts[issue.kind] = counts.get(issue.kind, 0) + 1
        return counts


def build_decks(events: list[dict[str, Any]]) -> list[Deck]:
    """Восстанавливает по журналу, когда какая дека стартовала.

    Событий на трек обычно много, и каждое даёт свою оценку старта. Берём медиану:
    один промах распознавания не должен сдвинуть всю разметку.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        grouped.setdefault(str(event["rekordbox_id"]), []).append(event)

    decks: list[Deck] = []
    for track_id, items in grouped.items():
        starts: list[float] = []
        rates: list[float] = []
        for item in items:
            shift = float(item.get("tempo_shift") or 0.0)
            rate = 1.0 / (1.0 + shift / 100.0)
            rates.append(rate)
            at = float(item["at_sec"])
            position = float(item["position_sec"])
            starts.append(at - position / rate)

        times = [float(i["at_sec"]) for i in items]
        decks.append(
            Deck(
                track_id=track_id,
                start_sec=st.median(starts),
                rate=st.median(rates),
                first_heard=min(times),
                last_heard=max(times),
                events=len(items),
            )
        )

    decks.sort(key=lambda d: d.first_heard)
    return decks


def _downbeat_phase(deck: Deck, analysis: TrackAnalysis, session_sec: float) -> float | None:
    """Где находится дека внутри такта в заданный момент: 0..1 доли такта."""
    if analysis.bar_sec <= 0:
        return None
    track_sec = deck.session_to_track(session_sec)
    bars = (track_sec - analysis.first_downbeat_sec) / analysis.bar_sec
    return bars - int(bars) if bars >= 0 else (bars % 1.0)


def beat_offset_between(
    first: Deck, first_analysis: TrackAnalysis,
    second: Deck, second_analysis: TrackAnalysis,
    session_sec: float,
) -> float | None:
    """Разъезд даунбитов двух дек, в долях. Ноль — сетки совпадают."""
    a = _downbeat_phase(first, first_analysis, session_sec)
    b = _downbeat_phase(second, second_analysis, session_sec)
    if a is None or b is None:
        return None
    difference = abs(a - b)
    # Такт замкнут: расхождение на 0.9 такта это на самом деле 0.1 в другую сторону.
    difference = min(difference, 1.0 - difference)
    return difference * BEATS_PER_BAR


def phrase_offset_bars(
    deck: Deck, analysis: TrackAnalysis, session_sec: float
) -> float | None:
    """Насколько далеко момент от ближайшей границы фразы, в тактах."""
    if analysis.bar_sec <= 0 or not analysis.sections:
        return None
    track_sec = deck.session_to_track(session_sec)
    nearest = min(abs(track_sec - s.start_sec) for s in analysis.sections)
    return nearest / analysis.bar_sec


def _curve_at(analysis: TrackAnalysis, curve: list[float], track_sec: float) -> float:
    if not curve or analysis.bar_sec <= 0:
        return 0.0
    bar = int((track_sec - analysis.first_downbeat_sec) / analysis.bar_sec)
    if bar < 0 or bar >= len(curve):
        return 0.0
    return curve[bar]


def analyse_transition(
    from_deck: Deck,
    to_deck: Deck,
    tracks: dict[str, Track],
    analyses: dict[str, TrackAnalysis],
) -> Transition:
    """Разбирает один переход и собирает список замечаний.

    Момент перехода берётся из `start_sec` входящей деки, а не из того, когда её
    впервые опознали. Опознание требует, чтобы трек зазвучал в полный голос, и
    запаздывает на всё время наложения — на замерах это оказалось двадцать секунд.
    А `start_sec` вычислен из позиции внутри трека и точен до долей секунды.
    """
    at = to_deck.start_sec
    overlap = max(0.0, from_deck.last_heard - at)
    transition = Transition(
        at_sec=at, from_deck=from_deck, to_deck=to_deck, overlap_sec=overlap
    )

    from_analysis = analyses.get(from_deck.track_id)
    to_analysis = analyses.get(to_deck.track_id)
    from_track = tracks.get(from_deck.track_id)
    to_track = tracks.get(to_deck.track_id)

    # --- совпал ли темп ---
    if from_track and to_track and from_track.bpm and to_track.bpm:
        bpm_a = from_track.bpm * from_deck.rate
        bpm_b = to_track.bpm * to_deck.rate
        gap = abs(bpm_b - bpm_a) / bpm_a * 100.0
        transition.tempo_gap_percent = gap
        drift_beats = overlap * abs(bpm_b - bpm_a) / 60.0
        if gap <= TEMPO_DRIFT_OK:
            transition.issues.append(
                Issue("tempo", "ok", f"темп сошёлся, расхождение {gap:.2f}%")
            )
        elif gap <= TEMPO_DRIFT_WARN:
            transition.issues.append(
                Issue(
                    "tempo", "warn",
                    f"темп разошёлся на {gap:.2f}% — за наложение уехало "
                    f"{drift_beats:.1f} доли",
                    "Подровняй питчем и проверь по джог-колесу.",
                )
            )
        else:
            transition.issues.append(
                Issue(
                    "tempo", "bad",
                    f"темп разошёлся на {gap:.2f}% — за наложение уехало "
                    f"{drift_beats:.1f} доли, это слышно",
                    "Сначала выставь темп, потом уже открывай фейдер.",
                )
            )

    # --- попал ли в долю ---
    if from_analysis and to_analysis:
        offset = beat_offset_between(from_deck, from_analysis, to_deck, to_analysis, at)
        transition.beat_offset = offset
        if offset is not None:
            if offset <= BEAT_OFFSET_OK:
                transition.issues.append(
                    Issue("beat", "ok", f"даунбиты совпали, расхождение {offset:.2f} доли")
                )
            elif offset <= BEAT_OFFSET_WARN:
                transition.issues.append(
                    Issue(
                        "beat", "warn",
                        f"даунбиты разъехались на {offset:.2f} доли",
                        "Подтолкни джог-колесом в сторону отставшей деки.",
                    )
                )
            else:
                transition.issues.append(
                    Issue(
                        "beat", "bad",
                        f"даунбиты разъехались на {offset:.2f} доли — это уже каша",
                        "Запускай входящий трек ровно на сильную долю уходящего.",
                    )
                )

    # --- на границе ли фразы ---
    if from_analysis:
        bars = phrase_offset_bars(from_deck, from_analysis, at)
        transition.phrase_offset_bars = bars
        if bars is not None:
            if bars <= PHRASE_OFFSET_OK_BARS:
                transition.issues.append(Issue("phrase", "ok", "вошёл на границе фразы"))
            elif bars <= PHRASE_OFFSET_WARN_BARS:
                transition.issues.append(
                    Issue(
                        "phrase", "warn",
                        f"до границы фразы было {bars:.1f} такта",
                        "Дождись начала фразы — это слышно даже неподготовленным ухом.",
                    )
                )
            else:
                transition.issues.append(
                    Issue(
                        "phrase", "bad",
                        f"вошёл посреди фразы, до её начала {bars:.1f} такта",
                        "Считай такты восьмёрками и заходи на счёт «раз».",
                    )
                )

    # --- не наложились ли вокалы и низы ---
    if from_analysis and to_analysis and overlap > 0:
        middle = at + overlap / 2
        from_sec = from_deck.session_to_track(middle)
        to_sec = to_deck.session_to_track(middle)

        vocal_a = _curve_at(from_analysis, from_analysis.vocal_curve, from_sec)
        vocal_b = _curve_at(to_analysis, to_analysis.vocal_curve, to_sec)
        if from_analysis.vocal_curve and to_analysis.vocal_curve:
            if min(vocal_a, vocal_b) >= VOCAL_CLASH:
                transition.issues.append(
                    Issue(
                        "vocal", "bad",
                        "в наложении звучали два вокала сразу",
                        "Своди на инструментальном куске или сократи наложение.",
                    )
                )
            else:
                transition.issues.append(Issue("vocal", "ok", "вокалы не наложились"))

        bass_a = _curve_at(
            from_analysis, [b[0] for b in from_analysis.band_curve], from_sec
        )
        bass_b = _curve_at(to_analysis, [b[0] for b in to_analysis.band_curve], to_sec)
        if from_analysis.band_curve and to_analysis.band_curve:
            if min(bass_a, bass_b) >= BASS_CLASH:
                transition.issues.append(
                    Issue(
                        "bass", "warn",
                        "оба трека держали низ всё наложение",
                        "Убирай низ на уходящей деке, как вступит бочка входящего.",
                    )
                )
            else:
                transition.issues.append(Issue("bass", "ok", "низы не конфликтовали"))

    return transition


# Что делать с каждой из ошибок. Счётчик «темп разъезжался: 3 раза» сам по себе
# не помогает: он называет болезнь, но не лечение. Здесь — лечение.
DRILLS: dict[str, tuple[str, str]] = {
    "tempo": (
        "Темп разъезжается",
        "Выставляй темп до того, как открыть фейдер: заведи трек в наушниках, "
        "подгони питчем и только потом выводи. Если приходится ловить темп уже в "
        "миксе, значит фейдер открыт слишком рано.",
    ),
    "beat": (
        "Не попадаешь в долю",
        "Запускай входящий ровно на сильную долю уходящего — по счёту «раз». "
        "Потренируйся вхолостую: считай вслух восьмёрками и жми старт на счёт "
        "«раз», пока не начнёт получаться без раздумий.",
    ),
    "phrase": (
        "Заходишь не на границе фразы",
        "Танцевальный трек устроен восьмёрками тактов, и слух этого ждёт. Считай "
        "такты с начала трека и заходи туда, где начинается новая фраза — обычно "
        "это слышно по смене барабанов.",
    ),
    "vocal": (
        "Накладываешь вокал на вокал",
        "Два голоса одновременно не звучат никогда, даже при идеальных темпе и "
        "тональности. Своди на инструментальном куске или укорачивай наложение.",
    ),
    "bass": (
        "Не убираешь низ",
        "Две бочки вместе дают кашу и съедают громкость. Как только у входящего "
        "вступает бочка — сразу снимай низ на уходящей деке.",
    ),
}


def drill_for(kind: str, times: int) -> dict[str, str | int]:
    """Название ошибки, сколько раз случилась и что с ней делать."""
    title, advice = DRILLS.get(kind, (kind, ""))
    return {"kind": kind, "title": title, "advice": advice, "times": times}


def analyse_session(
    session_id: int,
    events: list[dict[str, Any]],
    tracks: dict[str, Track],
    analyses: dict[str, TrackAnalysis],
    min_audible_sec: float = 20.0,
) -> SessionReport:
    """Собирает разбор всей сессии."""
    report = SessionReport(session_id=session_id)
    if not events:
        report.notes.append("в сессии нет ни одного распознанного куска")
        return report

    report.length_sec = max(float(e["at_sec"]) for e in events)
    decks = build_decks(events)

    # Мимолётные срабатывания — это не сыгранные треки, а помехи от сведения.
    solid = [d for d in decks if d.audible_sec >= min_audible_sec or d.events >= 3]
    report.decks = solid

    if len(solid) < 2:
        report.notes.append("за сессию сыгран всего один трек, разбирать нечего")
        return report

    # Порядок переходов задаёт старт деки, а не момент первого опознания: во время
    # наложения треки опознаются вперемешку, и по «первый раз услышан» порядок плывёт.
    ordered = sorted(solid, key=lambda d: d.start_sec)
    for earlier, later in zip(ordered[:-1], ordered[1:], strict=False):
        report.transitions.append(analyse_transition(earlier, later, tracks, analyses))

    missing = [d.track_id for d in solid if d.track_id not in analyses]
    if missing:
        report.notes.append(
            f"у {len(missing)} треков нет разбора структуры, часть проверок пропущена"
        )
    return report
