"""Тесты выгрузки в XML для rekordbox."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rbmate.analysis import Section, TrackAnalysis
from rbmate.anlz import CHORUS, INTRO, OUTRO
from rbmate.rbexport import (
    MARK_PREFIX,
    MEMORY_CUE,
    build_document,
    location_url,
    marks_for,
    write_document,
)
from rbmate.scoring import Track
from rbmate.sources.xml import XmlSource

BAR = 2.0


def make_analysis(bars: int = 120) -> TrackAnalysis:
    analysis = TrackAnalysis(
        grid_bpm=120.0, bar_sec=BAR, first_downbeat_sec=0.0, total_bars=bars
    )
    analysis.sections = [
        Section(0.0, 16 * BAR, 1, 16, INTRO),
        Section(16 * BAR, 96 * BAR, 65, 80, CHORUS),
        Section(96 * BAR, bars * BAR, 385, bars - 96, OUTRO),
    ]
    analysis.intro = analysis.sections[0]
    analysis.outro = analysis.sections[2]
    return analysis


def make_track(track_id: str = "1") -> Track:
    return Track(
        track_id=track_id, title="Название", artist="Исполнитель", bpm=124.0,
        key_raw="Am", genre="House", duration_sec=240,
    )


# --- пути ---------------------------------------------------------------


@pytest.mark.parametrize(
    "path,expected",
    [
        ("C:/Music/a.mp3", "file://localhost/C%3A/Music/a.mp3"),
        ("C:\\Music\\a.mp3", "file://localhost/C%3A/Music/a.mp3"),
        ("/home/dj/a.mp3", "file://localhost/home/dj/a.mp3"),
    ],
)
def test_location_url(path: str, expected: str) -> None:
    assert location_url(path) == expected


def test_location_url_encodes_spaces_and_cyrillic() -> None:
    url = location_url("C:/Музыка/мой трек.mp3")
    assert " " not in url
    assert "Музыка" not in url


# --- метки --------------------------------------------------------------


def test_marks_cover_the_useful_points() -> None:
    marks = marks_for(make_analysis())
    names = [m.get("Name") for m in marks]
    assert len(marks) == 3
    assert all(name.startswith(MARK_PREFIX) for name in names)
    assert any("выводить" in name for name in names)
    assert any("интро" in name for name in names)
    assert any("припев" in name for name in names)


def test_marks_are_hot_cues_by_default() -> None:
    """Метка памяти на волне — безымянный треугольник, их не отличить друг от друга.

    Горячая подписана буквой, покрашена и попадает в список HOT CUE со временем.
    Поэтому по умолчанию выгружаются именно горячие.
    """
    marks = marks_for(make_analysis())
    assert [m.get("Num") for m in marks] == ["0", "1", "2"]
    assert all(m.get("Red") for m in marks)


def test_hot_cues_go_in_order_of_time() -> None:
    """A должна быть самой ранней: буквы читаются как порядок по треку."""
    marks = marks_for(make_analysis())
    starts = [float(m.get("Start", "0")) for m in marks]
    assert starts == sorted(starts)


def test_memory_cues_are_still_available() -> None:
    """Горячие метки затирают свои, поэтому старый способ никуда не делся."""
    marks = marks_for(make_analysis(), hot_cues=False)
    assert all(m.get("Num") == MEMORY_CUE for m in marks)
    # У метки памяти цвета нет: его негде показать.
    assert all(m.get("Red") is None for m in marks)


def test_hot_cues_never_overflow_the_eight_slots() -> None:
    analysis = make_analysis()
    analysis.sections = [
        Section(float(i * 10), float(i * 10 + 5), i * 4 + 1, 4, CHORUS)
        for i in range(20)
    ]
    marks = marks_for(analysis)
    assert len(marks) <= 8
    assert all(0 <= int(m.get("Num", "0")) < 8 for m in marks)


def test_marks_are_signed_so_they_can_be_told_apart() -> None:
    assert all(m.get("Name", "").startswith(MARK_PREFIX) for m in marks_for(make_analysis()))


def test_marks_positions_are_never_negative() -> None:
    analysis = make_analysis()
    analysis.sections[0] = Section(-5.0, -1.0, 1, 2, INTRO)
    analysis.intro = analysis.sections[0]
    assert all(float(m.get("Start", "0")) >= 0 for m in marks_for(analysis))


def test_analysis_without_structure_gives_no_marks() -> None:
    assert marks_for(TrackAnalysis()) == []


# --- документ -----------------------------------------------------------


def test_document_has_the_rekordbox_shape() -> None:
    root, stats = build_document([(make_track(), "C:/Music/a.mp3", make_analysis())])
    assert root.tag == "DJ_PLAYLISTS"
    assert root.find("PRODUCT") is not None
    assert root.find("COLLECTION").get("Entries") == "1"
    assert stats.tracks == 1
    assert stats.marks == 3


def test_track_carries_only_what_is_needed_to_recognise_it() -> None:
    root, _ = build_document([(make_track(), "C:/Music/a.mp3", make_analysis())])
    track = root.find("COLLECTION/TRACK")
    assert track.get("Name") == "Название"
    assert track.get("Artist") == "Исполнитель"
    assert track.get("Location")


def test_tempo_and_key_are_not_exported() -> None:
    """При импорте rekordbox спрашивает «загрузить теги?» и берёт всё, что найдёт.

    Темп без сетки битов он может достроить сам, и вместо аккуратной сетки его же
    анализа выйдет ровная по среднему BPM. Данные эти пришли из самого rekordbox,
    возвращать их обратно незачем, а испортить чужой анализ — легко.
    """
    root, _ = build_document([(make_track(), "C:/Music/a.mp3", make_analysis())])
    track = root.find("COLLECTION/TRACK")
    assert track.get("AverageBpm") is None
    assert track.get("Tonality") is None
    assert track.get("Genre") is None


def test_folder_ids_become_numbers() -> None:
    """rekordbox ждёт в TrackID число. Со строкой метки молча не приезжают."""
    from rbmate.rbexport import xml_track_id

    track = make_track("folder:AfroHouse/Название трека.mp3")
    root, _ = build_document([(track, "C:/Music/a.mp3", make_analysis())],
                             playlists=[("сессия", [track.track_id])])
    element = root.find("COLLECTION/TRACK")
    assert element.get("TrackID").isdigit()
    # Плейлист ссылается на тот же самый номер, иначе ссылка повиснет.
    assert root.find("PLAYLISTS/NODE/NODE/TRACK").get("Key") == element.get("TrackID")
    # Число устойчиво: повторная выгрузка не переименует трек.
    assert xml_track_id(track.track_id) == element.get("TrackID")
    assert xml_track_id("12345") == "12345"


def test_empty_artist_is_not_written_at_all() -> None:
    """Пустое значение затёрло бы то, что у rekordbox уже есть."""
    track = make_track()
    track.artist = ""
    root, _ = build_document([(track, "C:/Music/a.mp3", None)])
    assert root.find("COLLECTION/TRACK").get("Artist") is None


def test_marks_can_be_switched_off() -> None:
    _, stats = build_document(
        [(make_track(), "C:/Music/a.mp3", make_analysis())], with_marks=False
    )
    assert stats.marks == 0


def test_track_without_analysis_still_exports() -> None:
    root, stats = build_document([(make_track(), "C:/Music/a.mp3", None)])
    assert stats.tracks == 1
    assert stats.marks == 0
    assert root.find("COLLECTION/TRACK") is not None


def test_playlist_keeps_the_order() -> None:
    entries = [(make_track(str(i)), f"C:/Music/{i}.mp3", None) for i in (1, 2, 3)]
    root, stats = build_document(entries, playlists=[("сессия 7", ["3", "1", "2"])])

    node = root.find("PLAYLISTS/NODE/NODE")
    assert node.get("Name") == "сессия 7"
    assert [t.get("Key") for t in node.findall("TRACK")] == ["3", "1", "2"]
    assert stats.playlists == 1


def test_document_without_playlists_is_still_valid() -> None:
    root, stats = build_document([(make_track(), "C:/Music/a.mp3", None)])
    assert root.find("PLAYLISTS/NODE").get("Count") == "0"
    assert stats.playlists == 0


# --- файл ---------------------------------------------------------------


def test_written_file_parses_back(tmp_path: Path) -> None:
    root, _ = build_document([(make_track(), "C:/Music/a.mp3", make_analysis())])
    path = tmp_path / "out" / "rbmate.xml"
    write_document(root, path)

    assert path.is_file()
    parsed = ET.parse(path).getroot()
    assert parsed.tag == "DJ_PLAYLISTS"


def test_written_file_is_read_by_our_own_xml_source(tmp_path: Path) -> None:
    """Круг замкнулся: что выгрузили, то и читается обратно тем же кодом."""
    entries = [(make_track("42"), "C:/Music/a.mp3", make_analysis())]
    root, _ = build_document(entries, playlists=[("сессия 1", ["42"])])
    path = tmp_path / "rbmate.xml"
    write_document(root, path)

    collection = XmlSource(path).read()
    assert len(collection.tracks) == 1
    track = collection.tracks[0]
    assert track.rekordbox_id == "42"
    assert track.title == "Название"
    assert track.path == "C:/Music/a.mp3"
    assert collection.playlists[0].track_ids == ["42"]


def test_cyrillic_paths_survive_the_round_trip(tmp_path: Path) -> None:
    source_path = "C:/Users/Кирк/Music/трек с пробелами.mp3"
    root, _ = build_document([(make_track(), source_path, None)])
    path = tmp_path / "rbmate.xml"
    write_document(root, path)

    assert XmlSource(path).read().tracks[0].path == source_path
