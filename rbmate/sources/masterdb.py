"""Чтение коллекции из зашифрованной master.db rekordbox.

База открывается строго на чтение через SQLite URI `mode=ro`: это не обещание не
писать, а физический запрет на уровне драйвера. INSERT, UPDATE и DELETE в базу
rekordbox не выполняются ни при каких условиях.

Ключ SQLCipher берём из пакета pyrekordbox, он зашит в код пакета — сеть не нужна.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..errors import DatabaseLockedError, DatabaseNotFoundError, DependencyMissingError
from . import Collection, RawPlaylist, RawTrack

logger = logging.getLogger(__name__)

# BPM в rekordbox хранится целым числом, умноженным на 100: 12345 это 123.45.
BPM_SCALE = 100.0

_TRACKS_SQL = """
SELECT
    ct.ID              AS id,
    ct.FolderPath      AS path,
    ct.Title           AS title,
    ar.Name            AS artist,
    al.Name            AS album,
    ge.Name            AS genre,
    ct.BPM             AS bpm,
    ky.ScaleName       AS key_raw,
    ct.Length          AS duration_sec,
    ct.Rating          AS rating,
    ct.DJPlayCount     AS play_count,
    ct.StockDate       AS date_added,
    ct.Commnt          AS comment,
    ct.Analysed        AS analysed,
    ct.AnalysisDataPath AS analysis_path,
    ct.ImagePath       AS art_path
FROM djmdContent ct
LEFT JOIN djmdArtist ar ON ar.ID = ct.ArtistID
LEFT JOIN djmdAlbum  al ON al.ID = ct.AlbumID
LEFT JOIN djmdGenre  ge ON ge.ID = ct.GenreID
LEFT JOIN djmdKey    ky ON ky.ID = ct.KeyID
WHERE COALESCE(ct.rb_local_deleted, 0) = 0
"""

_PLAYLISTS_SQL = """
SELECT ID, Name FROM djmdPlaylist
WHERE COALESCE(rb_local_deleted, 0) = 0
ORDER BY Name
"""

_PLAYLIST_TRACKS_SQL = """
SELECT PlaylistID, ContentID FROM djmdSongPlaylist
WHERE COALESCE(rb_local_deleted, 0) = 0
ORDER BY PlaylistID, CAST(TrackNo AS INTEGER)
"""


def get_sqlcipher_key() -> str:
    """Возвращает ключ шифрования master.db."""
    try:
        from pyrekordbox.db6.database import BLOB
        from pyrekordbox.utils import deobfuscate
    except ImportError as exc:
        raise DependencyMissingError(
            "Не установлен пакет pyrekordbox, без него не достать ключ базы.",
            "pip install pyrekordbox",
        ) from exc
    return str(deobfuscate(BLOB))


def _connect(db_path: Path) -> Any:
    try:
        import sqlcipher3
    except ImportError as exc:
        raise DependencyMissingError(
            "Не установлен sqlcipher3, без него зашифрованная база не откроется.",
            "На Windows ставится готовыми колёсами: pip install sqlcipher3-wheels",
        ) from exc

    if not db_path.is_file():
        raise DatabaseNotFoundError(
            f"Файл {db_path} не найден.",
            "Проверь путь в конфиге или укажи его флагом --db.",
        )

    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlcipher3.dbapi2.connect(uri, uri=True)
    conn.row_factory = sqlcipher3.dbapi2.Row
    conn.execute(f"PRAGMA key='{get_sqlcipher_key()}'")
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except Exception as exc:
        conn.close()
        raise DatabaseLockedError(
            "Базу не удалось расшифровать.",
            "Обнови pyrekordbox (ключ мог смениться в новой версии rekordbox) "
            "или проверь, что файл не повреждён: pip install -U pyrekordbox",
        ) from exc
    return conn


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


class MasterDbSource:
    """Источник коллекции: зашифрованная база rekordbox."""

    name = "master.db"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def read(self) -> Collection:
        conn = _connect(self.db_path)
        try:
            tracks = [self._row_to_track(row) for row in conn.execute(_TRACKS_SQL)]

            names = {str(r["ID"]): _to_text(r["Name"]) for r in conn.execute(_PLAYLISTS_SQL)}
            buckets: dict[str, list[str]] = {pid: [] for pid in names}
            for row in conn.execute(_PLAYLIST_TRACKS_SQL):
                pid = str(row["PlaylistID"])
                if pid in buckets:
                    buckets[pid].append(str(row["ContentID"]))

            playlists = [RawPlaylist(pid, names[pid], ids) for pid, ids in buckets.items()]
        finally:
            conn.close()

        logger.info("Прочитано %d треков и %d плейлистов", len(tracks), len(playlists))
        return Collection(tracks=tracks, playlists=playlists, source_name=self.name)

    @staticmethod
    def _row_to_track(row: Any) -> RawTrack:
        raw_bpm = _to_int(row["bpm"])
        bpm = raw_bpm / BPM_SCALE if raw_bpm > 0 else None
        return RawTrack(
            rekordbox_id=str(row["id"]),
            path=_to_text(row["path"]),
            title=_to_text(row["title"]),
            artist=_to_text(row["artist"]),
            album=_to_text(row["album"]),
            genre=_to_text(row["genre"]),
            bpm=bpm,
            key_raw=_to_text(row["key_raw"]) or None,
            duration_sec=_to_int(row["duration_sec"]),
            rating=_to_int(row["rating"]),
            play_count=_to_int(row["play_count"]),
            date_added=_to_text(row["date_added"]),
            comment=_to_text(row["comment"]),
            analysed=_to_int(row["analysed"]) != 0,
            analysis_path=_to_text(row["analysis_path"]),
            art_path=_to_text(row["art_path"]),
        )
