"""Тесты слоя чтения коллекции. Работают на фикстурах, живую базу не трогают."""

from __future__ import annotations

from pathlib import Path

import pytest

from rbmate.errors import DatabaseNotFoundError
from rbmate.sources.masterdb import MasterDbSource
from rbmate.sources.xml import XmlSource, _location_to_path


def test_masterdb_reads_tracks(master_db: Path) -> None:
    collection = MasterDbSource(master_db).read()
    ids = {t.rekordbox_id for t in collection.tracks}
    # Трек 7 помечен rb_local_deleted и не должен приезжать.
    assert ids == {"1", "2", "3", "4", "5", "6"}
    assert collection.source_name == "master.db"


def test_masterdb_scales_bpm(master_db: Path) -> None:
    tracks = {t.rekordbox_id: t for t in MasterDbSource(master_db).read().tracks}
    assert tracks["1"].bpm == pytest.approx(128.0)
    assert tracks["3"].bpm == pytest.approx(90.0)
    # BPM = 0 означает «не посчитан», а не «ноль ударов в минуту».
    assert tracks["4"].bpm is None


def test_masterdb_joins_lookup_tables(master_db: Path) -> None:
    tracks = {t.rekordbox_id: t for t in MasterDbSource(master_db).read().tracks}
    assert tracks["1"].artist == "Artist One"
    assert tracks["1"].genre == "House"
    assert tracks["1"].key_raw == "Am"
    assert tracks["3"].genre == ""


def test_masterdb_reads_playlists(master_db: Path) -> None:
    collection = MasterDbSource(master_db).read()
    assert len(collection.playlists) == 1
    playlist = collection.playlists[0]
    assert playlist.name == "Night Set"
    assert playlist.track_ids == ["1", "2"]


def test_masterdb_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(DatabaseNotFoundError):
        MasterDbSource(tmp_path / "nope.db").read()


def test_masterdb_opens_read_only(master_db: Path) -> None:
    """Запись в базу rekordbox должна быть невозможна физически."""
    import sqlcipher3

    from rbmate.sources.masterdb import _connect

    conn = _connect(master_db)
    try:
        with pytest.raises(sqlcipher3.dbapi2.OperationalError):
            conn.execute("DELETE FROM djmdContent")
    finally:
        conn.close()


def test_file_name_extracted_from_path(master_db: Path) -> None:
    tracks = {t.rekordbox_id: t for t in MasterDbSource(master_db).read().tracks}
    assert tracks["1"].file_name == "alpha.mp3"


# --- XML ----------------------------------------------------------------


@pytest.mark.parametrize(
    "location,expected",
    [
        ("file://localhost/C:/Music/a.mp3", "C:/Music/a.mp3"),
        ("file:///C:/Music/a.mp3", "C:/Music/a.mp3"),
        ("file://localhost/C:/Music/a%20b.mp3", "C:/Music/a b.mp3"),
        ("", ""),
    ],
)
def test_location_decoding(location: str, expected: str) -> None:
    assert _location_to_path(location) == expected


def test_xml_reads_tracks(rekordbox_xml: Path) -> None:
    collection = XmlSource(rekordbox_xml).read()
    assert [t.rekordbox_id for t in collection.tracks] == ["1", "2"]
    assert collection.tracks[0].path == "C:/Music/Set/alpha one.mp3"
    assert collection.tracks[0].bpm == pytest.approx(128.0)
    assert collection.tracks[0].key_raw == "Am"


def test_xml_converts_rating_scale(rekordbox_xml: Path) -> None:
    """В XML рейтинг идёт шагами по 51, наружу отдаём привычные звёзды."""
    tracks = {t.rekordbox_id: t for t in XmlSource(rekordbox_xml).read().tracks}
    assert tracks["2"].rating == 4
    assert tracks["1"].rating == 0


def test_xml_reads_playlists(rekordbox_xml: Path) -> None:
    playlists = XmlSource(rekordbox_xml).read().playlists
    assert len(playlists) == 1
    assert playlists[0].name == "Night Set"
    assert playlists[0].track_ids == ["1", "2"]


def test_xml_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(DatabaseNotFoundError):
        XmlSource(tmp_path / "nope.xml").read()


def test_both_sources_produce_same_shape(master_db: Path, rekordbox_xml: Path) -> None:
    """Скоринг не должен замечать, откуда пришли данные."""
    from_db = {t.rekordbox_id: t for t in MasterDbSource(master_db).read().tracks}
    from_xml = {t.rekordbox_id: t for t in XmlSource(rekordbox_xml).read().tracks}
    for track_id in ("1", "2"):
        assert from_db[track_id].title == from_xml[track_id].title
        assert from_db[track_id].bpm == pytest.approx(from_xml[track_id].bpm)
        assert from_db[track_id].key_raw == from_xml[track_id].key_raw
