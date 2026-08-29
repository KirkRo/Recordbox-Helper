"""Тесты чтения коллекции из папки."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from rbmate.cache import Cache
from rbmate.config import Filters
from rbmate.detect import SAMPLE_RATE
from rbmate.errors import RbmateError
from rbmate.sources.folder import (
    AUDIO_SUFFIXES,
    MIN_FILE_BYTES,
    FolderSource,
    clean,
    is_audio,
    is_junk,
    name_from_path,
    track_id_for,
    walk_audio,
)
from tests.test_detect import click_track


def write_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        peak = float(np.abs(samples).max()) or 1.0
        handle.writeframes((samples / peak * 30000).astype(np.int16).tobytes())
    return path


@pytest.fixture
def music(tmp_path: Path) -> Path:
    root = tmp_path / "Музыка"
    write_wav(root / "House" / "Someone - Первый трек.wav", click_track(124.0, 40.0))
    write_wav(root / "House" / "Другой - Второй трек.wav", click_track(128.0, 40.0))
    write_wav(root / "Techno" / "Третий.wav", click_track(140.0, 40.0))
    (root / "House" / "заметки.txt").write_text("не музыка", encoding="utf-8")
    return root


# --- обход папки --------------------------------------------------------


@pytest.mark.parametrize("name", ["a.mp3", "a.M4A", "a.wav", "a.flac", "a.aiff"])
def test_audio_files_are_recognised(name: str) -> None:
    assert is_audio(Path(name))


@pytest.mark.parametrize("name", ["a.txt", "a.jpg", "a.cue", "a"])
def test_other_files_are_skipped(name: str) -> None:
    assert not is_audio(Path(name))


def test_every_suffix_is_lowercase() -> None:
    """Сравнение идёт в нижнем регистре, иначе .MP3 просто не найдётся."""
    assert all(s == s.lower() for s in AUDIO_SUFFIXES)


def test_walk_finds_music_in_subfolders(music: Path) -> None:
    found = list(walk_audio(music))
    assert len(found) == 3
    assert all(is_audio(p) for p in found)


def test_walk_is_stable(music: Path) -> None:
    assert list(walk_audio(music)) == list(walk_audio(music))


# --- мусорные файлы -----------------------------------------------------


def big_enough(path: Path) -> Path:
    """Файл достаточного размера, чтобы не считаться мусором."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * (MIN_FILE_BYTES + 1))
    return path


def test_apple_double_files_are_junk(tmp_path: Path) -> None:
    """macOS кладёт рядом с треком четырёхкилобайтного двойника с тем же именем."""
    path = tmp_path / "._Трек.mp3"
    path.write_bytes(b"\0" * 4096)
    # По расширению он неотличим от музыки — отсекает именно проверка на мусор.
    assert is_audio(path)
    assert is_junk(path)


def test_tiny_files_are_junk(tmp_path: Path) -> None:
    tiny = tmp_path / "маленький.mp3"
    tiny.write_bytes(b"\0" * 100)
    assert is_junk(tiny)


@pytest.mark.parametrize("name", [".DS_Store", "Thumbs.db", "desktop.ini"])
def test_system_files_are_junk(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"\0" * (MIN_FILE_BYTES + 1))
    assert is_junk(path)


def test_normal_file_is_not_junk(tmp_path: Path) -> None:
    assert not is_junk(big_enough(tmp_path / "Трек.mp3"))


def test_apple_double_files_are_skipped_by_the_scan(music: Path) -> None:
    for name in ("._Someone - Первый трек.wav", "._Другой - Второй трек.wav"):
        (music / "House" / name).write_bytes(b"\0" * 4096)

    collection = FolderSource(music, analyse_audio=False).read()
    assert len(collection.tracks) == 3
    assert not any(t.title.startswith("._") for t in collection.tracks)


# --- имена --------------------------------------------------------------


def test_name_split_on_dash() -> None:
    assert name_from_path(Path("Artist - Title.mp3")) == ("Artist", "Title")


@pytest.mark.parametrize("dash", ["-", "–", "—"])
def test_name_split_accepts_any_dash(dash: str) -> None:
    artist, title = name_from_path(Path(f"Кто-то {dash} Что-то.mp3"))
    assert artist == "Кто-то"
    assert title == "Что-то"


def test_name_without_a_dash_is_all_title() -> None:
    assert name_from_path(Path("Просто название.mp3")) == ("", "Просто название")


def test_noise_is_stripped_from_names() -> None:
    assert clean("Track (Official Video)") == "Track"
    assert clean("Track [Extended Mix]") == "Track"
    assert clean("Track") == "Track"


def test_dashes_inside_a_word_are_not_a_split() -> None:
    """«Кто-то» — одно слово, а не исполнитель и название."""
    artist, title = name_from_path(Path("Кто-то.mp3"))
    assert artist == ""
    assert title == "Кто-то"


# --- идентификаторы -----------------------------------------------------


def test_track_id_is_the_relative_path(tmp_path: Path) -> None:
    root = tmp_path / "m"
    assert track_id_for(root / "sub" / "a.mp3", root) == "folder:sub/a.mp3"


