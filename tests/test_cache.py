"""Тесты локального кэша и правил фильтрации."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from rbmate.analysis import Section, TrackAnalysis
from rbmate.anlz import CHORUS, INTRO, OUTRO
from rbmate.cache import Cache, classify, file_fingerprint
from rbmate.config import Config, Filters, load_config, save_config
from rbmate.scoring import DEFAULT_WEIGHTS
from rbmate.sources import Collection, RawTrack


@pytest.fixture
def cache(tmp_path: Path) -> Cache:
    with Cache(tmp_path / "cache.db") as instance:
        yield instance


def test_sync_is_idempotent(cache: Cache, sample_collection: Collection) -> None:
    first = cache.sync(sample_collection, Filters(), hash_files=False)
    second = cache.sync(sample_collection, Filters(), hash_files=False)
    assert first.total == second.total == 3
    assert cache.counts()["total"] == 3


def test_sync_updates_changed_fields(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    changed = Collection(
        tracks=[replace(sample_collection.tracks[0], bpm=130.0, title="Alpha v2")]
        + sample_collection.tracks[1:],
        playlists=sample_collection.playlists,
        source_name="fixture",
    )
    cache.sync(changed, Filters(), hash_files=False)
    track = cache.get("1")
    assert track is not None
    assert track.bpm == pytest.approx(130.0)
    assert track.title == "Alpha v2"


def test_sync_removes_tracks_gone_from_rekordbox(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    shrunk = Collection(
        tracks=sample_collection.tracks[:1], playlists=[], source_name="fixture"
    )
    cache.sync(shrunk, Filters(), hash_files=False)
    assert cache.counts()["total"] == 1
    assert cache.get("2") is None


def test_sampler_material_is_cached_but_hidden(
    cache: Cache, sample_collection: Collection
) -> None:
    stats = cache.sync(sample_collection, Filters(), hash_files=False)
    assert stats.total == 3
    assert stats.playable == 2
    assert cache.get("5") is not None
    assert "5" not in {t.track_id for t in cache.query()}
    assert "5" in {t.track_id for t in cache.query(include_hidden=True)}


def test_camelot_is_precomputed_on_sync(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    row = cache.conn.execute("SELECT camelot FROM tracks WHERE rekordbox_id='1'").fetchone()
    assert row["camelot"] == "8A"


# --- фильтрация ---------------------------------------------------------


def raw(**kw) -> RawTrack:
    base = dict(
        rekordbox_id="x", path="C:/Music/Set/a.mp3", title="A",
        bpm=128.0, duration_sec=200, analysed=True,
    )
    base.update(kw)
    return RawTrack(**base)


@pytest.mark.parametrize(
    "track,expected_fragment",
    [
        (raw(), ""),
        (raw(analysed=False), "не проанализирован"),
        (raw(bpm=None), "нет BPM"),
        (raw(duration_sec=30), "короче"),
        (raw(path="C:/Music/rekordbox/Sampler/x.wav"), "Sampler"),
        (raw(path="C:/Music/PioneerDJ/Demo Tracks/x.mp3"), "Demo Tracks"),
        (raw(path="C:/Music/PioneerDJ/other.mp3"), "PioneerDJ"),
        (raw(path="C:\\Music\\rekordbox\\Sampler\\x.wav"), "Sampler"),
    ],
)
def test_classify_reasons(track: RawTrack, expected_fragment: str) -> None:
    assert expected_fragment in classify(track, Filters())


def test_filters_can_be_relaxed() -> None:
    loose = Filters(require_analysed=False, require_bpm=False, min_duration_sec=0,
                    exclude_path_parts=[])
    assert classify(raw(analysed=False, bpm=None, duration_sec=1), loose) == ""


# --- запросы ------------------------------------------------------------


def test_query_filters_by_bpm_range(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert [t.track_id for t in cache.query(bpm_min=128.5)] == ["2"]
    assert [t.track_id for t in cache.query(bpm_max=128.5)] == ["1"]


def test_query_filters_by_playlist(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert len(cache.query(playlist="night")) == 2
    assert cache.query(playlist="nonexistent") == []


def test_playlists_of_says_where_a_track_came_from(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    found = cache.playlists_of(["1", "2", "5"])
    assert found["1"] == ["Night Set"]
    assert found["2"] == ["Night Set"]
    # Трек не в плейлистах вообще не попадает в ответ: пустых списков не плодим.
    assert "5" not in found
    assert cache.playlists_of([]) == {}


def test_folder_comes_from_the_path(cache: Cache, sample_collection: Collection) -> None:
    """Папка выводится из пути, отдельного поля у неё нет."""
    cache.sync(sample_collection, Filters(), hash_files=False)
    by_id = {t.track_id: t for t in cache.query()}
    assert by_id["1"].folder == "Set"


def test_folders_lists_only_playable(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    names = dict(cache.folders())
    assert names["Set"] == 2
    # Сэмплер скрыт из подбора, значит и в списке папок его быть не должно.
    assert "Sampler" not in names


def test_query_narrows_to_chosen_folders(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert {t.folder for t in cache.query(folders=["Set"])} == {"Set"}
    assert cache.query(folders=["нет такой"]) == []
    # Пустой список — «из всех папок», а не «ни из одной».
    assert len(cache.query(folders=[])) == len(cache.query())


def test_folder_is_filled_for_an_old_cache(tmp_path: Path, sample_collection) -> None:
    """Ради папок не должно требоваться перечитывать коллекцию.

    Путь в кэше уже есть, а чтение базы требует закрыть rekordbox — заставлять
    человека делать это ради данных, которые у нас есть, незачем.
    """
    path = tmp_path / "c.db"
    with Cache(path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        cache.conn.execute("UPDATE tracks SET folder = ''")
        cache.conn.commit()

    with Cache(path) as cache:
        assert dict(cache.folders())["Set"] == 2


def test_wave_is_stored_and_read_back(cache: Cache, sample_collection: Collection) -> None:
    from rbmate.analysis import pack_wave

    cache.sync(sample_collection, Filters(), hash_files=False)
    analysis = sample_analysis()
    analysis.wave = pack_wave([0.5] * 100, [(0.9, 0.2, 0.1)] * 100, 20.0)
    cache.save_analysis("1", analysis)

    assert cache.load_wave("1") == analysis.wave
    assert cache.load_wave("2") is None
    # В разбор структуры волна не попадает: её таскают только на экран.
    assert cache.load_analysis("1") is not None


def test_playlists_of_survives_more_ids_than_sqlite_takes_at_once(
    cache: Cache, sample_collection: Collection
) -> None:
    """Больше тысячи плейсхолдеров sqlite не берёт — запрос идёт кусками."""
    cache.sync(sample_collection, Filters(), hash_files=False)
    many = [str(i) for i in range(1500)] + ["1"]
    assert cache.playlists_of(many)["1"] == ["Night Set"]


def test_query_search_matches_title_and_artist(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert [t.track_id for t in cache.query(search="alpha")] == ["1"]
    assert len(cache.query(search="artist one")) == 2


def test_has_signal_detects_empty_columns(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert cache.has_signal("rating") is True
    assert cache.has_signal("play_count") is True

    no_signal = Collection(
        tracks=[replace(t, rating=0, play_count=0) for t in sample_collection.tracks],
        playlists=[], source_name="fixture",
    )
    cache.sync(no_signal, Filters(), hash_files=False)
    assert cache.has_signal("rating") is False
    assert cache.has_signal("play_count") is False


def test_has_signal_rejects_unknown_column(cache: Cache) -> None:
    with pytest.raises(ValueError):
        cache.has_signal("path")


def test_skip_reasons_are_reported(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    reasons = dict(cache.skip_reasons())
    assert sum(reasons.values()) == 1


# --- разбор структуры ---------------------------------------------------


def sample_analysis(bars: int = 32) -> TrackAnalysis:
    analysis = TrackAnalysis(
        grid_bpm=128.0, bar_sec=1.875, first_downbeat_sec=0.0, total_bars=bars, mood=1
    )
    analysis.energy_curve = [0.4] * bars
    analysis.band_curve = [(0.7, 0.3, 0.2)] * bars
    analysis.sections = [
        Section(0.0, 15.0, 1, 8, INTRO),
        Section(15.0, 45.0, 33, 16, CHORUS),
        Section(45.0, 60.0, 97, 8, OUTRO),
    ]
    analysis.intro = analysis.sections[0]
    analysis.outro = analysis.sections[2]
    return analysis


def test_analysis_round_trips(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis(), file_hash="abc")

    loaded = cache.load_analysis("1")
    assert loaded is not None
    assert loaded.total_bars == 32
    assert loaded.grid_bpm == pytest.approx(128.0)
    assert [s.kind for s in loaded.sections] == [INTRO, CHORUS, OUTRO]
    assert loaded.intro is not None and loaded.intro.bars == 8
    assert loaded.outro is not None
    assert len(loaded.energy_curve) == 32
    assert loaded.band_curve[0] == pytest.approx((0.7, 0.3, 0.2))


def test_analysis_of_unknown_track_is_none(cache: Cache) -> None:
    assert cache.load_analysis("нет такого") is None


def test_saving_analysis_twice_replaces_phrases(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis())
    shorter = sample_analysis()
    shorter.sections = shorter.sections[:1]
    cache.save_analysis("1", shorter)

    loaded = cache.load_analysis("1")
    assert loaded is not None
    assert len(loaded.sections) == 1


def test_analysis_feeds_scoring_fields(cache: Cache, sample_collection: Collection) -> None:
    """Признаки структуры должны доезжать до трека, который уходит в скоринг."""
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis())

    track = cache.get("1")
    assert track is not None
    assert track.energy_intro is not None
    assert track.bass_intro == pytest.approx(0.7)
    assert track.vocal_intro is None  # стемы ещё не считали

    from_query = {t.track_id: t for t in cache.query()}
    assert from_query["1"].energy_outro is not None
    assert from_query["2"].energy_outro is None


def test_pending_analysis_lists_only_unanalysed(
    cache: Cache, sample_collection: Collection
) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    pending = {row[0] for row in cache.pending_analysis()}
    assert pending == {"1", "2"}  # у сэмплера нет пути к анализу и он скрыт

    cache.save_analysis("1", sample_analysis())
    assert {row[0] for row in cache.pending_analysis()} == {"2"}
    assert {row[0] for row in cache.pending_analysis(only_missing=False)} == {"1", "2"}


def test_changed_file_is_queued_for_reanalysis(
    cache: Cache, sample_collection: Collection
) -> None:
    """Если файл подменили, старый разбор структуры доверия не заслуживает."""
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.conn.execute("UPDATE tracks SET file_hash='v1' WHERE rekordbox_id='1'")
    cache.save_analysis("1", sample_analysis(), file_hash="v1")
    assert "1" not in {row[0] for row in cache.pending_analysis()}

    cache.conn.execute("UPDATE tracks SET file_hash='v2' WHERE rekordbox_id='1'")
    assert "1" in {row[0] for row in cache.pending_analysis()}


def test_rescan_keeps_analysis(cache: Cache, sample_collection: Collection) -> None:
    """Повторный scan не должен стирать результат разбора структуры."""
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis())
    cache.sync(sample_collection, Filters(), hash_files=False)
    assert cache.load_analysis("1") is not None


def test_analysis_dies_with_its_track(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis())

    shrunk = Collection(tracks=sample_collection.tracks[1:], playlists=[], source_name="f")
    cache.sync(shrunk, Filters(), hash_files=False)
    assert cache.load_analysis("1") is None


def test_analysis_counts(cache: Cache, sample_collection: Collection) -> None:
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis())
    counts = cache.analysis_counts()
    assert counts["total"] == 1
    assert counts["with_grid"] == 1
    assert counts["with_vocals"] == 0


def test_old_cache_gets_new_column(tmp_path: Path) -> None:
    """Кэш первой версии должен открываться и достраиваться, а не падать."""
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    # Схема кэша первой версии: та же таблица, но без analysis_path.
    old.executescript(
        "CREATE TABLE tracks ("
        " rekordbox_id TEXT PRIMARY KEY, path TEXT NOT NULL, file_name TEXT NOT NULL,"
        " title TEXT NOT NULL, artist TEXT NOT NULL DEFAULT '',"
        " album TEXT NOT NULL DEFAULT '', genre TEXT NOT NULL DEFAULT '',"
        " duration_sec INTEGER NOT NULL DEFAULT 0, bpm REAL, key_raw TEXT, camelot TEXT,"
        " rating INTEGER NOT NULL DEFAULT 0, play_count INTEGER NOT NULL DEFAULT 0,"
        " last_played TEXT, date_added TEXT NOT NULL DEFAULT '',"
        " comment TEXT NOT NULL DEFAULT '', file_hash TEXT,"
        " analysed INTEGER NOT NULL DEFAULT 0, playable INTEGER NOT NULL DEFAULT 0,"
        " skip_reason TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',"
        " updated_at TEXT NOT NULL);"
        "INSERT INTO tracks (rekordbox_id, path, file_name, title, updated_at)"
        " VALUES ('1', 'C:/a.mp3', 'a.mp3', 'Alpha', '2026-01-01');"
    )
    old.commit()
    old.close()

    with Cache(path) as cache:
        columns = {r["name"] for r in cache.conn.execute("PRAGMA table_info(tracks)")}
        # Данные старого кэша должны пережить обновление схемы.
        assert cache.counts()["total"] == 1
    assert "analysis_path" in columns


# --- отпечаток файла ----------------------------------------------------


def test_fingerprint_changes_with_content(tmp_path: Path) -> None:
    path = tmp_path / "a.bin"
    path.write_bytes(b"x" * 1000)
    first = file_fingerprint(str(path))
    path.write_bytes(b"y" * 1000)
    assert first is not None
    assert first != file_fingerprint(str(path))


def test_fingerprint_stable_for_same_file(tmp_path: Path) -> None:
    path = tmp_path / "a.bin"
    path.write_bytes(b"x" * 900_000)
    assert file_fingerprint(str(path)) == file_fingerprint(str(path))


def test_fingerprint_of_missing_file_is_none(tmp_path: Path) -> None:
    assert file_fingerprint(str(tmp_path / "nope.bin")) is None


# --- конфиг -------------------------------------------------------------


def test_config_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    original = Config(
        db_path=Path("C:/db/master.db"),
        cache_path=tmp_path / "cache.db",
        weights={"bpm": 0.5, "key": 0.5, "fresh": 0.0, "rating": 0.0},
        filters=Filters(min_duration_sec=90, exclude_path_parts=["/Loops/"]),
    )
    save_config(original, path)
    loaded = load_config(path)
    assert loaded.db_path == original.db_path
    assert loaded.filters.min_duration_sec == 90
    assert loaded.filters.exclude_path_parts == ["/Loops/"]
    for name, value in original.weights.items():
        assert loaded.weights[name] == pytest.approx(value)


def test_config_from_older_version_gains_new_weights() -> None:
    """Конфиг, записанный до появления признака, не должен оставлять его без веса."""
    loaded = Config.from_dict({"weights": {"bpm": 0.5, "key": 0.5}})
    assert loaded.weights["bpm"] == pytest.approx(0.5)
    assert set(loaded.weights) == set(DEFAULT_WEIGHTS)


def test_missing_config_returns_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "absent.json")
    assert config.weights == DEFAULT_WEIGHTS
    assert sum(DEFAULT_WEIGHTS.values()) == pytest.approx(1.0)
