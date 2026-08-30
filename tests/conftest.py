"""Фикстуры для тестов слоя чтения. Живая база пользователя в тестах не участвует."""

# Тесты идут с лицензией, если не сказано иначе. Иначе каждый тест платной части
# пришлось бы обвешивать ключом, а проверяем мы в них не оплату, а работу. Сам
# отказ без ключа проверяется отдельно, в tests/test_licence.py, где эта фикстура
# отключается меткой `free_version`.

from __future__ import annotations

from pathlib import Path

import pytest

from rbmate.sources import Collection, RawPlaylist, RawTrack


@pytest.fixture(autouse=True)
def never_touch_the_real_config(tmp_path_factory, monkeypatch):
    """Ни один тест не имеет права тронуть настоящие настройки и кэш.

    Это не перестраховка, а следствие дважды сломанного. Сначала тест мастера
    дёргал `/api/wizard`, тот звал `save_config`, и настройки пользователя
    уезжали в файл с путями во временную папку pytest. Потом тест «забыть всё»
    удалил настоящий `config.json` целиком: `webapi` связал `config_path` при
    импорте, и подмена самой функции его не достала.

    Поэтому подменяется не функция, а переменные среды, из которых путь
    считается. Так во временную папку уезжает любой способ до него добраться:
    прямой импорт, вызов через модуль, даже отдельный процесс. Гоняться за
    каждым новым местом, где кто-то напишет `from .config import config_path`,
    бесполезно — однажды не догонишь.
    """
    home = tmp_path_factory.mktemp("home")
    for name in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(home))
    # На случай системы, где этих переменных нет и путь считается от дома.
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


# Схема повторяет реальную master.db rekordbox 7.2.18 в той части, которую читает
# rbmate: только нужные колонки плюс rb_local_deleted.
_FIXTURE_SCHEMA = """
CREATE TABLE djmdContent (
    ID VARCHAR(255) PRIMARY KEY, FolderPath VARCHAR(255), Title VARCHAR(255),
    ArtistID VARCHAR(255), AlbumID VARCHAR(255), GenreID VARCHAR(255),
    BPM INTEGER, KeyID VARCHAR(255), Length INTEGER, Rating INTEGER,
    DJPlayCount INTEGER, StockDate VARCHAR(255), Commnt TEXT,
    Analysed INTEGER, AnalysisDataPath VARCHAR(255), ImagePath VARCHAR(255),
    rb_local_deleted TINYINT(1) DEFAULT 0
);
CREATE TABLE djmdArtist (ID VARCHAR(255) PRIMARY KEY, Name VARCHAR(255));
CREATE TABLE djmdAlbum  (ID VARCHAR(255) PRIMARY KEY, Name VARCHAR(255));
CREATE TABLE djmdGenre  (ID VARCHAR(255) PRIMARY KEY, Name VARCHAR(255));
CREATE TABLE djmdKey    (ID VARCHAR(255) PRIMARY KEY, ScaleName VARCHAR(255));
CREATE TABLE djmdPlaylist (
    ID VARCHAR(255) PRIMARY KEY, Name VARCHAR(255), rb_local_deleted TINYINT(1) DEFAULT 0
);
CREATE TABLE djmdSongPlaylist (
    ID VARCHAR(255) PRIMARY KEY, PlaylistID VARCHAR(255), ContentID VARCHAR(255),
    TrackNo INTEGER, rb_local_deleted TINYINT(1) DEFAULT 0
);
"""

# (ID, path, title, artistID, genreID, BPM*100, keyID, length, rating, plays,
#  analysed, analysisPath, imagePath, deleted)
_ANLZ = "/PIONEER/USBANLZ/aaa/bbb/ANLZ0000.DAT"
_ART = "/PIONEER/Artwork/aaa/bbb/artwork.jpg"
_FIXTURE_TRACKS = [
    ("1", "C:/Music/Set/alpha.mp3", "Alpha", "a1", "g1", 12800, "k1", 210, 0, 0,
     105, _ANLZ, _ART, 0),
    ("2", "C:/Music/Set/beta.mp3", "Beta", "a1", "g1", 12900, "k2", 195, 4, 3,
     105, _ANLZ, "", 0),
    ("3", "C:/Music/Other/gamma.mp3", "Gamma", "a2", None, 9000, "k3", 240, 0, 0,
     105, "", "", 0),
    ("4", "C:/Music/Set/raw.mp3", "Not analysed", "a2", None, 0, None, 200, 0, 0,
     0, "", "", 0),
    ("5", "C:/Music/rekordbox/Sampler/loop.wav", "Loop", None, None, 12800, "k1", 4, 0, 0,
     105, "", "", 0),
    ("6", "C:/Music/Set/short.mp3", "Short", "a1", None, 12800, "k1", 12, 0, 0,
     105, "", "", 0),
    ("7", "C:/Music/Set/deleted.mp3", "Deleted", "a1", None, 12800, "k1", 200, 0, 0,
     105, "", "", 1),
]


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers", "free_version: прогнать тест без лицензии, как у бесплатной версии"
    )


