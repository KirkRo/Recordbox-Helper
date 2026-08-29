"""Возврат наработанного в rekordbox через XML.

Это единственный путь, которым rbmate что-то отдаёт обратно, и он односторонний:
пишется отдельный файл, а `master.db` не трогается никогда. Файл подключается в
rekordbox вручную: настройки, вкладка «Дополнит.», раздел «База данных», строка
«Файл rekordbox xml». Панель Bridge из rekordbox 5 к делу отношения не имеет —
в седьмой версии дерево слева включается галочкой «Display rekordbox xml» на
вкладке «Просмотр».

Что уезжает обратно. Точки сведения, посчитанные rbmate, становятся обычными
метками памяти на волне: видно прямо в rekordbox, где начинается аутро и где
кончается разгон. Плюс, если попросить, плейлист сыгранной сессии в том порядке,
в каком треки шли.

Метки rbmate помечены в названии, чтобы их всегда можно было отличить от своих.
"""

from __future__ import annotations

import hashlib
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from xml.dom import minidom

from . import __version__
from .analysis import TrackAnalysis
from .scoring import Track

MARK_PREFIX = "rbmate"
# Тип 0 — обычная точка. Num -1 означает метку памяти, 0..7 — горячие метки A..H.
MEMORY_CUE = "-1"
# Сколько горячих меток есть у деки: A..H.
HOT_CUE_SLOTS = 8

# Цвета из палитры rekordbox. Метка памяти рисуется одинаковым треугольником и
# без подписи — на волне их не различить. Горячая метка подписана буквой и
# покрашена, поэтому по умолчанию выгружаем именно их.
COLOUR_GREEN = (40, 226, 20)
COLOUR_PURPLE = (180, 50, 255)
COLOUR_ORANGE = (224, 100, 27)


def xml_track_id(track_id: str) -> str:
    """Идентификатор трека в формате, который принимает rekordbox: число.

    У треков из rekordbox идентификатор и так числовой. А вот в режиме папки он
    выглядит как `folder:AfroHouse/Название.mp3`, и такой rekordbox не берёт:
    в его XML `TrackID` — число, по нему же плейлисты ссылаются на треки. Файл
    при этом открывается без ошибок, треки в дереве видны и даже опознаются как
    уже имеющиеся в коллекции — а метки молча не приезжают.

    Поэтому нечисловой идентификатор превращаем в устойчивое число: одна и та же
    строка всегда даёт одно и то же значение, и повторная выгрузка не ломает
    ссылки из плейлистов.
    """
    if track_id.isdigit():
        return track_id
    digest = hashlib.sha1(track_id.encode("utf-8")).digest()
    # Тридцать один бит: заведомо влезает в знаковое 32-битное целое и не ноль.
    return str(int.from_bytes(digest[:4], "big") % 0x7FFFFFFF + 1)


@dataclass
class ExportStats:
    tracks: int = 0
    marks: int = 0
    playlists: int = 0
    skipped: int = 0


def location_url(path: str) -> str:
    """Путь к файлу в том виде, в каком его ждёт rekordbox."""
    normalized = str(path).replace("\\", "/")
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    return "file://localhost" + urllib.parse.quote(normalized)


@dataclass
class Point:
    """Точка трека, которую rbmate хочет показать в rekordbox."""

    name: str
    start_sec: float
    colour: tuple[int, int, int]


def _mark(point: Point, num: str) -> ET.Element:
    element = ET.Element("POSITION_MARK")
    element.set("Name", point.name)
    element.set("Type", "0")
    element.set("Start", f"{max(0.0, point.start_sec):.3f}")
    element.set("Num", num)
    if num != MEMORY_CUE:
        # Цвет есть только у горячих меток: у меток памяти его негде показать.
        red, green, blue = point.colour
        element.set("Red", str(red))
        element.set("Green", str(green))
        element.set("Blue", str(blue))
    return element


def points_for(analysis: TrackAnalysis) -> list[Point]:
    """Точки трека по порядку времени.

    Порядок именно временной, а не по важности: горячие метки раскладываются по
    буквам A, B, C, и диджею проще, когда A — самая ранняя, а не когда буквы
    расставлены по какой-то внутренней логике программы.
    """
    points: list[Point] = []

    if analysis.intro is not None:
        points.append(
            Point(
                f"{MARK_PREFIX}: конец интро ({analysis.intro.bars} т)",
                analysis.intro.end_sec,
                COLOUR_GREEN,
            )
        )

    # Начало последнего припева — самое частое место, куда хочется прыгнуть.
    chorus = [s for s in analysis.sections if s.kind == "chorus"]
    if chorus:
        points.append(
            Point(f"{MARK_PREFIX}: последний припев", chorus[-1].start_sec, COLOUR_PURPLE)
        )

    mix_out = analysis.mix_out_sec
    if mix_out is not None:
        points.append(Point(f"{MARK_PREFIX}: отсюда выводить", mix_out, COLOUR_ORANGE))

    points.sort(key=lambda p: p.start_sec)
    return points


