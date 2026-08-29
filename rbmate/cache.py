"""Локальный кэш коллекции: обычная незашифрованная sqlite в папке пользователя.

Две причины, по которым он есть. Первая — не дёргать зашифрованную базу rekordbox
на каждый запрос. Вторая — здесь появится место для результатов аудиоанализа на
втором этапе, а также свой журнал проигрываний, которого в rekordbox попросту нет.

Пересканирование идемпотентно: повторный запуск обновляет изменившееся и не плодит
дубли.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .analysis import STANDARD_MIX_BARS, Section, TrackAnalysis
from .anlz import INTRO, OUTRO
from .camelot import parse_key
from .config import Filters
from .errors import RbmateError
from .scoring import Track
from .sources import Collection, RawTrack

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracks (
    rekordbox_id TEXT PRIMARY KEY,
    path         TEXT NOT NULL,
    file_name    TEXT NOT NULL,
    title        TEXT NOT NULL,
    artist       TEXT NOT NULL DEFAULT '',
    album        TEXT NOT NULL DEFAULT '',
    genre        TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    bpm          REAL,
    key_raw      TEXT,
    camelot      TEXT,
    rating       INTEGER NOT NULL DEFAULT 0,
    play_count   INTEGER NOT NULL DEFAULT 0,
    last_played  TEXT,
    date_added   TEXT NOT NULL DEFAULT '',
    comment      TEXT NOT NULL DEFAULT '',
    file_hash    TEXT,
    analysed     INTEGER NOT NULL DEFAULT 0,
    playable     INTEGER NOT NULL DEFAULT 0,
    skip_reason  TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT '',
    analysis_path TEXT NOT NULL DEFAULT '',
    folder       TEXT NOT NULL DEFAULT '',
    art_path     TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlists (
    playlist_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id  TEXT NOT NULL,
    rekordbox_id TEXT NOT NULL,
    position     INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, rekordbox_id)
);

-- Результаты разбора структуры трека. Отдельная таблица, а не колонки в tracks,
-- потому что пересканирование коллекции и разбор структуры идут независимо:
-- rbmate scan не должен стирать результат долгого анализа.
CREATE TABLE IF NOT EXISTS track_analysis (
    rekordbox_id       TEXT PRIMARY KEY,
    file_hash          TEXT,
    grid_bpm           REAL,
    bar_sec            REAL,
    first_downbeat_sec REAL,
    total_bars         INTEGER NOT NULL DEFAULT 0,
    intro_end_sec      REAL,
    outro_start_sec    REAL,
    intro_bars         INTEGER NOT NULL DEFAULT 0,
    outro_bars         INTEGER NOT NULL DEFAULT 0,
    energy_mean        REAL NOT NULL DEFAULT 0,
    energy_intro       REAL NOT NULL DEFAULT 0,
    energy_outro       REAL NOT NULL DEFAULT 0,
    bass_intro         REAL NOT NULL DEFAULT 0,
    bass_outro         REAL NOT NULL DEFAULT 0,
    vocal_intro        REAL,
    vocal_outro        REAL,
    mood               INTEGER NOT NULL DEFAULT 0,
    energy_curve       TEXT,
    band_curve         TEXT,
    vocal_curve        TEXT,
    -- Цветная волна для рисования: по четыре байта на отсчёт (высота, низ,
    -- середина, верх), WAVE_RATE_HZ отсчётов в секунду. Блобом, а не JSON:
    -- у rekordbox волна идёт на 150 Гц, и даже прореженная она в тексте весила бы
    -- в разы больше всего остального кэша вместе взятого.
    wave               BLOB,
    source             TEXT NOT NULL DEFAULT '',
    analysed_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS track_phrases (
    rekordbox_id TEXT NOT NULL,
    idx          INTEGER NOT NULL,
    kind         TEXT NOT NULL,
    start_beat   INTEGER NOT NULL,
    start_sec    REAL NOT NULL,
    end_sec      REAL NOT NULL,
    bars         INTEGER NOT NULL,
    PRIMARY KEY (rekordbox_id, idx)
);

-- Журнал сессии. Разбор строится по нему, а не по записи звука: трек, позиция и
-- темп в каждый момент вместе с уже посчитанной структурой дают всё нужное, а весит
-- журнал килобайты вместо гигабайтов.
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    source     TEXT NOT NULL DEFAULT '',
    audio_path TEXT,
    note       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS session_events (
    session_id      INTEGER NOT NULL,
    at_sec          REAL NOT NULL,
    rank            INTEGER NOT NULL DEFAULT 0,
    rekordbox_id    TEXT NOT NULL,
    position_sec    REAL NOT NULL,
    tempo_shift     REAL NOT NULL DEFAULT 0,
    votes           INTEGER NOT NULL DEFAULT 0,
    distinct_hashes INTEGER NOT NULL DEFAULT 0
);

"""

