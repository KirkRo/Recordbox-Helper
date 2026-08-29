"""Общий интерфейс источника коллекции.

Источников два: зашифрованная master.db и запасной экспорт в XML. Логика скоринга
не должна знать, откуда пришли данные, поэтому оба источника отдают один и тот же
`RawTrack`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class RawTrack:
    """Трек в том виде, в каком его отдал источник, до нормализации в кэше."""

    rekordbox_id: str
    path: str
    title: str
    artist: str = ""
    album: str = ""
    genre: str = ""
    bpm: float | None = None
    key_raw: str | None = None
    duration_sec: int = 0
    rating: int = 0
    play_count: int = 0
    date_added: str = ""
    comment: str = ""
    analysed: bool = False
    # Путь к файлам анализа rekordbox относительно каталога share, вида
    # /PIONEER/USBANLZ/xxx/yyy/ANLZ0000.DAT. В XML-экспорте его нет.
    analysis_path: str = ""
    # Путь к обложке относительно того же каталога share, вида
    # /PIONEER/Artwork/xxx/yyy/artwork.jpg. Есть не у всех треков и не у всех
    # источников: XML-экспорт обложек не отдаёт.
    art_path: str = ""
    # Результат собственного разбора звука. Заполняется только источником-папкой,
    # где взять готовый анализ неоткуда. Тип свободный, чтобы этот модуль не зависел
    # от detect: интерфейс источника должен оставаться простым.
    detected: object | None = None

    @property
    def file_name(self) -> str:
        return self.path.replace("\\", "/").rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        """Имя папки, в которой лежит файл. Не весь путь — только последняя часть.

        Диджей раскладывает музыку по папкам осмысленно: «AfroHouse», «Разогрев»,
        «Новый год». Это готовая группировка, и она не совпадает с плейлистами
        rekordbox — трек может лежать в одной папке и быть в трёх плейлистах сразу.
        """
        parts = self.path.replace("\\", "/").rstrip("/").rsplit("/", 2)
        return parts[-2] if len(parts) >= 2 else ""


@dataclass
class RawPlaylist:
    playlist_id: str
    name: str
    track_ids: list[str] = field(default_factory=list)


@dataclass
class Collection:
    tracks: list[RawTrack]
    playlists: list[RawPlaylist] = field(default_factory=list)
    source_name: str = ""


class CollectionSource(Protocol):
    """Любой источник коллекции умеет одно: отдать всё разом."""

    name: str

    def read(self) -> Collection: ...


__all__ = ["Collection", "CollectionSource", "RawPlaylist", "RawTrack"]
