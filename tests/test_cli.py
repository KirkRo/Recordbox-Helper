"""Дымовые тесты командного интерфейса. Живая база rekordbox не используется."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from rbmate import cli
from rbmate.cache import Cache
from rbmate.config import Config, Filters
from rbmate.errors import AmbiguousTrackError, RbmateError, TrackNotFoundError
from rbmate.sources import Collection


@pytest.fixture
def filled_cache(tmp_path: Path, sample_collection: Collection) -> Path:
    path = tmp_path / "cache.db"
    with Cache(path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
    return path


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Тесты не должны читать настоящий конфиг пользователя."""
    monkeypatch.setattr(cli, "load_config", lambda: Config(cache_path=tmp_path / "unused.db"))
    monkeypatch.setattr(cli, "rekordbox_processes", list)


def test_scan_reads_xml_source(tmp_path: Path, rekordbox_xml: Path) -> None:
    code = cli.main(["--xml", str(rekordbox_xml), "--cache", str(tmp_path / "c.db"), "scan"])
    assert code == 0
    with Cache(tmp_path / "c.db") as cache:
        assert cache.counts()["total"] == 2


def test_list_shows_collection(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "list"]) == 0


def test_list_playlists(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "list", "--playlists"]) == 0


def test_next_returns_success(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "next", "Alpha"]) == 0


def test_next_with_energy_flag(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "next", "Alpha", "--energy"]) == 0


def test_next_on_empty_cache_explains_what_to_do(tmp_path: Path) -> None:
    assert cli.main(["--cache", str(tmp_path / "empty.db"), "next", "whatever"]) == 1


def test_ambiguous_query_returns_dedicated_code(filled_cache: Path) -> None:
    # Оба трека принадлежат Artist One, значит запрос неоднозначный.
    assert cli.main(["--cache", str(filled_cache), "next", "artist one"]) == 2


def test_doctor_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "autodetect_master_db", lambda: None)
    code = cli.main(["--cache", str(tmp_path / "c.db"), "doctor"])
    assert code == 1  # база не найдена, doctor обязан это заметить


def test_doctor_reports_running_rekordbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "rekordbox_processes", lambda: ["rekordbox.exe"])
    monkeypatch.setattr(cli, "autodetect_master_db", lambda: None)
    assert cli.main(["--cache", str(tmp_path / "c.db"), "doctor"]) == 1


def test_scan_refuses_while_rekordbox_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "rekordbox_processes", lambda: ["rekordboxagent.exe"])
    assert cli.main(["--cache", str(tmp_path / "c.db"), "scan"]) == 1


def test_config_command_writes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "config.json"
    monkeypatch.setattr(cli, "save_config", lambda cfg: (target.write_text("{}"), target)[1])
    assert cli.main(["config"]) == 0


# --- разбор структуры ---------------------------------------------------


@pytest.fixture
def share_with_analysis(tmp_path: Path) -> Path:
    """Каталог share с файлами анализа для трека 1 из sample_collection."""
    from tests.test_anlz import make_file, pqtz_tag, pssi_tag, pwv5_tag

    share = tmp_path / "share"
    beats = [((i % 4) + 1, 128.0, int(i * 468.75)) for i in range(160)]

    for sub in ("aaa/bbb", "ccc/ddd"):
        folder = share / "PIONEER" / "USBANLZ" / sub
        folder.mkdir(parents=True)
        (folder / "ANLZ0000.DAT").write_bytes(make_file(pqtz_tag(beats)))
        (folder / "ANLZ0000.EXT").write_bytes(
            make_file(
                pssi_tag([(1, 1), (33, 5), (129, 6)], mood=1, end_beat=160),
                pwv5_tag([(4, 3, 2, 20)] * 11250),
            )
        )
    return share


def test_analyze_fills_structure(
    tmp_path: Path, filled_cache: Path, share_with_analysis: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=share_with_analysis),
    )
    assert cli.main(["--cache", str(filled_cache), "analyze"]) == 0

    with Cache(filled_cache) as cache:
        analysis = cache.load_analysis("1")
    assert analysis is not None
    assert analysis.total_bars == 40
    assert [s.kind for s in analysis.sections] == ["intro", "chorus", "outro"]


