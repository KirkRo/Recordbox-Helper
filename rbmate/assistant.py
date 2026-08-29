"""Связка живого распознавания и подбора: что советовать прямо сейчас.

Отдельный модуль, потому что советы нужны в двух местах одинаковые — в консоли и в
веб-морде. Здесь же считается главное, чего не было на прошлых этапах: сколько
секунд осталось до точки, где надо начинать сводить.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

from .analysis import MixPlan, TrackAnalysis, clock, plan_mix
from .cache import Cache
from .listen import SILENCE_LEVEL, NowPlaying
from .scoring import MatchResult, Track, rank_candidates

# Через сколько секунд без опознания считать, что дека стоит. Опознание идёт раз в
# четыре секунды, поэтому пропуск одного окна — норма (шум, неудачный кусок), а
# трёх подряд уже нет.
STALE_AFTER_SEC = 12.0


@dataclass
class Candidate:
    track: Track
    result: MatchResult
    plan: MixPlan | None = None
    playlists: list[str] = field(default_factory=list)


@dataclass
class Advice:
    """Всё, что ассистент может сказать про текущий момент."""

    playing: Track | None = None
    position_sec: float = 0.0
    remaining_sec: float | None = None
    deck_bpm: float | None = None
    tempo_shift: float = 0.0
    # Когда начинать сводить и сколько до этого осталось.
    mix_at_sec: float | None = None
    seconds_to_mix: float | None = None
    # Когда переход закончен и уходящий трек уже не слышно.
    mix_end_sec: float | None = None
    also_playing: Track | None = None
    # Плейлисты играющего трека: понимать, из какой стопки он взят, важно не меньше,
    # чем его темп.
    playlists: list[str] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    # Момент, на который посчитан совет, и скорость деки. Нужны, чтобы обратный
    # отсчёт шёл ровно между опознаниями: подбор кандидатов идёт раз в несколько
    # секунд, а секунды тикают каждую секунду.
    computed_at: float = 0.0
    playback_rate: float = 1.0

    # Сетка играющего трека: длина такта и время первой сильной доли. По ним
    # экран рисует деления тактов и считает, сколько их осталось до входа.
    bar_sec: float = 0.0
    first_downbeat_sec: float = 0.0

    # Дека стоит: последнее опознание слишком старое. Пока это так, позицию не
    # досчитываем — трек не едет, и отсчёт до сведения тоже не должен.
    paused: bool = False
    # Почему не слышно: тишина на входе (пауза) или звук есть, но не узнаётся.
    quiet: bool = False

    @property
    def pause_note(self) -> str:
        if not self.paused:
            return ""
        if self.quiet:
            return "на входе тишина — похоже, дека на паузе; отсчёт остановлен"
        return "звук идёт, но я его не узнаю — отсчёт остановлен, чтобы не врать"

    def at_time(self, now: float) -> Advice:
        """Тот же совет, досчитанный до момента `now`.

        Дёшево и точно: позиция в треке растёт со скоростью деки, а до сведения
        остаётся ровно столько реальных секунд, сколько было минус прошедшие.
        Пересчитывать подбор кандидатов ради этого незачем — он за секунду не
        меняется.
        """
        elapsed = max(0.0, now - self.computed_at)
        # Пока дека стоит, досчитывать нечего: трек не едет, и отсчёт замирает
        # вместе с ним. Раньше он продолжал тикать и уходил в «ПОРА» на паузе.
        if elapsed <= 0 or self.playing is None or self.paused:
            return self
        moved = elapsed * self.playback_rate
        return replace(
            self,
            computed_at=now,
            position_sec=self.position_sec + moved,
            remaining_sec=(
                max(0.0, self.remaining_sec - moved) if self.remaining_sec is not None else None
            ),
            seconds_to_mix=(
                self.seconds_to_mix - elapsed if self.seconds_to_mix is not None else None
            ),
        )

    @property
    def mixing_now(self) -> bool:
        return self.seconds_to_mix is not None and self.seconds_to_mix <= 0

    @property
    def urgency(self) -> str:
        """Насколько срочно готовиться. Нужно, чтобы красить экран."""
        if self.seconds_to_mix is None:
            return "unknown"
        if self.seconds_to_mix <= 0:
            return "now"
        if self.seconds_to_mix <= 30:
            return "soon"
        return "calm"


class SessionRecorder:
    """Пишет журнал сессии, чтобы потом её разобрать.

    Пишется не звук, а события распознавания: трек, позиция, темп. Разбор строится
    по ним, и весит такой журнал килобайты вместо гигабайтов.
    """

    def __init__(self, cache: Cache, source: str) -> None:
        self.cache = cache
        self.session_id = cache.start_session(source=source)
        self._started = time.monotonic()
        self._last: tuple[str, float] | None = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._started

    def log(self, playing: NowPlaying | None, second: NowPlaying | None = None) -> None:
        if playing is None:
            return
        at = self.elapsed
        # Одно и то же состояние писать повторно незачем: журнал должен оставаться
        # читаемым, а не превращаться в поток одинаковых строк.
        stamp = (playing.track_id, round(playing.position_sec, 1))
        if self._last == stamp:
            return
        self._last = stamp

        self.cache.log_event(
            self.session_id, at, playing.track_id, playing.position_sec,
            playing.tempo_shift, playing.votes, playing.distinct_hashes, rank=0,
        )
        if second is not None:
            self.cache.log_event(
                self.session_id, at, second.track_id, second.position_sec,
                second.tempo_shift, second.votes, second.distinct_hashes, rank=1,
            )

    def finish(self) -> None:
        self.cache.finish_session(self.session_id)


def format_clock(seconds: float | None) -> str:
    return clock(seconds)


class Assistant:
    """Готовит совет по текущему состоянию слушателя.

    Держит кэш разборов структуры в памяти: подбор идёт раз в несколько секунд, и
    ходить за одними и теми же данными в sqlite каждый раз незачем.
    """

    def __init__(
        self,
        cache: Cache,
        weights: dict[str, float] | None = None,
        limit: int = 6,
        energy_boost: bool = False,
        playlist: str | None = None,
        folders: list[str] | None = None,
    ) -> None:
        self.cache = cache
        self.weights = weights
        self.limit = limit
        self.energy_boost = energy_boost
        self.playlist = playlist
        self.folders = folders or []
        self._analyses: dict[str, TrackAnalysis | None] = {}
        self._pool: list[Track] | None = None
        self._playlists: dict[str, list[str]] = {}
        # Всё, что услышали за этот сет. Живёт в памяти и умирает вместе с
        # запуском: назавтра те же треки снова годятся.
        self.played: set[str] = set()

    def analysis(self, track_id: str) -> TrackAnalysis | None:
        if track_id not in self._analyses:
            self._analyses[track_id] = self.cache.load_analysis(track_id)
        return self._analyses[track_id]

    def playlists_of(self, track_id: str) -> list[str]:
        """Плейлисты трека. Помнятся между вызовами: за сет они не меняются."""
        if track_id not in self._playlists:
            found = self.cache.playlists_of([track_id])
            self._playlists[track_id] = found.get(track_id, [])
        return self._playlists[track_id]

    def pool(self) -> list[Track]:
        if self._pool is None:
            self._pool = self.cache.query(playlist=self.playlist, folders=self.folders)
        return self._pool

    def fresh_pool(self) -> list[Track]:
        """Кандидаты, из которых убрано всё, что уже звучало за этот сет.

        Дважды один трек за вечер не ставят. Отыгранное отваливалось само, пока
        оно ещё играло, — но как только трек кончался, он снова всплывал первым
        в списке, потому что по темпу и тональности сам себе подходит идеально.
        """
        if not self.played:
            return self.pool()
        return [t for t in self.pool() if t.track_id not in self.played]

    def remember_played(self, track_id: str) -> None:
        self.played.add(track_id)

    def set_folders(self, folders: list[str]) -> None:
        """Сменить папки, из которых берутся кандидаты, прямо посреди сета."""
        if folders == self.folders:
            return
        self.folders = folders
        self._pool = None

    def advise(self, playing: NowPlaying | None, second: NowPlaying | None = None,
               now: float | None = None, level: float | None = None) -> Advice:
        if playing is None:
            return Advice(notes=["слушаю, но пока ничего не узнал"])

        now = time.monotonic() if now is None else now
        track = self.cache.get(playing.track_id)
        if track is None:
            return Advice(notes=["трек опознан, но его больше нет в кэше"])

        # Дека стоит, если последнее опознание слишком старое. Опознание идёт раз
        # в несколько секунд, поэтому пропуск одного окна — норма, а трёх подряд
        # уже нет: значит, музыка кончилась, встала на паузу или её убрали.
        stale = now - playing.detected_at
        paused = stale > STALE_AFTER_SEC
        # Позиция замирает вместе с декой: досчитывать нечего.
        position = playing.position_sec if paused else playing.position_at(now)

        advice = Advice(
            playing=track,
            position_sec=position,
            remaining_sec=(
                max(0.0, track.duration_sec - position) if track.duration_sec else None
            ),
            tempo_shift=playing.tempo_shift,
            deck_bpm=track.bpm * playing.playback_rate if track.bpm else None,
            computed_at=now,
            playback_rate=playing.playback_rate,
            playlists=self.playlists_of(playing.track_id),
            paused=paused,
            quiet=paused and level is not None and level < SILENCE_LEVEL,
        )
        if advice.paused:
            advice.notes.append(advice.pause_note)
        if second is not None:
            advice.also_playing = self.cache.get(second.track_id)

        # Трек, который уже звучал, второй раз в сете не ставят. Запоминаем всё,
        # что услышали, и убираем это из кандидатов.
        self.remember_played(playing.track_id)
        if second is not None:
            self.remember_played(second.track_id)

        current_analysis = self.analysis(playing.track_id)
        if current_analysis is not None:
            advice.bar_sec = current_analysis.bar_sec
            advice.first_downbeat_sec = current_analysis.first_downbeat_sec

        pool = self.fresh_pool()
        if not pool:
            advice.notes.append(
                "всё подходящее уже играло за этот сет — показываю снова с начала"
            )
            self.played.clear()
            pool = self.fresh_pool()

        ranked = rank_candidates(
            track,
            pool,
            weights=self.weights,
            energy_boost=self.energy_boost,
            limit=self.limit,
        )

        for candidate_track, result in ranked:
            plan = None
            candidate_analysis = self.analysis(candidate_track.track_id)
            if current_analysis is not None and candidate_analysis is not None:
                plan = plan_mix(current_analysis, candidate_analysis)
            advice.candidates.append(
                Candidate(
                    candidate_track,
                    result,
                    plan,
                    playlists=self.playlists_of(candidate_track.track_id),
                )
            )

        # Момент входа считаем по лучшему кандидату: именно его интро задаёт длину
        # наложения, а значит и точку, с которой пора начинать.
        best_plan = advice.candidates[0].plan if advice.candidates else None
        if best_plan is not None:
            advice.mix_at_sec = best_plan.start_sec
            advice.mix_end_sec = best_plan.end_sec
            advice.seconds_to_mix = (best_plan.start_sec - position) / playing.playback_rate
        elif current_analysis is None:
            advice.notes.append("структура трека не разобрана, точку входа не посчитать")

        if playing.tempo_shift:
            advice.notes.append(
                f"дека разогнана на {(playing.playback_rate - 1) * 100:+.1f}% от оригинала"
            )
        return advice