def marks_for(analysis: TrackAnalysis, hot_cues: bool = True) -> list[ET.Element]:
    """Метки, которые rbmate знает про трек и которых нет в rekordbox.

    Горячими метками по умолчанию: метка памяти рисуется безымянным треугольником,
    и на волне их не отличить друг от друга. Горячая подписана буквой, покрашена и
    попадает в список HOT CUE, где рядом стоит время.
    """
    points = points_for(analysis)
    if not hot_cues:
        return [_mark(point, MEMORY_CUE) for point in points]
    return [
        _mark(point, str(slot))
        for slot, point in enumerate(points[:HOT_CUE_SLOTS])
    ]


def track_element(
    track: Track,
    path: str,
    analysis: TrackAnalysis | None,
    with_marks: bool = True,
    hot_cues: bool = True,
) -> ET.Element:
    """Трек в XML: ровно столько, сколько нужно, чтобы rekordbox его узнал.

    Темп, тональность и жанр сюда намеренно не пишутся. При импорте rekordbox
    спрашивает «загрузить информацию тегов?», и если ответить «да», он берёт из
    файла всё, что в нём есть. Темп без сетки битов он может достроить сам — и
    вместо аккуратной сетки, посчитанной его же анализом, получится ровная по
    среднему BPM. Портить чужой анализ ради данных, которые и так пришли из
    rekordbox, незачем: нам от импорта нужны только метки.

    Совпадение с уже имеющимся треком идёт по `Location`, то есть по пути к файлу.
    Имя и исполнитель нужны лишь для того, чтобы в дереве было видно, что тащишь.
    """
    element = ET.Element("TRACK")
    element.set("TrackID", xml_track_id(track.track_id))
    element.set("Name", track.title)
    if track.artist:
        # Пустое значение не пишем вовсе: у rekordbox оно затёрло бы своё.
        element.set("Artist", track.artist)
    element.set("Location", location_url(path))
    element.set("TotalTime", str(int(track.duration_sec)))

    if with_marks and analysis is not None:
        for mark in marks_for(analysis, hot_cues=hot_cues):
            element.append(mark)
    return element


def build_document(
    entries: list[tuple[Track, str, TrackAnalysis | None]],
    playlists: list[tuple[str, list[str]]] | None = None,
    with_marks: bool = True,
    hot_cues: bool = True,
) -> tuple[ET.Element, ExportStats]:
    """Собирает дерево XML в формате rekordbox."""
    stats = ExportStats()
    root = ET.Element("DJ_PLAYLISTS")
    root.set("Version", "1.0.0")

    product = ET.SubElement(root, "PRODUCT")
    product.set("Name", "rbmate")
    product.set("Version", __version__)
    product.set("Company", "rbmate")

    collection = ET.SubElement(root, "COLLECTION")
    for track, path, analysis in entries:
        element = track_element(
            track, path, analysis, with_marks=with_marks, hot_cues=hot_cues
        )
        stats.marks += len(element.findall("POSITION_MARK"))
        collection.append(element)
        stats.tracks += 1
    collection.set("Entries", str(stats.tracks))

    playlists_node = ET.SubElement(root, "PLAYLISTS")
    root_node = ET.SubElement(playlists_node, "NODE")
    root_node.set("Type", "0")
    root_node.set("Name", "ROOT")

    for name, track_ids in playlists or []:
        node = ET.SubElement(root_node, "NODE")
        node.set("Name", name)
        node.set("Type", "1")
        node.set("KeyType", "0")
        node.set("Entries", str(len(track_ids)))
        for track_id in track_ids:
            child = ET.SubElement(node, "TRACK")
            child.set("Key", xml_track_id(track_id))
        stats.playlists += 1

    root_node.set("Count", str(stats.playlists))
    return root, stats


def write_document(root: ET.Element, path: Path) -> None:
    """Пишет XML с отступами: файл вполне могут открыть глазами."""
    raw = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(raw).toprettyxml(indent="  ", encoding="UTF-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pretty)