def test_analyze_without_share_dir_explains(
    tmp_path: Path, filled_cache: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=tmp_path / "нет"),
    )
    assert cli.main(["--cache", str(filled_cache), "analyze"]) == 1


def test_structure_command_needs_analysis(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "structure", "Alpha"]) == 1


def test_structure_command_shows_phrases(
    filled_cache: Path, share_with_analysis: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=share_with_analysis),
    )
    assert cli.main(["--cache", str(filled_cache), "analyze"]) == 0
    assert cli.main(["--cache", str(filled_cache), "structure", "Alpha"]) == 0


def test_structure_says_where_to_start_and_where_to_leave(
    filled_cache: Path, share_with_analysis: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=share_with_analysis),
    )
    cli.main(["--cache", str(filled_cache), "analyze"])
    capsys.readouterr()
    assert cli.main(["--cache", str(filled_cache), "structure", "Alpha"]) == 0
    out = capsys.readouterr().out
    assert "Запускать с" in out
    assert "Разгон кончается" in out
    assert "Выводить с" in out
    assert "Night Set" in out


def test_next_prints_mix_plan(
    filled_cache: Path, share_with_analysis: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=share_with_analysis),
    )
    cli.main(["--cache", str(filled_cache), "analyze"])
    capsys.readouterr()
    assert cli.main(["--cache", str(filled_cache), "next", "Alpha"]) == 0
    out = capsys.readouterr().out
    assert "План сведения" in out
    # Обе деки и оба конца перехода: когда начать, когда закончить, откуда
    # запускать новый и где он сам пойдёт на вывод.
    assert "по уходящему треку" in out
    assert "по новому треку" in out
    assert "следующее сведение" in out


