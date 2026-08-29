"""Коллекция прямо из папки с музыкой, без rekordbox.

Здесь всё, чего у нас нет в готовом виде, считается самими: темп, тональность,
сетка, энергия. Точность заметно ниже, чем у rekordbox, и это записано в данные —
у каждого трека остаётся отметка, насколько ему можно верить.

Если rekordbox есть, пользоваться надо им. Эта ветка для случая, когда музыка просто
лежит в папке.
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

from ..audio import AudioDecodeError, decode, ffmpeg_path, no_console
from ..detect import SAMPLE_RATE, Detected, analyse
from . import Collection, RawPlaylist, RawTrack

logger = logging.getLogger(__name__)

AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".flac", ".aiff", ".aif", ".ogg", ".wma", ".aac"}

# Файлы, которые выглядят как музыка, но ею не являются.
#
# «._Название.mp3» — это служебные файлы macOS. Они появляются, когда музыку
# копировали на флешку или сетевой диск с мака: рядом с каждым треком ложится
# четырёхкилобайтный двойник с теми же именем и расширением. Аудио внутри нет.
APPLE_DOUBLE_PREFIX = "._"
JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}
# Меньше этого в аудиофайле не бывает даже у самого короткого лупа.
MIN_FILE_BYTES = 32 * 1024

# Имена файлов вида «Исполнитель - Название». Разделителем бывает и дефис, и тире.
_NAME_SPLIT = re.compile(r"\s+[-–—]\s+")
# Мусор, который вечно тащится из названий скачанных файлов.
_NOISE = re.compile(
    r"\s*[\(\[](official|lyric|visualizer|audio|video|hd|4k|extended mix|"
    r"radio edit|free download)[^\)\]]*[\)\]]",
    re.IGNORECASE,
)


def is_junk(path: Path) -> bool:
    """Служебный файл, который только притворяется музыкой."""
    if path.name.startswith(APPLE_DOUBLE_PREFIX):
        return True
    if path.name.lower() in JUNK_NAMES:
        return True
    try:
        return path.stat().st_size < MIN_FILE_BYTES
    except OSError:
        return True


def is_audio(path: Path) -> bool:
    """Похоже ли на аудио по расширению. На диск не смотрит."""
    return path.suffix.lower() in AUDIO_SUFFIXES


def walk_audio(root: Path) -> Iterator[Path]:
    """Все настоящие аудиофайлы в папке и подпапках, в предсказуемом порядке."""
    for path in sorted(root.rglob("*")):
        if path.is_file() and is_audio(path) and not is_junk(path):
            yield path


def read_tags(path: Path) -> dict[str, str]:
    """Теги из файла через ffmpeg.

    Отдельной библиотеки для тегов не берём: ffmpeg уже лежит рядом ради
    декодирования и читает метаданные всех форматов, которые нам встречаются.
    """
    try:
        result = subprocess.run(
            [ffmpeg_path(), "-nostdin", "-loglevel", "quiet", "-i", str(path),
             "-f", "ffmetadata", "-"],
            capture_output=True,
            check=False,
            timeout=20,
            creationflags=no_console(),
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    tags: dict[str, str] = {}
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        if "=" in line and not line.startswith(";"):
            name, _, value = line.partition("=")
            tags[name.strip().lower()] = value.strip()
    return tags


def clean(text: str) -> str:
    return _NOISE.sub("", text).strip(" -–—_")


def name_from_path(path: Path) -> tuple[str, str]:
    """Исполнитель и название из имени файла, когда тегов нет."""
    stem = clean(path.stem.replace("_", " "))
    parts = _NAME_SPLIT.split(stem, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        return parts[0].strip(), parts[1].strip()
    return "", stem


def describe(path: Path) -> tuple[str, str]:
    """Исполнитель и название: сначала теги, потом имя файла."""
    tags = read_tags(path)
    artist = clean(tags.get("artist", ""))
    title = clean(tags.get("title", ""))
    if title:
        return artist, title
    return name_from_path(path)


def track_id_for(path: Path, root: Path) -> str:
    """Устойчивый идентификатор: путь относительно корня папки.

    Не хэш содержимого: файл могут перекодировать, а трек останется тем же. И не
    порядковый номер: он поедет, как только в папку добавят новый файл.
    """
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = Path(path.name)
    return "folder:" + relative.as_posix()


class FolderSource:
    """Источник коллекции: обычная папка с музыкой."""

    name = "папка с музыкой"

    def __init__(
        self,
        root: Path,
        analyse_audio: bool = True,
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> None:
        self.root = Path(root)
        self.analyse_audio = analyse_audio
        self.on_progress = on_progress
        # Нечитаемые файлы копим и показываем одним списком в конце. Сыпать
        # предупреждения поверх полосы прогресса — значит пугать человека там,
        # где обычно ничего страшного не произошло.
        self.unreadable: list[tuple[Path, str]] = []

    def read(self) -> Collection:
        if not self.root.is_dir():
            from ..errors import RbmateError

            raise RbmateError(
                f"Папка {self.root} не найдена.",
                "Проверь путь. В нём не должно быть кавычек и лишних пробелов.",
            )

        files = list(walk_audio(self.root))
        tracks: list[RawTrack] = []
        # Плейлист на каждую подпапку: обычно люди уже разложили музыку по смыслу,
        # и эта раскладка полезнее любой придуманной нами.
        folders: dict[str, list[str]] = {}

        for index, path in enumerate(files, 1):
            if self.on_progress:
                self.on_progress(index, len(files), path.name)

            artist, title = describe(path)
            track_id = track_id_for(path, self.root)
            track = RawTrack(
                rekordbox_id=track_id,
                path=str(path).replace("\\", "/"),
                title=title or path.stem,
                artist=artist,
                genre="",
                analysed=False,
            )

            if self.analyse_audio:
                detected = self._analyse(path)
                if detected is None:
                    self.unreadable.append((path, "не читается"))
                if detected is not None:
                    track.bpm = detected.bpm
                    track.key_raw = detected.key_raw
                    track.duration_sec = int(detected.duration_sec)
                    track.analysed = detected.ok
                    track.detected = detected

            tracks.append(track)
            parent = path.parent.relative_to(self.root).as_posix() or self.root.name
            folders.setdefault(parent, []).append(track_id)

        playlists = [
            RawPlaylist(playlist_id=f"folder:{name}", name=name, track_ids=ids)
            for name, ids in sorted(folders.items())
        ]
        logger.info("Прочитано %d файлов из %s", len(tracks), self.root)
        return Collection(tracks=tracks, playlists=playlists, source_name=self.name)

    @staticmethod
    def _analyse(path: Path) -> Detected | None:
        try:
            samples = decode(path, sample_rate=SAMPLE_RATE, channels=1)[0]
        except AudioDecodeError as exc:
            logger.debug("Не читается %s: %s", path.name, exc)
            return None
        try:
            return analyse(samples)
        except Exception as exc:  # анализ не должен ронять весь скан
            logger.debug("Не разобрался с %s: %s", path.name, exc)
            return None

    def duplicates_of(self, path: Path) -> list[Path]:
        """Файлы с тем же именем в других папках.

        Битые файлы почти всегда оказываются лишней копией трека, который целым
        лежит где-то ещё. Об этом стоит сказать: тогда человеку не надо ничего
        искать заново.
        """
        return [
            other
            for other in walk_audio(self.root)
            if other.name == path.name and other != path
        ]