# Индексы создаются после того, как миграция дополнит таблицы недостающими
# колонками. Иначе на кэше от прошлой версии индекс по новой колонке падает: сама
# колонка появится только шагом позже.
_INDEXES = """
CREATE INDEX IF NOT EXISTS tracks_playable ON tracks (playable);
CREATE INDEX IF NOT EXISTS tracks_bpm      ON tracks (bpm);
CREATE INDEX IF NOT EXISTS tracks_camelot  ON tracks (camelot);
CREATE INDEX IF NOT EXISTS tracks_folder   ON tracks (folder);
CREATE INDEX IF NOT EXISTS playlist_tracks_track ON playlist_tracks (rekordbox_id);
CREATE INDEX IF NOT EXISTS session_events_session
    ON session_events (session_id, at_sec);
"""

# Колонки, добавленные после первой версии кэша. Старую базу не пересоздаём:
# на ней уже может лежать результат долгого анализа.
_ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "tracks": [
        ("analysis_path", "TEXT NOT NULL DEFAULT ''"),
        ("folder", "TEXT NOT NULL DEFAULT ''"),
        ("art_path", "TEXT NOT NULL DEFAULT ''"),
    ],
    "track_analysis": [("wave", "BLOB")],
}

# Признаки структуры, которые подмешиваются к треку при выборке.
_ANALYSIS_COLUMNS = (
    "a.energy_intro, a.energy_outro, a.bass_intro, a.bass_outro, "
    "a.vocal_intro, a.vocal_outro"
)


@dataclass
class ScanStats:
    total: int = 0
    playable: int = 0
    playlists: int = 0
    hashed: int = 0
    skipped: dict[str, int] = field(default_factory=dict)


def file_fingerprint(path: str, chunk: int = 256 * 1024) -> str | None:
    """Быстрый отпечаток аудиофайла: размер плюс начало и конец содержимого.

    Полный md5 многогигабайтной коллекции считался бы минутами при каждом скане, а
    нам нужно лишь понимать, что файл подменили — тогда на втором этапе придётся
    пересчитать аудиоанализ. Файл открывается только на чтение и не меняется.
    """
    try:
        file = Path(path)
        size = file.stat().st_size
        digest = hashlib.sha1(str(size).encode())
        with file.open("rb") as handle:
            digest.update(handle.read(chunk))
            if size > chunk * 2:
                handle.seek(-chunk, 2)
                digest.update(handle.read(chunk))
        return digest.hexdigest()
    except OSError:
        return None


def classify(track: RawTrack, filters: Filters, from_folder: bool = False) -> str:
    """Возвращает причину, по которой трек не годится в подбор, или пустую строку.

    Треки из папки проверяются мягче: служебных каталогов rekordbox там нет, а
    «проанализирован» означает, что с ним справился наш собственный разбор.
    """
    normalized = track.path.replace("\\", "/")
    for part in filters.exclude_path_parts:
        if part.replace("\\", "/") in normalized:
            return f"служебная папка {part.strip('/')}"
    if filters.require_analysed and not track.analysed:
        # Причина у одного и того же признака разная: в rekordbox трек не прогоняли
        # через анализ, а в папке его не смог разобрать наш собственный код.
        return "не удалось разобрать" if from_folder else "не проанализирован в rekordbox"
    if filters.require_bpm and not track.bpm:
        return "нет BPM"
    if track.duration_sec < filters.min_duration_sec:
        return f"короче {filters.min_duration_sec} секунд"
    return ""