def test_next_names_the_playlist_a_track_came_from(
    filled_cache: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(cli, "load_config", lambda: Config(cache_path=filled_cache))
    assert cli.main(["--cache", str(filled_cache), "next", "Alpha"]) == 0
    assert "Night Set" in capsys.readouterr().out


def test_next_can_be_limited_to_folders(filled_cache: Path, capsys) -> None:
    """Диджей играет сет из одной-двух стопок, а не из всей коллекции разом."""
    assert cli.main(
        ["--cache", str(filled_cache), "next", "Alpha", "--folder", "Set"]
    ) == 0
    out = capsys.readouterr().out
    assert "только в папках: Set" in out
    assert "Beta" in out

    assert cli.main(
        ["--cache", str(filled_cache), "next", "Alpha", "--folder", "нет такой"]
    ) == 0
    assert "Кандидатов не нашлось" in capsys.readouterr().out


def test_next_shows_the_folder_of_the_playing_track(filled_cache: Path, capsys) -> None:
    assert cli.main(["--cache", str(filled_cache), "next", "Alpha"]) == 0
    assert "из папки: Set" in capsys.readouterr().out


def test_list_names_the_playlist(filled_cache: Path, capsys) -> None:
    assert cli.main(["--cache", str(filled_cache), "list"]) == 0
    assert "Night Set" in capsys.readouterr().out


# --- индекс отпечатков --------------------------------------------------


@pytest.fixture
def audio_tracks(tmp_path: Path, monkeypatch, filled_cache: Path) -> Path:
    """Кладёт настоящие wav-файлы по путям, которые лежат в кэше."""
    import wave

    import numpy as np

    from tests.test_fingerprint import chirp

    folder = tmp_path / "audio"
    folder.mkdir()
    with Cache(filled_cache) as cache:
        rows = cache.conn.execute("SELECT rekordbox_id FROM tracks WHERE playable = 1").fetchall()
        for i, row in enumerate(rows):
            path = folder / f"{row['rekordbox_id']}.wav"
            signal = (chirp(12.0, seed=i + 1) * 32000).astype(np.int16)
            with wave.open(str(path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(11025)
                handle.writeframes(signal.tobytes())
            cache.conn.execute(
                "UPDATE tracks SET path = ? WHERE rekordbox_id = ?",
                (str(path), row["rekordbox_id"]),
            )
        cache.conn.commit()
    return filled_cache


def test_index_builds_and_reloads(audio_tracks: Path, tmp_path: Path, monkeypatch) -> None:
    index_path = tmp_path / "fp.npz"
    monkeypatch.setattr(
        cli, "load_config", lambda: Config(cache_path=audio_tracks, index_path=index_path)
    )
    assert cli.main(["--cache", str(audio_tracks), "index"]) == 0
    assert index_path.is_file()

    from rbmate.fpindex import FingerprintIndex

    built = FingerprintIndex.load(index_path)
    assert built.track_count == 2
    assert len(built) > 0


def test_index_is_not_rebuilt_without_force(
    audio_tracks: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    index_path = tmp_path / "fp.npz"
    monkeypatch.setattr(
        cli, "load_config", lambda: Config(cache_path=audio_tracks, index_path=index_path)
    )
    cli.main(["--cache", str(audio_tracks), "index"])
    stamp = index_path.stat().st_mtime_ns
    capsys.readouterr()

    assert cli.main(["--cache", str(audio_tracks), "index"]) == 0
    assert "уже собран" in capsys.readouterr().out
    assert index_path.stat().st_mtime_ns == stamp


def test_index_is_rebuilt_when_the_collection_changes(
    audio_tracks: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    """Старый индекс молча не узнавал бы новые треки — это надо ловить самим."""
    from rbmate.fpindex import FingerprintIndex

    index_path = tmp_path / "fp.npz"
    monkeypatch.setattr(
        cli, "load_config", lambda: Config(cache_path=audio_tracks, index_path=index_path)
    )
    cli.main(["--cache", str(audio_tracks), "index"])
    assert FingerprintIndex.load(index_path).track_count == 2

    with Cache(audio_tracks) as cache:
        cache.conn.execute("DELETE FROM tracks WHERE rekordbox_id = '2'")
        cache.conn.commit()
    capsys.readouterr()

    assert cli.main(["--cache", str(audio_tracks), "index"]) == 0
    assert "изменилась" in capsys.readouterr().out
    assert FingerprintIndex.load(index_path).track_count == 1


def test_index_skips_missing_audio(filled_cache: Path, tmp_path: Path, monkeypatch) -> None:
    """Пути в кэше указывают в никуда: индекс должен собраться пустым, а не упасть."""
    index_path = tmp_path / "fp.npz"
    monkeypatch.setattr(
        cli, "load_config", lambda: Config(cache_path=filled_cache, index_path=index_path)
    )
    assert cli.main(["--cache", str(filled_cache), "index"]) == 0

    from rbmate.fpindex import FingerprintIndex

    assert len(FingerprintIndex.load(index_path)) == 0


def test_index_needs_a_scanned_cache(tmp_path: Path, monkeypatch) -> None:
    index_path = tmp_path / "fp.npz"
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=tmp_path / "empty.db", index_path=index_path),
    )
    assert cli.main(["--cache", str(tmp_path / "empty.db"), "index"]) == 1


# --- живой режим --------------------------------------------------------


@pytest.fixture
def ready_to_listen(audio_tracks: Path, tmp_path: Path, monkeypatch, share_with_analysis):
    """Кэш со структурой плюс собранный индекс отпечатков."""
    index_path = tmp_path / "fp.npz"
    config = Config(
        cache_path=audio_tracks, index_path=index_path, share_dir=share_with_analysis
    )
    monkeypatch.setattr(cli, "load_config", lambda: config)
    cli.main(["--cache", str(audio_tracks), "analyze"])
    cli.main(["--cache", str(audio_tracks), "index"])
    return audio_tracks, index_path


def track_file(cache_path: Path) -> str:
    with Cache(cache_path) as cache:
        return next(iter(cache.track_paths().values()))


def test_listen_recognises_a_file(ready_to_listen, capsys) -> None:
    cache_path, _ = ready_to_listen
    code = cli.main(
        ["--cache", str(cache_path), "listen", "--file", track_file(cache_path), "--fast"]
    )
    assert code == 0
    assert "Слушаю" in capsys.readouterr().out


def test_listen_without_an_index_explains(filled_cache: Path, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, index_path=tmp_path / "absent.npz"),
    )
    assert cli.main(["--cache", str(filled_cache), "listen", "--file", "x.mp3"]) == 1


def test_devices_lists_inputs(capsys) -> None:
    pytest.importorskip("sounddevice")
    assert cli.main(["devices"]) == 0
    assert "Входы звука" in capsys.readouterr().out


def test_web_serves_while_listening(ready_to_listen, capsys) -> None:
    """Сервер поднимается, отдаёт состояние и корректно закрывается."""
    import json
    import threading
    import urllib.request

    cache_path, _ = ready_to_listen
    port = 8791
    seen: dict[str, object] = {}

    def probe() -> None:
        for _ in range(40):
            time.sleep(0.25)
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/state", timeout=2
                ) as response:
                    payload = json.loads(response.read())
                if payload.get("playing"):
                    seen.update(payload)
                    return
            except Exception:
                continue

    watcher = threading.Thread(target=probe, daemon=True)
    watcher.start()
    code = cli.main(
        ["--cache", str(cache_path), "web", "--port", str(port),
         "--file", track_file(cache_path)]
    )
    watcher.join(timeout=5)

    assert code == 0
    assert seen.get("playing"), "страница так и не показала играющий трек"


def test_web_reports_a_busy_port(ready_to_listen, monkeypatch) -> None:
    from rbmate import web as web_module

    def refuse(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise OSError("порт занят")

    monkeypatch.setattr(web_module, "serve_in_background", refuse)
    cache_path, _ = ready_to_listen
    assert cli.main(
        ["--cache", str(cache_path), "web", "--file", track_file(cache_path)]
    ) == 1


# --- сессии и выгрузка --------------------------------------------------


def seed_session(cache_path: Path) -> int:
    """Кладёт в кэш журнал сессии из двух треков с переходом."""
    from tests.test_coach import events_for

    with Cache(cache_path) as cache:
        ids = list(cache.track_paths())
        session_id = cache.start_session(source="проверка")
        events = events_for(ids[0], 0.0, 10.0, 120.0) + events_for(
            ids[1], 100.0, 125.0, 240.0
        )
        for event in events:
            cache.log_event(
                session_id, float(event["at_sec"]), str(event["rekordbox_id"]),
                float(event["position_sec"]), float(event["tempo_shift"]),
            )
        cache.finish_session(session_id)
    return session_id


def test_session_list_when_empty(filled_cache: Path, capsys) -> None:
    assert cli.main(["--cache", str(filled_cache), "session", "--list"]) == 0
    assert "нет" in capsys.readouterr().out.lower()


def test_session_list_shows_recorded(audio_tracks: Path, capsys) -> None:
    seed_session(audio_tracks)
    assert cli.main(["--cache", str(audio_tracks), "session", "--list"]) == 0
    assert "Сессии" in capsys.readouterr().out


def test_session_report_names_the_transition(ready_to_listen, capsys) -> None:
    cache_path, _ = ready_to_listen
    session_id = seed_session(cache_path)
    assert cli.main(["--cache", str(cache_path), "session", str(session_id)]) == 0
    out = capsys.readouterr().out
    assert "переходов 1" in out
    assert "Общая оценка" in out


def test_session_report_of_unknown_session(filled_cache: Path) -> None:
    assert cli.main(["--cache", str(filled_cache), "session", "999"]) == 1


def test_export_writes_valid_xml(ready_to_listen, tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    cache_path, _ = ready_to_listen
    out = tmp_path / "rbmate.xml"
    assert cli.main(["--cache", str(cache_path), "export", "--out", str(out)]) == 0

    root = ET.parse(out).getroot()
    assert root.tag == "DJ_PLAYLISTS"
    assert root.find("COLLECTION/TRACK") is not None


def test_export_of_a_session_makes_a_playlist(ready_to_listen, tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    cache_path, _ = ready_to_listen
    session_id = seed_session(cache_path)
    out = tmp_path / "session.xml"
    assert cli.main(
        ["--cache", str(cache_path), "export", "--session", str(session_id),
         "--out", str(out)]
    ) == 0

    node = ET.parse(out).getroot().find("PLAYLISTS/NODE/NODE")
    assert node is not None
    assert len(node.findall("TRACK")) == 2


def test_export_of_unknown_session_explains(ready_to_listen, tmp_path: Path) -> None:
    cache_path, _ = ready_to_listen
    assert cli.main(
        ["--cache", str(cache_path), "export", "--session", "404",
         "--out", str(tmp_path / "x.xml")]
    ) == 1


def test_export_needs_something_to_write(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "load_config", lambda: Config(cache_path=tmp_path / "e.db"))
    assert cli.main(
        ["--cache", str(tmp_path / "e.db"), "export", "--out", str(tmp_path / "x.xml")]
    ) == 1


def test_recording_writes_a_session(ready_to_listen, capsys) -> None:
    """Сквозная проверка: слушаем файл с записью, потом разбираем."""
    cache_path, _ = ready_to_listen
    assert cli.main(
        ["--cache", str(cache_path), "listen", "--file", track_file(cache_path),
         "--fast", "--record"]
    ) == 0
    assert "записана" in capsys.readouterr().out

    with Cache(cache_path) as cache:
        session_id = cache.last_session_id()
        assert session_id is not None
        assert cache.session_events(session_id)


# --- вокал --------------------------------------------------------------


class FakeSeparator:
    """Подменяет модель разделения: тесты не должны тянуть torch и гонять сеть."""

    sample_rate = 44100
    device = "cpu"
    instances: list[FakeSeparator] = []

    def __init__(self, device: str | None = None) -> None:
        self.requested_device = device
        self.closed = False
        self.calls = 0
        FakeSeparator.instances.append(self)

    def separate_vocals(self, mix):  # type: ignore[no-untyped-def]
        self.calls += 1
        return mix * 0.5  # ровно половина громкости микса

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_stems(monkeypatch):  # type: ignore[no-untyped-def]
    import numpy as np

    from rbmate import audio, vocals

    FakeSeparator.instances = []
    monkeypatch.setattr(vocals, "VocalSeparator", FakeSeparator)
    monkeypatch.setattr(
        audio, "decode", lambda *a, **kw: np.full((2, 44100 * 8), 0.4, dtype=np.float32)
    )
    return FakeSeparator


@pytest.fixture
def analysed_cache(filled_cache: Path, share_with_analysis: Path, monkeypatch) -> Path:
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(cache_path=filled_cache, share_dir=share_with_analysis),
    )
    cli.main(["--cache", str(filled_cache), "analyze"])
    return filled_cache


def test_vocals_marks_tracks(analysed_cache: Path, fake_stems) -> None:
    assert cli.main(["--cache", str(analysed_cache), "vocals"]) == 0

    with Cache(analysed_cache) as cache:
        analysis = cache.load_analysis("1")
        assert analysis is not None
        assert analysis.vocal_curve
        # Стем вдвое тише микса, значит доля вокала около половины.
        assert analysis.vocal_curve[0] == pytest.approx(0.5, abs=0.01)
        assert cache.analysis_counts()["with_vocals"] == 2


def test_vocals_is_resumable(analysed_cache: Path, fake_stems) -> None:
    cli.main(["--cache", str(analysed_cache), "vocals", "--limit", "1"])
    with Cache(analysed_cache) as cache:
        assert cache.analysis_counts()["with_vocals"] == 1
        assert len(cache.pending_vocals()) == 1

    cli.main(["--cache", str(analysed_cache), "vocals"])
    with Cache(analysed_cache) as cache:
        assert cache.pending_vocals() == []


def test_vocals_skips_done_work(analysed_cache: Path, fake_stems, capsys) -> None:
    cli.main(["--cache", str(analysed_cache), "vocals"])
    capsys.readouterr()
    assert cli.main(["--cache", str(analysed_cache), "vocals"]) == 0
    assert "у всех треков" in capsys.readouterr().out


def test_vocals_force_recomputes(analysed_cache: Path, fake_stems) -> None:
    cli.main(["--cache", str(analysed_cache), "vocals"])
    FakeSeparator.instances = []
    cli.main(["--cache", str(analysed_cache), "vocals", "--force"])
    assert sum(s.calls for s in FakeSeparator.instances) == 2


def test_vocals_frees_the_model(analysed_cache: Path, fake_stems) -> None:
    cli.main(["--cache", str(analysed_cache), "vocals"])
    assert all(separator.closed for separator in FakeSeparator.instances)


def test_vocals_passes_device_through(analysed_cache: Path, fake_stems) -> None:
    cli.main(["--cache", str(analysed_cache), "vocals", "--device", "cpu"])
    assert FakeSeparator.instances[0].requested_device == "cpu"


def test_vocals_without_analysis_explains(filled_cache: Path, fake_stems) -> None:
    assert cli.main(["--cache", str(filled_cache), "vocals"]) == 1


def test_vocals_survives_unreadable_file(analysed_cache: Path, fake_stems, monkeypatch) -> None:
    """Один битый файл не должен останавливать проход по всей коллекции."""
    from rbmate import audio

    calls = {"n": 0}

    def flaky(*args, **kwargs):  # type: ignore[no-untyped-def]
        import numpy as np

        calls["n"] += 1
        if calls["n"] == 1:
            raise audio.AudioDecodeError("файл битый")
        return np.full((2, 44100 * 8), 0.4, dtype=np.float32)

    monkeypatch.setattr(audio, "decode", flaky)
    assert cli.main(["--cache", str(analysed_cache), "vocals"]) == 0

    with Cache(analysed_cache) as cache:
        assert cache.analysis_counts()["with_vocals"] == 1


def test_vocal_conflict_reaches_the_mix_plan(analysed_cache: Path, fake_stems, capsys) -> None:
    """Разметив вокал, план сведения должен начать предупреждать о наложении голосов."""
    cli.main(["--cache", str(analysed_cache), "vocals"])
    capsys.readouterr()
    cli.main(["--cache", str(analysed_cache), "next", "Alpha"])
    assert "вокал" in capsys.readouterr().out.lower()


# --- поиск трека --------------------------------------------------------


def test_resolve_by_identifier(filled_cache: Path) -> None:
    with Cache(filled_cache) as cache:
        assert cli.resolve_track(cache, "1", include_hidden=False).title == "Alpha"


def test_resolve_reports_missing_track(filled_cache: Path) -> None:
    with Cache(filled_cache) as cache:
        with pytest.raises(TrackNotFoundError):
            cli.resolve_track(cache, "нет такого трека", include_hidden=False)


def test_resolve_points_at_hidden_matches(filled_cache: Path) -> None:
    """Если подходит только скрытое, пользователю говорят про флаг --all."""
    with Cache(filled_cache) as cache:
        with pytest.raises(TrackNotFoundError) as info:
            cli.resolve_track(cache, "Loop", include_hidden=False)
    assert "--all" in info.value.hint


def test_resolve_lists_ambiguous_matches(filled_cache: Path) -> None:
    with Cache(filled_cache) as cache:
        with pytest.raises(AmbiguousTrackError) as info:
            cli.resolve_track(cache, "Artist One", include_hidden=False)
    assert len(info.value.matches) == 2


def test_ensure_rekordbox_closed_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "rekordbox_processes", lambda: ["rekordbox.exe"])
    with pytest.raises(RbmateError):
        cli.ensure_rekordbox_closed()


@pytest.mark.parametrize(
    "seconds,expected",
    [(0, "0:00"), (59, "0:59"), (61, "1:01"), (605, "10:05")],
)
def test_duration_formatting(seconds: int, expected: str) -> None:
    assert cli.format_duration(seconds) == expected
