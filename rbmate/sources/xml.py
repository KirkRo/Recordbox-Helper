"""Запасной источник: экспорт коллекции в XML.

Нужен, если master.db не открывается — сменился ключ шифрования, не встал
sqlcipher, база на другой машине. Пользователь делает File, Export Collection in
xml format, а мы читаем результат. Наружу отдаётся тот же `Collection`, поэтому
скоринг разницы не замечает.
"""

from __future__ import annotations

import logging
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import DatabaseNotFoundError
from . import Collection, RawPlaylist, RawTrack

logger = logging.getLogger(__name__)

# В XML rekordbox рейтинг хранится не звёздами, а шагами по 51: 0, 51, ... 255.
XML_RATING_STEP = 51


def _location_to_path(location: str) -> str:
    """Превращает file://localhost/C:/Music/a.mp3 в C:/Music/a.mp3."""
    if not location:
        return ""
    text = urllib.parse.unquote(location)
    for prefix in ("file://localhost/", "file:///", "file://"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    return text


def _to_int(value: str | None, default: int = 0) -> int:
    try:
        return int(float(value)) if value else default
    except (TypeError, ValueError):
        return default


class XmlSource:
    """Источник коллекции: файл экспорта rekordbox.xml."""

    name = "rekordbox.xml"

    def __init__(self, xml_path: Path) -> None:
        self.xml_path = xml_path

    def read(self) -> Collection:
        if not self.xml_path.is_file():
            raise DatabaseNotFoundError(
                f"Файл {self.xml_path} не найден.",
                "В rekordbox выбери File, Export Collection in xml format, "
                "затем укажи путь флагом --xml.",
            )

        root = ET.parse(self.xml_path).getroot()
        tracks = [self._parse_track(node) for node in root.iterfind("./COLLECTION/TRACK")]
        playlists = list(self._parse_playlists(root))

        logger.info("Прочитано %d треков и %d плейлистов из XML", len(tracks), len(playlists))
        return Collection(tracks=tracks, playlists=playlists, source_name=self.name)

    @staticmethod
    def _parse_track(node: ET.Element) -> RawTrack:
        get = node.get
        bpm_text = get("AverageBpm")
        try:
            bpm = float(bpm_text) if bpm_text else None
        except ValueError:
            bpm = None
        if bpm is not None and bpm <= 0:
            bpm = None

        # Rating в XML идёт шагами по 51, приводим к привычным пяти звёздам.
        rating = _to_int(get("Rating")) // XML_RATING_STEP

        return RawTrack(
            rekordbox_id=get("TrackID") or "",
            path=_location_to_path(get("Location") or ""),
            title=get("Name") or "",
            artist=get("Artist") or "",
            album=get("Album") or "",
            genre=get("Genre") or "",
            bpm=bpm,
            key_raw=get("Tonality") or None,
            duration_sec=_to_int(get("TotalTime")),
            rating=rating,
            play_count=_to_int(get("PlayCount")),
            date_added=get("DateAdded") or "",
            comment=get("Comments") or "",
            analysed=bpm is not None,
        )

    @staticmethod
    def _parse_playlists(root: ET.Element) -> list[RawPlaylist]:
        result: list[RawPlaylist] = []

        def walk(node: ET.Element, prefix: str) -> None:
            for child in node.findall("NODE"):
                name = child.get("Name") or ""
                full = f"{prefix}/{name}" if prefix else name
                if child.get("Type") == "1":  # 1 — плейлист, 0 — папка
                    ids = [t.get("Key") or "" for t in child.findall("TRACK")]
                    result.append(RawPlaylist(full, name, [i for i in ids if i]))
                else:
                    walk(child, full)

        root_node = root.find("./PLAYLISTS")
        if root_node is not None:
            walk(root_node, "")
        return result