@pytest.fixture(autouse=True)
def with_licence(request, monkeypatch):
    if request.node.get_closest_marker("free_version"):
        return
    from rbmate.licence import PRO, Licence

    # Старший тариф: тесты проверяют работу возможностей, а не оплату.
    monkeypatch.setattr(
        "rbmate.licence.check",
        lambda key="", owner="": Licence(key="RBM-PTST-TEST-TEST", tier=PRO, valid=True),
    )


@pytest.fixture
def master_db(tmp_path: Path) -> Path:
    """Создаёт зашифрованную копию структуры master.db во временной папке."""
    sqlcipher3 = pytest.importorskip("sqlcipher3")
    from rbmate.sources.masterdb import get_sqlcipher_key

    path = tmp_path / "master.db"
    conn = sqlcipher3.dbapi2.connect(str(path))
    conn.execute(f"PRAGMA key='{get_sqlcipher_key()}'")
    conn.executescript(_FIXTURE_SCHEMA)

    conn.executemany(
        "INSERT INTO djmdArtist VALUES (?,?)",
        [("a1", "Artist One"), ("a2", "Artist Two")],
    )
    conn.executemany("INSERT INTO djmdGenre VALUES (?,?)", [("g1", "House")])
    conn.executemany(
        "INSERT INTO djmdKey VALUES (?,?)", [("k1", "Am"), ("k2", "Em"), ("k3", "9A")]
    )
    conn.executemany(
        "INSERT INTO djmdContent "
        "(ID, FolderPath, Title, ArtistID, GenreID, BPM, KeyID, Length, Rating, "
        " DJPlayCount, Analysed, AnalysisDataPath, ImagePath, rb_local_deleted) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        _FIXTURE_TRACKS,
    )
    conn.execute("INSERT INTO djmdPlaylist VALUES ('p1', 'Night Set', 0)")
    conn.executemany(
        "INSERT INTO djmdSongPlaylist VALUES (?,?,?,?,0)",
        [("s1", "p1", "1", 1), ("s2", "p1", "2", 2)],
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def rekordbox_xml(tmp_path: Path) -> Path:
    path = tmp_path / "collection.xml"
    path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <COLLECTION Entries="2">
    <TRACK TrackID="1" Name="Alpha" Artist="Artist One" Genre="House"
           AverageBpm="128.00" Tonality="Am" TotalTime="210" Rating="0"
           PlayCount="0" DateAdded="2026-01-01" Comments=""
           Location="file://localhost/C:/Music/Set/alpha%20one.mp3"/>
    <TRACK TrackID="2" Name="Beta" Artist="Artist One" Genre="House"
           AverageBpm="129.00" Tonality="Em" TotalTime="195" Rating="204"
           PlayCount="3" DateAdded="2026-01-02" Comments="note"
           Location="file://localhost/C:/Music/Set/beta.mp3"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Type="1" Name="Night Set" Entries="2">
        <TRACK Key="1"/>
        <TRACK Key="2"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
""",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def sample_collection() -> Collection:
    return Collection(
        tracks=[
            RawTrack("1", "C:/Music/Set/alpha.mp3", "Alpha", "Artist One", bpm=128.0,
                     key_raw="Am", duration_sec=210, analysed=True,
                     analysis_path="/PIONEER/USBANLZ/aaa/bbb/ANLZ0000.DAT"),
            RawTrack("2", "C:/Music/Set/beta.mp3", "Beta", "Artist One", bpm=129.0,
                     key_raw="Em", duration_sec=195, rating=4, play_count=3, analysed=True,
                     analysis_path="/PIONEER/USBANLZ/ccc/ddd/ANLZ0000.DAT"),
            RawTrack("5", "C:/Music/rekordbox/Sampler/loop.wav", "Loop", bpm=128.0,
                     key_raw="Am", duration_sec=4, analysed=True),
        ],
        playlists=[RawPlaylist("p1", "Night Set", ["1", "2"])],
        source_name="fixture",
    )
