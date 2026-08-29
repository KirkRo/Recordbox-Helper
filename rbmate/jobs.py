"""Долгие работы с показом хода: чтение коллекции, разбор структуры, отпечатки.

Раньше эти три шага жили только в командах и печатали ход работы в консоль. В
приложении консоли нет, а ждать три минуты перед пустым экраном нельзя — человек
решит, что всё зависло. Поэтому сама работа вынесена сюда и умеет сообщать, на
чём она сейчас, а `cli` и окно печатают этот ход каждый по-своему.

Одновременно идёт не больше одной работы. Все три пишут в один и тот же кэш, и
параллельный запуск двух означал бы драку за файл ради выигрыша, которого нет:
упирается всё в диск.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .cache import Cache, ScanStats
from .config import Config

logger = logging.getLogger(__name__)

# Что делает работа прямо сейчас: сделано, всего, и о чём речь.
Progress = Callable[[int, int, str], None]


@dataclass
class JobResult:
    """Чем кончилась работа. Строки отсюда показываются человеку как есть."""

    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _noop(done: int, total: int, text: str) -> None:
    pass


# --- сама работа ---------------------------------------------------------


def run_scan(
    config: Config,
    source: Any,
    hash_files: bool = True,
    progress: Progress = _noop,
) -> tuple[ScanStats, JobResult]:
    """Читает коллекцию из источника в кэш."""
    progress(0, 0, f"читаю {source.name}")
    if hasattr(source, "on_progress"):
        source.on_progress = lambda done, total, name: progress(done, total, name[:60])

    collection = source.read()
    progress(0, 0, "записываю в кэш")
    with Cache(config.cache_path) as cache:
        stats = cache.sync(collection, config.filters, hash_files=hash_files)

    result = JobResult()
    result.lines.append(
        f"Записей: {stats.total}, годятся для подбора: {stats.playable}, "
        f"плейлистов: {stats.playlists}."
    )
    for reason, count in sorted(stats.skipped.items(), key=lambda kv: -kv[1]):
        result.lines.append(f"скрыто {count}: {reason}")
    unreadable = list(getattr(source, "unreadable", []))
    if unreadable:
        result.warnings.append(
            f"Не удалось прочитать файлов: {len(unreadable)}. "
            "Обычно это повреждённые копии."
        )
    return stats, result


def run_analyze(config: Config, force: bool = False, progress: Progress = _noop) -> JobResult:
    """Разбирает структуру треков по файлам анализа rekordbox."""
    from .analysis import build_analysis
    from .anlz import analysis_path, read_analysis
    from .errors import RbmateError

    share = config.resolved_share_dir()
    if not share.is_dir():
        raise RbmateError(
            f"Каталог с файлами анализа не найден: {share}",
            "Обычно он лежит рядом с master.db. Укажи его в конфиге полем share_dir.",
        )

    result = JobResult()
    with Cache(config.cache_path) as cache:
        pending = cache.pending_analysis(only_missing=not force)
        if not pending:
            result.lines.append("Всё уже разобрано.")
            return result

        done = no_files = no_grid = no_phrases = 0
        total = len(pending)
        for index, (track_id, rel_path, file_hash, duration) in enumerate(pending, 1):
            progress(index, total, "разбираю структуру")
            dat = analysis_path(share, rel_path)
            if dat is None:
                no_files += 1
                continue
            data = read_analysis(dat)
            if not data.has_beats:
                no_grid += 1
                continue
            analysis = build_analysis(data, duration_sec=float(duration))
            if not analysis.sections:
                no_phrases += 1
            cache.save_analysis(track_id, analysis, file_hash=file_hash)
            done += 1

        counts = cache.analysis_counts()

    result.lines.append(
        f"Разобрано: {done}, с разметкой фраз: {counts['with_outro']}, "
        f"всего в кэше: {counts['total']}."
    )
    if no_files:
        result.lines.append(f"нет файлов анализа: {no_files}")
    if no_grid:
        result.lines.append(f"нет сетки битов: {no_grid}")
    if no_phrases:
        result.warnings.append(
            f"Без разметки фраз: {no_phrases}. В rekordbox включи Preferences, "
            "Analysis, Phrase и переанализируй их."
        )
    return result


def run_index(config: Config, force: bool = False, progress: Progress = _noop) -> JobResult:
    """Считает акустические отпечатки коллекции."""
    from .audio import AudioDecodeError, decode
    from .errors import RbmateError
    from .fingerprint import SAMPLE_RATE, fingerprint
    from .fpindex import FingerprintIndex, IndexStats

    with Cache(config.cache_path) as cache:
        tracks = cache.query(include_hidden=False)
        paths = cache.track_paths()

    result = JobResult()
    wanted = {t.track_id for t in tracks}
    if config.index_path.exists() and not force:
        # Индекс годен, только если собран ровно по нынешней коллекции. После
        # смены источника или пополнения папки старый молча не узнавал бы новое.
        index = FingerprintIndex.load(config.index_path)
        if set(index.track_ids) == wanted:
            result.lines.append(
                f"Индекс уже собран: {index.track_count} треков, {len(index)} хэшей."
            )
            return result
        added = len(wanted - set(index.track_ids))
        gone = len(set(index.track_ids) - wanted)
        result.lines.append(
            f"Коллекция изменилась: новых {added}, пропало {gone}. Пересобираю."
        )

    if not tracks:
        raise RbmateError(
            "Нечего индексировать: в кэше нет треков, годных для подбора.",
            "Сначала прочитай коллекцию.",
        )

    # Отпечатки, посчитанные раньше. Файл трека мог с тех пор переехать или
    # пропасть — узнаванию это не мешает, отпечаток уже есть. Выбрасывать его
    # при пересборке значило бы терять то, что заново взять неоткуда.
    previous: dict[str, list[tuple[int, int]]] = {}
    if config.index_path.exists():
        try:
            old = FingerprintIndex.load(config.index_path)
            previous = dict(old.entries_for({t.track_id for t in tracks}))
        except Exception as exc:  # старый или битый файл — просто считаем заново
            logger.warning("Прошлый индекс не прочитался: %s", exc)

    stats = IndexStats()
    entries: list[tuple[str, list[tuple[int, int]]]] = []
    kept = 0
    total = len(tracks)
    for number, track in enumerate(tracks, 1):
        progress(number, total, "считаю отпечатки")
        path = paths.get(track.track_id)
        try:
            if not path:
                raise AudioDecodeError("нет пути к файлу")
            samples = decode(path, sample_rate=SAMPLE_RATE, channels=1)[0]
            fp = fingerprint(samples)
            entries.append((track.track_id, fp))
            stats.tracks += 1
            stats.hashes += len(fp)
            stats.seconds += samples.size / SAMPLE_RATE
        except (AudioDecodeError, RbmateError) as exc:
            saved = previous.get(track.track_id)
            if saved:
                entries.append((track.track_id, saved))
                stats.tracks += 1
                stats.hashes += len(saved)
                kept += 1
            else:
                logger.warning("Пропускаю %s: %s", track.label, exc)
                stats.skipped += 1

    index = FingerprintIndex.build(entries)
    index.save(config.index_path)
    size_mb = config.index_path.stat().st_size / 1024 / 1024

    result.lines.append(
        f"Треков: {stats.tracks}, хэшей {len(index)}, файл {size_mb:.0f} МБ."
    )
    if kept:
        result.lines.append(
            f"из них {kept} по отпечаткам, посчитанным раньше: их файлов сейчас нет"
        )
    if stats.skipped:
        result.warnings.append(
            f"Не удалось прочитать файлов: {stats.skipped}, и отпечатков от прошлого "
            "раза для них тоже нет. Эти треки узнаваться не будут. Скорее всего, "
            "музыку переносили — прочитай коллекцию заново, чтобы пути совпали."
        )
    return result


# --- очередь для интерфейса ---------------------------------------------


@dataclass
class JobState:
    """Что происходит прямо сейчас. Читается страницей раз в секунду."""

    name: str = ""
    title: str = ""
    running: bool = False
    done: int = 0
    total: int = 0
    text: str = ""
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    hint: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def percent(self) -> int:
        if self.total <= 0:
            return 0
        return max(0, min(100, round(self.done * 100 / self.total)))

    def snapshot(self) -> dict[str, Any]:
        elapsed = (self.finished_at or time.monotonic()) - self.started_at
        return {
            "name": self.name,
            "title": self.title,
            "running": self.running,
            "done": self.done,
            "total": self.total,
            "percent": self.percent,
            "text": self.text,
            "lines": list(self.lines),
            "warnings": list(self.warnings),
            "error": self.error,
            "hint": self.hint,
            "elapsed": round(elapsed) if self.started_at else 0,
        }


TITLES = {
    "scan": "Читаю коллекцию",
    "analyze": "Разбираю структуру треков",
    "index": "Считаю отпечатки для распознавания",
    "setup": "Готовлю всё сразу",
}


class JobRunner:
    """Одна работа за раз, в фоновом потоке, с показом хода."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.state = JobState()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self.state.running

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.state.snapshot()

    def start(self, name: str, **options: Any) -> dict[str, Any]:
        with self._lock:
            if self.state.running:
                return {
                    "started": False,
                    "reason": f"уже идёт: {self.state.title.lower()}",
                    **self.state.snapshot(),
                }
            self.state = JobState(
                name=name,
                title=TITLES.get(name, name),
                running=True,
                started_at=time.monotonic(),
                text="начинаю",
            )
        self._thread = threading.Thread(
            target=self._run, args=(name, options), name=f"rbmate-job-{name}", daemon=True
        )
        self._thread.start()
        return {"started": True, **self.snapshot()}

    def _progress(self, done: int, total: int, text: str) -> None:
        with self._lock:
            self.state.done = done
            self.state.total = total
            self.state.text = text

    def _run(self, name: str, options: dict[str, Any]) -> None:
        from .errors import RbmateError

        try:
            steps = ["scan", "analyze", "index"] if name == "setup" else [name]
            collected = JobResult()
            for step in steps:
                with self._lock:
                    self.state.text = TITLES.get(step, step).lower()
                result = self._step(step, options)
                collected.lines += result.lines
                collected.warnings += result.warnings
            with self._lock:
                self.state.lines = collected.lines
                self.state.warnings = collected.warnings
        except RbmateError as exc:
            with self._lock:
                # Берём message, а не str(exc): в строковом виде подсказка уже
                # приклеена, и на экране она вышла бы дважды.
                self.state.error = exc.message
                self.state.hint = exc.hint or ""
        except Exception as exc:  # работа не должна ронять приложение
            logger.exception("работа %s упала", name)
            with self._lock:
                self.state.error = f"{type(exc).__name__}: {exc}"
        finally:
            with self._lock:
                self.state.running = False
                self.state.finished_at = time.monotonic()

    def _step(self, step: str, options: dict[str, Any]) -> JobResult:
        if step == "scan":
            from .cli import build_source, ensure_rekordbox_closed

            folder = options.get("folder")
            if not folder and not self.config.music_folder and not self.config.xml_path:
                ensure_rekordbox_closed()
            source = build_source(self.config, use_xml=False, folder=folder)
            _, result = run_scan(
                self.config, source, hash_files=True, progress=self._progress
            )
            return result
        if step == "analyze":
            return run_analyze(
                self.config, force=bool(options.get("force")), progress=self._progress
            )
        if step == "index":
            return run_index(
                self.config, force=bool(options.get("force")), progress=self._progress
            )
        raise ValueError(f"неизвестная работа: {step}")