def test_track_id_is_stable_across_scans(music: Path) -> None:
    first = {track_id_for(p, music) for p in walk_audio(music)}
    second = {track_id_for(p, music) for p in walk_audio(music)}
    assert first == second


def test_track_id_survives_a_file_outside_the_root(tmp_path: Path) -> None:
    assert track_id_for(Path("C:/other/a.mp3"), tmp_path).endswith("a.mp3")


# --- чтение -------------------------------------------------------------


def test_missing_folder_explains_itself(tmp_path: Path) -> None:
    with pytest.raises(RbmateError) as info:
        FolderSource(tmp_path / "нет такой").read()
    assert info.value.hint


def test_read_without_analysis_is_quick(music: Path) -> None:
    collection = FolderSource(music, analyse_audio=False).read()
    assert len(collection.tracks) == 3
    assert all(t.bpm is None for t in collection.tracks)


def test_subfolders_become_playlists(music: Path) -> None:
    collection = FolderSource(music, analyse_audio=False).read()
    names = {p.name for p in collection.playlists}
    assert names == {"House", "Techno"}
    house = next(p for p in collection.playlists if p.name == "House")
    assert len(house.track_ids) == 2


def test_progress_is_reported(music: Path) -> None:
    seen: list[tuple[int, int]] = []
    FolderSource(music, analyse_audio=False,
                 on_progress=lambda i, n, name: seen.append((i, n))).read()
    assert seen[0] == (1, 3)
    assert seen[-1] == (3, 3)


def test_analysis_fills_tempo_and_key(music: Path) -> None:
    collection = FolderSource(music).read()
    track = next(t for t in collection.tracks if "Первый" in t.title)
    assert track.bpm is not None
    assert abs(track.bpm - 124.0) / 124.0 < 0.03
    assert track.analysed
    assert track.detected is not None


def test_unreadable_file_does_not_stop_the_scan(music: Path) -> None:
    (music / "House" / "битый.mp3").write_bytes(b"not audio" + b"\0" * MIN_FILE_BYTES)
    collection = FolderSource(music).read()
    assert len(collection.tracks) == 4
    broken = next(t for t in collection.tracks if "битый" in t.title)
    assert broken.bpm is None


def test_unreadable_files_are_collected_for_a_summary(music: Path) -> None:
    """Ошибки копятся списком, а не сыплются поверх полосы прогресса."""
    (music / "House" / "битый.mp3").write_bytes(b"not audio" + b"\0" * MIN_FILE_BYTES)
    source = FolderSource(music)
    source.read()
    assert [p.name for p, _ in source.unreadable] == ["битый.mp3"]


def test_a_broken_copy_can_point_at_the_intact_one(music: Path) -> None:
    """Битый файл почти всегда лишняя копия трека, который целым лежит рядом."""
    from tests.test_detect import click_track

    write_wav(music / "Другая папка" / "Третий.wav", click_track(140.0, 40.0))
    source = FolderSource(music, analyse_audio=False)
    twins = source.duplicates_of(music / "Techno" / "Третий.wav")
    assert [p.parent.name for p in twins] == ["Другая папка"]


def test_no_duplicates_reported_when_there_are_none(music: Path) -> None:
    source = FolderSource(music, analyse_audio=False)
    assert source.duplicates_of(music / "Techno" / "Третий.wav") == []


# --- попадание в кэш ----------------------------------------------------


def test_folder_tracks_land_in_the_cache_with_structure(music: Path, tmp_path: Path) -> None:
    collection = FolderSource(music).read()
    with Cache(tmp_path / "c.db") as cache:
        stats = cache.sync(collection, Filters(min_duration_sec=10), hash_files=False)
        assert stats.total == 3
        assert stats.playable == 3

        track_id = collection.tracks[0].rekordbox_id
        analysis = cache.load_analysis(track_id)
        assert analysis is not None
        assert analysis.total_bars > 0
        assert analysis.sections
        assert analysis.intro is not None


def test_folder_scan_is_idempotent(music: Path, tmp_path: Path) -> None:
    collection = FolderSource(music).read()
    with Cache(tmp_path / "c.db") as cache:
        cache.sync(collection, Filters(min_duration_sec=10), hash_files=False)
        cache.sync(collection, Filters(min_duration_sec=10), hash_files=False)
        assert cache.counts()["total"] == 3


def test_matching_works_on_folder_tracks(music: Path, tmp_path: Path) -> None:
    """Главное, ради чего всё это: подбор должен работать без rekordbox."""
    from rbmate.scoring import rank_candidates

    collection = FolderSource(music).read()
    with Cache(tmp_path / "c.db") as cache:
        cache.sync(collection, Filters(min_duration_sec=10), hash_files=False)
        tracks = cache.query()
        ranked = rank_candidates(tracks[0], tracks)

    assert ranked
    assert ranked[0][0].track_id != tracks[0].track_id
    assert 0.0 <= ranked[0][1].score <= 1.0
    assert ranked[0][1].explanation