class Cache:
    """Локальная база кэша. Используется как контекстный менеджер."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.executescript(_INDEXES)
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        self.conn.commit()

    def _migrate(self) -> None:
        """Досыпает колонки, которых нет в кэше, созданном прошлой версией rbmate."""
        for table, columns in _ADDED_COLUMNS.items():
            existing = {
                row["name"] for row in self.conn.execute(f'PRAGMA table_info("{table}")')
            }
            for name, definition in columns:
                if name not in existing:
                    self.conn.execute(f'ALTER TABLE "{table}" ADD COLUMN {name} {definition}')
                    logger.info("Кэш обновлён: в %s добавлена колонка %s", table, name)
        self._fill_folders()

    def _fill_folders(self) -> None:
        """Проставляет папку тем трекам, у которых её ещё нет.

        Папка выводится из пути, а путь в кэше уже лежит — значит, ради неё не надо
        заново читать коллекцию. Это важнее, чем кажется: чтение требует закрыть
        rekordbox, и заставлять человека делать это ради данных, которые у нас уже
        есть, было бы издевательством.
        """
        rows = self.conn.execute(
            "SELECT rekordbox_id, path FROM tracks WHERE folder = '' AND path <> ''"
        ).fetchall()
        if not rows:
            return
        updates = []
        for row in rows:
            parts = row["path"].replace("\\", "/").rstrip("/").rsplit("/", 2)
            if len(parts) >= 2:
                updates.append((parts[-2], row["rekordbox_id"]))
        if updates:
            self.conn.executemany(
                "UPDATE tracks SET folder = ? WHERE rekordbox_id = ?", updates
            )
            logger.info("Кэш обновлён: папка проставлена у %d треков", len(updates))

    def __enter__(self) -> Cache:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    # --- запись ---------------------------------------------------------

    def sync(self, collection: Collection, filters: Filters, hash_files: bool = True) -> ScanStats:
        """Заливает коллекцию в кэш. Повторный вызов обновляет, а не дублирует."""
        stats = ScanStats()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        seen: list[str] = []
        from_folder = collection.source_name.startswith("папка")

        for track in collection.tracks:
            reason = classify(track, filters, from_folder=from_folder)
            playable = not reason
            if reason:
                stats.skipped[reason] = stats.skipped.get(reason, 0) + 1

            camelot = parse_key(track.key_raw)
            # Хэш считаем только для того, что реально может попасть в сет:
            # гонять диск по трём сотням сэмплов смысла нет.
            digest = file_fingerprint(track.path) if (hash_files and playable) else None
            if digest:
                stats.hashed += 1

            self.conn.execute(
                """
                INSERT INTO tracks (
                    rekordbox_id, path, file_name, title, artist, album, genre,
                    duration_sec, bpm, key_raw, camelot, rating, play_count,
                    date_added, comment, file_hash, analysed, playable, skip_reason,
                    source, analysis_path, folder, art_path, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(rekordbox_id) DO UPDATE SET
                    path=excluded.path, file_name=excluded.file_name,
                    title=excluded.title, artist=excluded.artist, album=excluded.album,
                    genre=excluded.genre, duration_sec=excluded.duration_sec,
                    bpm=excluded.bpm, key_raw=excluded.key_raw, camelot=excluded.camelot,
                    rating=excluded.rating, play_count=excluded.play_count,
                    date_added=excluded.date_added, comment=excluded.comment,
                    file_hash=COALESCE(excluded.file_hash, tracks.file_hash),
                    analysed=excluded.analysed, playable=excluded.playable,
                    skip_reason=excluded.skip_reason, source=excluded.source,
                    analysis_path=excluded.analysis_path,
                    folder=excluded.folder, art_path=excluded.art_path,
                    updated_at=excluded.updated_at
                """,
                (
                    track.rekordbox_id, track.path, track.file_name, track.title,
                    track.artist, track.album, track.genre, track.duration_sec,
                    track.bpm, track.key_raw, str(camelot) if camelot else None,
                    track.rating, track.play_count, track.date_added, track.comment,
                    digest, int(track.analysed), int(playable), reason,
                    collection.source_name, track.analysis_path,
                    track.folder, track.art_path, now,
                ),
            )
            seen.append(track.rekordbox_id)
            stats.total += 1
            if playable:
                stats.playable += 1

            # Источник-папка сам разбирает звук: результат кладём сразу, второй
            # проход по файлам был бы вдвое дороже и ничего бы не добавил.
            if track.detected is not None:
                self._save_detected(track.rekordbox_id, track.detected, digest)

        self._prune(seen)
        self._sync_playlists(collection)
        stats.playlists = len(collection.playlists)
        self.conn.commit()
        return stats

    def _prune(self, seen_ids: list[str]) -> None:
        """Удаляет из кэша треки, которых больше нет в rekordbox."""
        existing = {row[0] for row in self.conn.execute("SELECT rekordbox_id FROM tracks")}
        gone = existing - set(seen_ids)
        if gone:
            self.conn.executemany(
                "DELETE FROM tracks WHERE rekordbox_id = ?", [(i,) for i in gone]
            )
            for table in ("playlist_tracks", "track_analysis", "track_phrases"):
                self.conn.executemany(
                    f"DELETE FROM {table} WHERE rekordbox_id = ?", [(i,) for i in gone]
                )
            logger.info("Удалено из кэша %d треков, которых больше нет в rekordbox", len(gone))

    def _sync_playlists(self, collection: Collection) -> None:
        self.conn.execute("DELETE FROM playlist_tracks")
        self.conn.execute("DELETE FROM playlists")
        for playlist in collection.playlists:
            self.conn.execute(
                "INSERT OR REPLACE INTO playlists (playlist_id, name) VALUES (?, ?)",
                (playlist.playlist_id, playlist.name),
            )
            self.conn.executemany(
                "INSERT OR REPLACE INTO playlist_tracks "
                "(playlist_id, rekordbox_id, position) VALUES (?, ?, ?)",
                [(playlist.playlist_id, tid, i) for i, tid in enumerate(playlist.track_ids)],
            )

    # --- разбор структуры -----------------------------------------------

    def pending_analysis(self, only_missing: bool = True) -> list[tuple[str, str, str, int]]:
        """Треки, которые надо разобрать: (id, путь к анализу, хэш файла, длительность).

        При `only_missing` пропускает те, что уже разобраны и файл с тех пор не менялся.
        """
        sql = [
            "SELECT t.rekordbox_id, t.analysis_path, t.file_hash, t.duration_sec",
            "FROM tracks t LEFT JOIN track_analysis a ON a.rekordbox_id = t.rekordbox_id",
            "WHERE t.playable = 1 AND t.analysis_path <> ''",
        ]
        if only_missing:
            # Пересчитываем, если разбора нет или файл подменили.
            sql.append(
                "AND (a.rekordbox_id IS NULL "
                "OR a.file_hash IS NOT t.file_hash "
                "OR a.total_bars = 0)"
            )
        sql.append("ORDER BY t.artist, t.title")
        rows = self.conn.execute("\n".join(sql)).fetchall()
        return [
            (r["rekordbox_id"], r["analysis_path"], r["file_hash"] or "", r["duration_sec"])
            for r in rows
        ]

    def save_analysis(
        self, track_id: str, analysis: TrackAnalysis, file_hash: str = "", source: str = "rekordbox"
    ) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        bars = STANDARD_MIX_BARS
        self.conn.execute(
            """
            INSERT INTO track_analysis (
                rekordbox_id, file_hash, grid_bpm, bar_sec, first_downbeat_sec,
                total_bars, intro_end_sec, outro_start_sec, intro_bars, outro_bars,
                energy_mean, energy_intro, energy_outro, bass_intro, bass_outro,
                vocal_intro, vocal_outro, mood, energy_curve, band_curve, vocal_curve,
                wave, source, analysed_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(rekordbox_id) DO UPDATE SET
                file_hash=excluded.file_hash, grid_bpm=excluded.grid_bpm,
                bar_sec=excluded.bar_sec, first_downbeat_sec=excluded.first_downbeat_sec,
                total_bars=excluded.total_bars, intro_end_sec=excluded.intro_end_sec,
                outro_start_sec=excluded.outro_start_sec, intro_bars=excluded.intro_bars,
                outro_bars=excluded.outro_bars, energy_mean=excluded.energy_mean,
                energy_intro=excluded.energy_intro, energy_outro=excluded.energy_outro,
                bass_intro=excluded.bass_intro, bass_outro=excluded.bass_outro,
                mood=excluded.mood, energy_curve=excluded.energy_curve,
                band_curve=excluded.band_curve, wave=excluded.wave,
                source=excluded.source, analysed_at=excluded.analysed_at
            """,
            (
                track_id,
                file_hash or None,
                analysis.grid_bpm,
                analysis.bar_sec,
                analysis.first_downbeat_sec,
                analysis.total_bars,
                analysis.intro.end_sec if analysis.intro else None,
                analysis.mix_out_sec,
                analysis.intro_bars,
                analysis.outro_bars,
                (
                    sum(analysis.energy_curve) / len(analysis.energy_curve)
                    if analysis.energy_curve
                    else 0.0
                ),
                analysis.intro_energy(bars),
                analysis.outro_energy(bars),
                analysis.intro_bass(bars),
                analysis.outro_bass(bars),
                analysis.intro_vocal(bars) if analysis.vocal_curve else None,
                analysis.outro_vocal(bars) if analysis.vocal_curve else None,
                analysis.mood,
                json.dumps([round(v, 4) for v in analysis.energy_curve]),
                json.dumps([[round(x, 4) for x in b] for b in analysis.band_curve]),
                json.dumps([round(v, 4) for v in analysis.vocal_curve])
                if analysis.vocal_curve
                else None,
                analysis.wave or None,
                source,
                now,
            ),
        )

        self.conn.execute("DELETE FROM track_phrases WHERE rekordbox_id = ?", (track_id,))
        self.conn.executemany(
            "INSERT INTO track_phrases "
            "(rekordbox_id, idx, kind, start_beat, start_sec, end_sec, bars) "
            "VALUES (?,?,?,?,?,?,?)",
            [
                (track_id, i, s.kind, s.start_beat, s.start_sec, s.end_sec, s.bars)
                for i, s in enumerate(analysis.sections)
            ],
        )
        self.conn.commit()

    def _save_detected(self, track_id: str, detected: object, file_hash: str | None) -> None:
        """Складывает результат собственного разбора звука в ту же таблицу структуры.

        Форма фраз здесь беднее, чем у rekordbox: там размеченные интро, припевы и
        аутро, здесь только «разгон — середина — затухание», выведенные из энергии.
        Но для подбора и для плана сведения этого хватает, а остальной код не должен
        знать, откуда данные.
        """
        from .analysis import Section, TrackAnalysis
        from .anlz import INTRO, OUTRO, VERSE

        bars = int(getattr(detected, "total_bars", 0) or 0)
        bar_sec = float(getattr(detected, "bar_sec", 0.0) or 0.0)
        if bars <= 0 or bar_sec <= 0:
            return

        first = float(getattr(detected, "first_downbeat_sec", 0.0) or 0.0)
        intro_bars = min(int(getattr(detected, "intro_bars", 0) or 0), bars)
        outro_bars = min(int(getattr(detected, "outro_bars", 0) or 0), max(0, bars - intro_bars))

        analysis = TrackAnalysis(
            grid_bpm=float(getattr(detected, "bpm", 0.0) or 0.0),
            bar_sec=bar_sec,
            first_downbeat_sec=first,
            total_bars=bars,
            duration_sec=float(getattr(detected, "duration_sec", 0.0) or 0.0),
            energy_curve=list(getattr(detected, "energy_curve", []) or []),
            band_curve=[tuple(b) for b in getattr(detected, "band_curve", []) or []],
        )

        def at(bar: int) -> float:
            return first + bar * bar_sec

        sections = [Section(at(0), at(intro_bars), 1, max(1, intro_bars), INTRO)]
        middle = bars - intro_bars - outro_bars
        if middle > 0:
            sections.append(
                Section(at(intro_bars), at(intro_bars + middle), intro_bars * 4 + 1, middle, VERSE)
            )
        if outro_bars > 0:
            sections.append(
                Section(at(bars - outro_bars), at(bars), (bars - outro_bars) * 4 + 1,
                        outro_bars, OUTRO)
            )
        analysis.sections = sections
        analysis.intro = sections[0]
        analysis.outro = sections[-1] if sections[-1].kind == OUTRO else None

        self.save_analysis(track_id, analysis, file_hash=file_hash or "", source="audio")

    def save_vocals(self, track_id: str, curve: list[float]) -> None:
        """Дописывает разметку вокала к уже разобранной структуре трека.

        Отдельным методом, а не через save_analysis: разбор структуры идёт за
        секунды и повторяется часто, а стемы считаются часами, и затирать их
        обычным rbmate analyze нельзя.
        """
        analysis = self.load_analysis(track_id)
        if analysis is None:
            raise RbmateError(
                f"Нельзя записать вокал: структура трека {track_id} не разобрана.",
                "Сначала выполни rbmate analyze.",
            )
        analysis.vocal_curve = list(curve)

        self.conn.execute(
            "UPDATE track_analysis SET vocal_curve = ?, vocal_intro = ?, vocal_outro = ? "
            "WHERE rekordbox_id = ?",
            (
                json.dumps([round(v, 4) for v in curve]),
                analysis.intro_vocal(STANDARD_MIX_BARS),
                analysis.outro_vocal(STANDARD_MIX_BARS),
                track_id,
            ),
        )
        self.conn.commit()

    def pending_vocals(self, only_missing: bool = True) -> list[tuple[str, str, int]]:
        """Треки, у которых есть структура, но ещё нет разметки вокала."""
        sql = [
            "SELECT t.rekordbox_id, t.path, t.duration_sec",
            "FROM tracks t JOIN track_analysis a ON a.rekordbox_id = t.rekordbox_id",
            "WHERE t.playable = 1 AND a.total_bars > 0",
        ]
        if only_missing:
            sql.append("AND a.vocal_curve IS NULL")
        sql.append("ORDER BY t.artist, t.title")
        rows = self.conn.execute("\n".join(sql)).fetchall()
        return [(r["rekordbox_id"], r["path"], r["duration_sec"]) for r in rows]

    def downbeats_for(self, track_id: str) -> list[float]:
        """Времена сильных долей, восстановленные из сохранённой сетки."""
        analysis = self.load_analysis(track_id)
        if analysis is None or analysis.bar_sec <= 0:
            return []
        return [analysis.bar_end_sec(i) for i in range(analysis.total_bars)]

    def load_wave(self, track_id: str) -> bytes | None:
        """Волна отдельным запросом: она весит килобайты и нужна только экрану.

        В `load_analysis` её нет намеренно. Разбор сессии поднимает структуру всех
        треков разом, и таскать вместе с ней по шестнадцать килобайт на каждый
        значило бы возить мегабайты ради данных, которые там не нужны.
        """
        row = self.conn.execute(
            "SELECT wave FROM track_analysis WHERE rekordbox_id = ?", (track_id,)
        ).fetchone()
        return bytes(row["wave"]) if row and row["wave"] else None

    def load_analysis(self, track_id: str) -> TrackAnalysis | None:
        row = self.conn.execute(
            "SELECT rekordbox_id, grid_bpm, bar_sec, first_downbeat_sec, total_bars, "
            "mood, energy_curve, band_curve, vocal_curve, source "
            "FROM track_analysis WHERE rekordbox_id = ?",
            (track_id,),
        ).fetchone()
        if row is None:
            return None

        analysis = TrackAnalysis(
            grid_bpm=row["grid_bpm"] or 0.0,
            bar_sec=row["bar_sec"] or 0.0,
            first_downbeat_sec=row["first_downbeat_sec"] or 0.0,
            total_bars=row["total_bars"] or 0,
            mood=row["mood"] or 0,
            energy_curve=json.loads(row["energy_curve"] or "[]"),
            band_curve=[tuple(b) for b in json.loads(row["band_curve"] or "[]")],
            vocal_curve=json.loads(row["vocal_curve"] or "[]"),
        )

        phrases = self.conn.execute(
            "SELECT * FROM track_phrases WHERE rekordbox_id = ? ORDER BY idx", (track_id,)
        ).fetchall()
        analysis.sections = [
            Section(
                start_sec=p["start_sec"],
                end_sec=p["end_sec"],
                start_beat=p["start_beat"],
                bars=p["bars"],
                kind=p["kind"],
            )
            for p in phrases
        ]
        if analysis.sections:
            analysis.intro = next(
                (s for s in analysis.sections[:3] if s.kind == INTRO), None
            )
            analysis.outro = next(
                (s for s in reversed(analysis.sections[-3:]) if s.kind == OUTRO), None
            )
        return analysis

    def load_all_analyses(self) -> dict[str, TrackAnalysis]:
        """Разбор всех треков разом: для подбора это дешевле, чем по одному."""
        ids = [
            r["rekordbox_id"]
            for r in self.conn.execute("SELECT rekordbox_id FROM track_analysis")
        ]
        result: dict[str, TrackAnalysis] = {}
        for track_id in ids:
            analysis = self.load_analysis(track_id)
            if analysis is not None:
                result[track_id] = analysis
        return result

    def analysis_counts(self) -> dict[str, int]:
        row = self.conn.execute(
            "SELECT count(*) AS total, "
            "sum(CASE WHEN total_bars > 0 THEN 1 ELSE 0 END) AS with_grid, "
            "sum(CASE WHEN outro_start_sec IS NOT NULL THEN 1 ELSE 0 END) AS with_outro, "
            "sum(CASE WHEN vocal_curve IS NOT NULL THEN 1 ELSE 0 END) AS with_vocals "
            "FROM track_analysis"
        ).fetchone()
        return {
            "total": row["total"] or 0,
            "with_grid": row["with_grid"] or 0,
            "with_outro": row["with_outro"] or 0,
            "with_vocals": row["with_vocals"] or 0,
        }

    def phrase_stats(self) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT kind, count(*) AS n FROM track_phrases GROUP BY kind ORDER BY n DESC"
        ).fetchall()
        return [(r["kind"], r["n"]) for r in rows]

    # --- сессии ---------------------------------------------------------

    def start_session(self, source: str, audio_path: str | None = None) -> int:
        cursor = self.conn.execute(
            "INSERT INTO sessions (started_at, source, audio_path) VALUES (?, ?, ?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), source, audio_path),
        )
        self.conn.commit()
        return int(cursor.lastrowid or 0)

    def log_event(
        self,
        session_id: int,
        at_sec: float,
        track_id: str,
        position_sec: float,
        tempo_shift: float = 0.0,
        votes: int = 0,
        distinct_hashes: int = 0,
        rank: int = 0,
    ) -> None:
        self.conn.execute(
            "INSERT INTO session_events (session_id, at_sec, rank, rekordbox_id, "
            "position_sec, tempo_shift, votes, distinct_hashes) VALUES (?,?,?,?,?,?,?,?)",
            (session_id, at_sec, rank, track_id, position_sec, tempo_shift,
             votes, distinct_hashes),
        )
        self.conn.commit()

    def finish_session(self, session_id: int) -> None:
        self.conn.execute(
            "UPDATE sessions SET ended_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(timespec="seconds"), session_id),
        )
        self.conn.commit()

    def sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT s.*, count(e.rekordbox_id) AS events, "
            "       count(DISTINCT e.rekordbox_id) AS tracks, "
            "       max(e.at_sec) AS length_sec "
            "FROM sessions s LEFT JOIN session_events e ON e.session_id = s.id "
            "GROUP BY s.id ORDER BY s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def session_events(self, session_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM session_events WHERE session_id = ? ORDER BY at_sec, rank",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def last_session_id(self) -> int | None:
        row = self.conn.execute("SELECT max(id) FROM sessions").fetchone()
        return int(row[0]) if row and row[0] is not None else None

    def delete_session(self, session_id: int) -> None:
        self.conn.execute("DELETE FROM session_events WHERE session_id = ?", (session_id,))
        self.conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        self.conn.commit()

    # --- чтение ---------------------------------------------------------

    def is_empty(self) -> bool:
        return self.conn.execute("SELECT count(*) FROM tracks").fetchone()[0] == 0

    def counts(self) -> dict[str, int]:
        row = self.conn.execute(
            "SELECT count(*) AS total, "
            "sum(playable) AS playable, "
            "sum(CASE WHEN camelot IS NOT NULL THEN 1 ELSE 0 END) AS with_key "
            "FROM tracks"
        ).fetchone()
        return {
            "total": row["total"] or 0,
            "playable": row["playable"] or 0,
            "with_key": row["with_key"] or 0,
        }

    def skip_reasons(self) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT skip_reason, count(*) AS n FROM tracks "
            "WHERE playable = 0 GROUP BY skip_reason ORDER BY n DESC"
        ).fetchall()
        return [(r["skip_reason"], r["n"]) for r in rows]

    def playlists(self) -> list[tuple[str, str, int]]:
        rows = self.conn.execute(
            "SELECT p.playlist_id, p.name, count(pt.rekordbox_id) AS n "
            "FROM playlists p LEFT JOIN playlist_tracks pt "
            "  ON pt.playlist_id = p.playlist_id "
            "GROUP BY p.playlist_id, p.name ORDER BY p.name"
        ).fetchall()
        return [(r["playlist_id"], r["name"], r["n"]) for r in rows]

    def playlists_of(self, track_ids: Sequence[str]) -> dict[str, list[str]]:
        """Плейлисты каждого трека: {идентификатор: [имена]}.

        Отдельным запросом, а не колонкой в `query`: плейлистов у трека может быть
        несколько, и склеивать их в общую выборку значит либо плодить дубли строк,
        либо тащить GROUP BY через все фильтры разом.
        """
        result: dict[str, list[str]] = {}
        ids = list(dict.fromkeys(track_ids))
        if not ids:
            return result
        # sqlite не берёт список параметром, а держать в запросе больше тысячи
        # плейсхолдеров нельзя: разбиваем на куски.
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                "SELECT pt.rekordbox_id AS id, p.name AS name "
                "FROM playlist_tracks pt JOIN playlists p "
                "  ON p.playlist_id = pt.playlist_id "
                f"WHERE pt.rekordbox_id IN ({marks}) "
                "ORDER BY p.name",
                chunk,
            ).fetchall()
            for row in rows:
                result.setdefault(row["id"], []).append(row["name"])
        return result

    def folders(self) -> list[tuple[str, int]]:
        """Папки коллекции и сколько в каждой годных треков, от больших к малым."""
        rows = self.conn.execute(
            "SELECT folder, count(*) AS n FROM tracks "
            "WHERE playable = 1 AND folder <> '' "
            "GROUP BY folder ORDER BY n DESC, folder"
        ).fetchall()
        return [(r["folder"], r["n"]) for r in rows]

    def art_of(self, track_ids: Sequence[str]) -> dict[str, str]:
        """Пути к обложкам: {идентификатор: путь относительно каталога share}."""
        result: dict[str, str] = {}
        ids = list(dict.fromkeys(track_ids))
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                f"SELECT rekordbox_id, art_path FROM tracks WHERE rekordbox_id IN ({marks})",
                chunk,
            ).fetchall()
            for row in rows:
                if row["art_path"]:
                    result[row["rekordbox_id"]] = row["art_path"]
        return result

    def has_signal(self, column: str) -> bool:
        """Есть ли в коллекции хоть какие-то данные в этой колонке."""
        if column not in ("rating", "play_count"):
            raise ValueError(f"Недопустимая колонка {column!r}")
        row = self.conn.execute(f"SELECT max({column}) FROM tracks").fetchone()
        return bool(row[0])

    def query(
        self,
        genre: str | None = None,
        playlist: str | None = None,
        bpm_min: float | None = None,
        bpm_max: float | None = None,
        include_hidden: bool = False,
        search: str | None = None,
        folders: Sequence[str] | None = None,
    ) -> list[Track]:
        sql = [
            f"SELECT DISTINCT t.*, {_ANALYSIS_COLUMNS} FROM tracks t",
            "LEFT JOIN track_analysis a ON a.rekordbox_id = t.rekordbox_id",
        ]
        params: list[object] = []
        where: list[str] = []

        if playlist:
            sql.append("JOIN playlist_tracks pt ON pt.rekordbox_id = t.rekordbox_id")
            sql.append("JOIN playlists p ON p.playlist_id = pt.playlist_id")
            where.append("lower(p.name) LIKE ?")
            params.append(f"%{playlist.lower()}%")

        if folders:
            # Пустой список и None — разные вещи: None значит «любая папка», а
            # пустой список приходит, когда пользователь снял все галочки, и тогда
            # честнее показать всё, чем молча вернуть ничего.
            names = [name for name in folders if name]
            if names:
                marks = ",".join("?" * len(names))
                where.append(f"t.folder IN ({marks})")
                params += names

        if not include_hidden:
            where.append("t.playable = 1")
        if genre:
            where.append("lower(t.genre) LIKE ?")
            params.append(f"%{genre.lower()}%")
        if bpm_min is not None:
            where.append("t.bpm >= ?")
            params.append(bpm_min)
        if bpm_max is not None:
            where.append("t.bpm <= ?")
            params.append(bpm_max)
        if search:
            where.append("(lower(t.title) LIKE ? OR lower(t.artist) LIKE ? "
                         "OR lower(t.file_name) LIKE ? OR t.rekordbox_id = ?)")
            needle = f"%{search.lower()}%"
            params += [needle, needle, needle, search]

        if where:
            sql.append("WHERE " + " AND ".join(where))
        sql.append("ORDER BY t.artist, t.title")

        rows = self.conn.execute("\n".join(sql), params).fetchall()
        return [row_to_track(r) for r in rows]

    def track_paths(self) -> dict[str, str]:
        """Пути к аудиофайлам всех треков, годных для подбора."""
        rows = self.conn.execute(
            "SELECT rekordbox_id, path FROM tracks WHERE playable = 1"
        ).fetchall()
        return {r["rekordbox_id"]: r["path"] for r in rows}

    def get(self, rekordbox_id: str) -> Track | None:
        row = self.conn.execute(
            f"SELECT t.*, {_ANALYSIS_COLUMNS} FROM tracks t "
            "LEFT JOIN track_analysis a ON a.rekordbox_id = t.rekordbox_id "
            "WHERE t.rekordbox_id = ?",
            (rekordbox_id,),
        ).fetchone()
        return row_to_track(row) if row else None


def row_to_track(row: sqlite3.Row) -> Track:
    columns = set(row.keys())

    def optional(name: str) -> float | None:
        return row[name] if name in columns else None

    return Track(
        track_id=row["rekordbox_id"],
        title=row["title"] or row["file_name"],
        artist=row["artist"] or "",
        bpm=row["bpm"],
        key_raw=row["key_raw"],
        genre=row["genre"] or "",
        rating=row["rating"] or 0,
        play_count=row["play_count"] or 0,
        duration_sec=row["duration_sec"] or 0,
        folder=(row["folder"] or "") if "folder" in columns else "",
        energy_intro=optional("energy_intro"),
        energy_outro=optional("energy_outro"),
        bass_intro=optional("bass_intro"),
        bass_outro=optional("bass_outro"),
        vocal_intro=optional("vocal_intro"),
        vocal_outro=optional("vocal_outro"),
    )
