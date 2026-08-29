"""Тесты ассистента и веб-морды."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from rbmate.assistant import Advice, Assistant, format_clock
from rbmate.cache import Cache
from rbmate.config import Filters
from rbmate.listen import ListenerState, NowPlaying
from rbmate.sources import Collection
from rbmate.web import SharedState, build_payload, serve_in_background


@pytest.fixture
def cache_with_structure(tmp_path: Path, sample_collection: Collection) -> Cache:
    from tests.test_cache import sample_analysis

    cache = Cache(tmp_path / "c.db")
    cache.sync(sample_collection, Filters(), hash_files=False)
    cache.save_analysis("1", sample_analysis(bars=96))
    cache.save_analysis("2", sample_analysis(bars=96))
    yield cache
    cache.close()


def playing_now(track_id: str = "1", position: float = 60.0, **kw) -> NowPlaying:
    return NowPlaying(
        track_id=track_id, position_sec=position, detected_at=time.monotonic(),
        votes=200, distinct_hashes=150, duration_sec=210.0, **kw
    )


# --- часы ---------------------------------------------------------------


@pytest.mark.parametrize(
    "seconds,expected",
    [(0, "0:00"), (5, "0:05"), (65, "1:05"), (600, "10:00"), (-3, "0:00"), (None, "—")],
)
def test_format_clock(seconds: float | None, expected: str) -> None:
    assert format_clock(seconds) == expected


# --- ассистент ----------------------------------------------------------


def test_advice_without_recognition(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(None)
    assert advice.playing is None
    assert advice.notes


def test_advice_names_the_playing_track(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now())
    assert advice.playing is not None
    assert advice.playing.track_id == "1"
    assert advice.candidates


def test_advice_counts_down_to_the_mix_point(cache_with_structure: Cache) -> None:
    now = time.monotonic()
    playing = NowPlaying("1", position_sec=30.0, detected_at=now, votes=200,
                         distinct_hashes=150, duration_sec=210.0)
    advice = Assistant(cache_with_structure).advise(playing, now=now)

    assert advice.mix_at_sec is not None
    assert advice.seconds_to_mix == pytest.approx(advice.mix_at_sec - 30.0, abs=0.5)


def test_countdown_shrinks_as_time_passes(cache_with_structure: Cache) -> None:
    now = time.monotonic()
    playing = NowPlaying("1", 30.0, detected_at=now, votes=200, distinct_hashes=150,
                         duration_sec=210.0)
    assistant = Assistant(cache_with_structure)

    # Восемь секунд — это два пропущенных окна опознания, ещё не пауза.
    early = assistant.advise(playing, now=now).seconds_to_mix
    later = assistant.advise(playing, now=now + 8.0).seconds_to_mix
    assert early is not None and later is not None
    assert later == pytest.approx(early - 8.0, abs=0.5)


# --- пауза --------------------------------------------------------------


def test_long_silence_is_treated_as_a_pause(cache_with_structure: Cache) -> None:
    """Дека на паузе — отсчёт обязан замереть, а не досчитать до «ПОРА»."""
    now = time.monotonic()
    playing = NowPlaying("1", 30.0, detected_at=now, votes=200, distinct_hashes=150,
                         duration_sec=210.0)
    assistant = Assistant(cache_with_structure)

    live = assistant.advise(playing, now=now)
    assert live.paused is False

    stopped = assistant.advise(playing, now=now + 30.0, level=0.0)
    assert stopped.paused
    assert stopped.quiet
    # Позиция замерла там, где её слышали в последний раз.
    assert stopped.position_sec == pytest.approx(playing.position_sec)
    assert stopped.seconds_to_mix == pytest.approx(live.seconds_to_mix, abs=0.5)
    assert "паузе" in stopped.pause_note


def test_paused_advice_does_not_keep_counting(cache_with_structure: Cache) -> None:
    """Досчёт до текущего момента на паузе тоже должен молчать."""
    now = time.monotonic()
    playing = NowPlaying("1", 30.0, detected_at=now, votes=200, distinct_hashes=150,
                         duration_sec=210.0)
    stopped = Assistant(cache_with_structure).advise(playing, now=now + 30.0, level=0.0)

    assert stopped.at_time(now + 60.0) is stopped


def test_sound_without_recognition_is_not_called_a_pause(
    cache_with_structure: Cache,
) -> None:
    """Звук идёт, но не узнаётся — это другая беда, и говорить надо иначе."""
    now = time.monotonic()
    playing = NowPlaying("1", 30.0, detected_at=now, votes=200, distinct_hashes=150,
                         duration_sec=210.0)
    loud = Assistant(cache_with_structure).advise(playing, now=now + 30.0, level=0.2)

    assert loud.paused
    assert loud.quiet is False
    assert "не узнаю" in loud.pause_note


# --- отыгранное ---------------------------------------------------------


@pytest.fixture
def wide_cache(tmp_path: Path) -> Cache:
    """Коллекция побольше: на двух треках отсев отыгранного не проверить."""
    from rbmate.sources import Collection, RawTrack
    from tests.test_cache import sample_analysis

    tracks = [
        RawTrack(str(i), f"C:/Music/Set/{i}.mp3", f"Трек {i}", "Кто-то",
                 bpm=128.0, key_raw="Am", duration_sec=210, analysed=True)
        for i in range(1, 7)
    ]
    cache = Cache(tmp_path / "wide.db")
    cache.sync(Collection(tracks=tracks, source_name="fixture"), Filters(),
               hash_files=False)
    for track in tracks:
        cache.save_analysis(track.rekordbox_id, sample_analysis(bars=96))
    yield cache
    cache.close()


def test_played_tracks_stop_being_offered(wide_cache: Cache) -> None:
    """Кончившийся трек всплывал первым же кандидатом: сам себе он идеален."""
    now = time.monotonic()
    assistant = Assistant(wide_cache)

    first = assistant.advise(playing_now("1"), now=now)
    assert "2" in [c.track.track_id for c in first.candidates]

    # Теперь играет второй. Первый уже отзвучал и предлагаться не должен.
    second = assistant.advise(playing_now("2"), now=now)
    assert "1" not in [c.track.track_id for c in second.candidates]
    assert second.candidates


def test_second_deck_is_not_offered_either(wide_cache: Cache) -> None:
    """Трек, который уже запустили вторым, советовать поздно."""
    now = time.monotonic()
    advice = Assistant(wide_cache).advise(
        playing_now("1"), playing_now("3"), now=now
    )
    assert "3" not in [c.track.track_id for c in advice.candidates]


def test_pool_comes_back_when_everything_has_played(wide_cache: Cache) -> None:
    """Оставить диджея совсем без кандидатов хуже, чем повториться."""
    now = time.monotonic()
    assistant = Assistant(wide_cache)
    assistant.played = {t.track_id for t in assistant.pool()}

    again = assistant.advise(playing_now("1"), now=now)
    assert again.candidates
    assert any("уже играло" in note for note in again.notes)


def test_advice_counts_down_between_recognitions(cache_with_structure: Cache) -> None:
    """Опознание идёт раз в несколько секунд, а секунды тикают каждую секунду.

    Без этого отсчёт замирал и прыгал разом: 22, 19, 14, 12.
    """
    now = time.monotonic()
    advice = Assistant(cache_with_structure).advise(playing_now(), now=now)
    assert advice.seconds_to_mix is not None

    later = advice.at_time(now + 5.0)
    assert later.seconds_to_mix == pytest.approx(advice.seconds_to_mix - 5.0)
    assert later.position_sec == pytest.approx(advice.position_sec + 5.0)
    assert later.remaining_sec == pytest.approx(advice.remaining_sec - 5.0)
    # Точки во времени трека от этого не двигаются: они привязаны к самому треку.
    assert later.mix_at_sec == advice.mix_at_sec
    assert later.mix_end_sec == advice.mix_end_sec


def test_countdown_follows_the_pitch_fader(cache_with_structure: Cache) -> None:
    """Разогнанная дека проходит трек быстрее, а реальные секунды тикают так же."""
    now = time.monotonic()
    advice = Assistant(cache_with_structure).advise(playing_now(tempo_shift=-5.0), now=now)
    later = advice.at_time(now + 10.0)

    assert advice.playback_rate > 1.0
    assert later.position_sec == pytest.approx(
        advice.position_sec + 10.0 * advice.playback_rate
    )
    assert later.seconds_to_mix == pytest.approx(advice.seconds_to_mix - 10.0)


def test_advice_without_a_track_is_not_projected() -> None:
    empty = Advice(notes=["слушаю"])
    assert empty.at_time(time.monotonic() + 60) is empty


def test_urgency_changes_with_the_countdown() -> None:
    assert Advice(seconds_to_mix=120.0).urgency == "calm"
    assert Advice(seconds_to_mix=20.0).urgency == "soon"
    assert Advice(seconds_to_mix=0.0).urgency == "now"
    assert Advice(seconds_to_mix=None).urgency == "unknown"
    assert Advice(seconds_to_mix=-5.0).mixing_now


def test_deck_bpm_follows_the_pitch_fader(cache_with_structure: Cache) -> None:
    playing = playing_now(tempo_shift=-5.66)
    advice = Assistant(cache_with_structure).advise(playing)
    assert advice.deck_bpm is not None
    assert advice.playing is not None
    assert advice.deck_bpm > advice.playing.bpm
    assert any("разогнана" in note for note in advice.notes)


def test_advice_reports_the_second_track(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now("1"), playing_now("2"))
    assert advice.also_playing is not None
    assert advice.also_playing.track_id == "2"


def test_advice_excludes_the_current_track_from_candidates(
    cache_with_structure: Cache,
) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now("1"))
    assert "1" not in [c.track.track_id for c in advice.candidates]


def test_advice_survives_a_track_missing_from_the_cache(
    cache_with_structure: Cache,
) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now("нет такого"))
    assert advice.playing is None
    assert advice.notes


def test_assistant_reuses_loaded_analyses(cache_with_structure: Cache) -> None:
    """Подбор идёт раз в несколько секунд, ходить в базу каждый раз незачем."""
    assistant = Assistant(cache_with_structure)
    assistant.advise(playing_now())
    first = assistant.analysis("1")
    assert assistant.analysis("1") is first


def test_playlist_filter_narrows_the_pool(cache_with_structure: Cache) -> None:
    assistant = Assistant(cache_with_structure, playlist="нет такого плейлиста")
    assert assistant.advise(playing_now()).candidates == []


# --- полезная нагрузка --------------------------------------------------


def test_snapshot_keeps_counting_without_new_recognitions(
    cache_with_structure: Cache,
) -> None:
    """Сервер отдаёт состояние на сейчас, а не на момент последнего опознания."""
    state = SharedState()
    state.update(
        Assistant(cache_with_structure).advise(playing_now()), ListenerState()
    )

    first = state.snapshot()
    time.sleep(1.1)
    second = state.snapshot()

    assert second["mix"]["in_sec"] < first["mix"]["in_sec"]
    assert second["playing"]["position_sec"] > first["playing"]["position_sec"]
    # Сам совет при этом не пересчитывался: кандидаты те же.
    assert [c["id"] for c in second["candidates"]] == [c["id"] for c in first["candidates"]]


def test_payload_when_nothing_is_recognised() -> None:
    payload = build_payload(None, ListenerState(source_name="петля"))
    assert payload["playing"] is None
    assert payload["source"] == "петля"
    assert payload["notes"]


def test_payload_carries_everything_the_page_needs(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now())
    payload = build_payload(advice, ListenerState(source_name="файл", recognized=3))

    assert payload["playing"]["label"]
    assert payload["playing"]["position"] == "1:00"
    assert payload["mix"]["urgency"] in ("calm", "soon", "now", "unknown")
    assert payload["candidates"]
    first = payload["candidates"][0]
    assert {"label", "score", "why", "steps", "overlap_bars"} <= set(first)


def test_payload_carries_both_ends_of_the_transition(cache_with_structure: Cache) -> None:
    """«Начинай на 2:52» без «и закончи к 3:24» — половина ответа."""
    advice = Assistant(cache_with_structure).advise(playing_now())
    payload = build_payload(advice, ListenerState())

    assert payload["mix"]["at"] != "—"
    assert payload["mix"]["end"] != "—"
    assert payload["mix"]["end_sec"] > payload["mix"]["at_sec"]

    timing = payload["candidates"][0]["timing"]
    assert timing["start"] == payload["mix"]["at"]
    assert timing["end"] == payload["mix"]["end"]
    assert {"cue", "cue_end", "cue_from_start", "next_out"} <= set(timing)


def test_payload_says_which_playlist_each_track_is_from(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now())
    payload = build_payload(advice, ListenerState())

    assert payload["playing"]["playlists"] == ["Night Set"]
    assert payload["candidates"][0]["playlists"] == ["Night Set"]


def test_payload_is_json_serialisable(cache_with_structure: Cache) -> None:
    advice = Assistant(cache_with_structure).advise(playing_now())
    text = json.dumps(build_payload(advice, ListenerState()), ensure_ascii=False)
    assert "playing" in text


# --- сервер -------------------------------------------------------------


@pytest.fixture
def server(cache_with_structure: Cache):  # type: ignore[no-untyped-def]
    from rbmate.config import Config
    from rbmate.webapi import Backend

    state = SharedState()
    advice = Assistant(cache_with_structure).advise(playing_now())
    state.update(advice, ListenerState(source_name="проверка", recognized=1))
    backend = Backend(Config(cache_path=cache_with_structure.path))

    # Порт 0 — операционная система сама выдаст свободный, тесты не подерутся.
    httpd, _ = serve_in_background(state, backend, "127.0.0.1", 0)
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def fetch(url: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read()


def test_page_is_served(server: str) -> None:
    status, body = fetch(server + "/")
    assert status == 200
    assert b"rbmate" in body


def test_page_has_no_external_dependencies(server: str) -> None:
    """За пультом интернета может не быть: страница обязана работать сама по себе."""
    _, body = fetch(server + "/")
    text = body.decode("utf-8")
    assert "http://" not in text.replace("http://127.0.0.1", "")
    assert "https://" not in text


def test_page_brings_its_own_fonts_and_icons(server: str) -> None:
    """Макет пришёл на Tailwind и шрифтах Google — из страницы это должно уйти.

    Проверка отдельно от общей: там ловится любой адрес, а здесь именно то, чем
    обычно и тянут чужое — подключение шрифта, иконочный шрифт, внешний скрипт.
    """
    text = fetch(server + "/")[1].decode("utf-8")
    for forbidden in ("fonts.googleapis", "cdn.tailwindcss", "material-symbols",
                      "<link", "@import", "@font-face"):
        assert forbidden not in text, f"в странице осталось {forbidden}"
    # Иконки рисуются разметкой, а не шрифтом: svg без внешнего пространства имён.
    assert "<svg viewBox=" in text
    assert "xmlns" not in text


def test_api_returns_the_state(server: str) -> None:
    status, body = fetch(server + "/api/state")
    assert status == 200
    payload = json.loads(body)
    assert payload["playing"]["label"]
    assert payload["source"] == "проверка"


def test_unknown_path_is_404(server: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as info:
        fetch(server + "/nothing-here")
    assert info.value.code == 404


def test_shared_state_updates_are_visible(server: str, cache_with_structure: Cache) -> None:
    _, body = fetch(server + "/api/state")
    assert json.loads(body)["playing"]["label"]


# --- экраны интерфейса --------------------------------------------------


def test_library_endpoint_lists_tracks(server: str) -> None:
    _, body = fetch(server + "/api/tracks")
    payload = json.loads(body)
    assert payload["total"] >= 2
    assert {"id", "title", "artist", "bpm", "camelot"} <= set(payload["tracks"][0])


def test_library_search_filters(server: str) -> None:
    _, body = fetch(server + "/api/tracks?q=" + urllib.parse.quote("Alpha"))
    assert json.loads(body)["total"] == 1


def test_library_camelot_filter(server: str) -> None:
    _, body = fetch(server + "/api/tracks?camelot=8A")
    for track in json.loads(body)["tracks"]:
        assert track["camelot"] == "8A"


def test_facets_offer_real_choices(server: str) -> None:
    payload = json.loads(fetch(server + "/api/facets")[1])
    assert payload["camelot"]
    assert payload["counts"]["total"] >= 2


def test_track_endpoint_returns_candidates(server: str) -> None:
    payload = json.loads(fetch(server + "/api/track?id=1")[1])
    assert payload["track"]["id"] == "1"
    assert payload["analysis"]["total_bars"] > 0
    assert payload["candidates"]
    assert "1" not in [c["id"] for c in payload["candidates"]]


def test_library_shows_which_playlist_a_track_is_from(server: str) -> None:
    payload = json.loads(fetch(server + "/api/tracks")[1])
    by_id = {t["id"]: t for t in payload["tracks"]}
    assert by_id["1"]["playlists"] == ["Night Set"]


def test_track_endpoint_gives_the_times_for_both_decks(server: str) -> None:
    payload = json.loads(fetch(server + "/api/track?id=1")[1])
    analysis = payload["analysis"]
    assert analysis["cue"] != "—"
    assert analysis["mix_in"] != "—"
    assert analysis["mix_out"] != "—"

    plan = payload["candidates"][0]["plan"]
    assert plan is not None
    assert plan["end_sec"] > plan["start_sec"]
    assert plan["steps"]
    assert payload["track"]["playlists"] == ["Night Set"]


def test_folders_endpoint_offers_the_whole_collection_first(server: str) -> None:
    payload = json.loads(fetch(server + "/api/folders")[1])
    assert payload["all"] is True
    assert payload["chosen"] == []
    assert {f["name"] for f in payload["folders"]} == {"Set"}
    # Пока не выбрано ничего, включёнными показываются все.
    assert all(f["on"] for f in payload["folders"])


def test_choosing_folders_narrows_the_pool(server: str, cache_with_structure: Cache) -> None:
    """Выбор папок должен доезжать до подбора, а не только до настроек."""
    from rbmate.assistant import Assistant

    assistant = Assistant(cache_with_structure)
    assert {t.folder for t in assistant.pool()} == {"Set"}

    assistant.set_folders(["нет такой папки"])
    assert assistant.pool() == []

    assistant.set_folders([])
    assert assistant.pool()


def test_wave_endpoint_returns_bytes(server: str, cache_with_structure: Cache) -> None:
    from rbmate.analysis import WAVE_STRIDE, pack_wave

    analysis = cache_with_structure.load_analysis("1")
    assert analysis is not None
    analysis.wave = pack_wave([0.5] * 200, [(0.9, 0.3, 0.1)] * 200, 20.0)
    cache_with_structure.save_analysis("1", analysis)

    status, body = fetch(server + "/api/wave?id=1")
    assert status == 200
    assert len(body) == len(analysis.wave)
    assert len(body) % WAVE_STRIDE == 0


def test_wave_endpoint_is_404_without_data(server: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as info:
        fetch(server + "/api/wave?id=2")
    assert info.value.code == 404


def test_art_endpoint_is_404_when_there_is_none(server: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as info:
        fetch(server + "/api/art?id=1")
    assert info.value.code == 404


def test_art_is_read_from_the_share_folder(
    cache_with_structure: Cache, tmp_path: Path
) -> None:
    from rbmate.config import Config
    from rbmate.webapi import Backend

    share = tmp_path / "share"
    (share / "PIONEER" / "Artwork" / "aa").mkdir(parents=True)
    jpeg = share / "PIONEER" / "Artwork" / "aa" / "artwork.jpg"
    jpeg.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 64)
    cache_with_structure.conn.execute(
        "UPDATE tracks SET art_path = ? WHERE rekordbox_id = '1'",
        ("/PIONEER/Artwork/aa/artwork.jpg",),
    )
    cache_with_structure.conn.commit()

    backend = Backend(
        Config(cache_path=cache_with_structure.path, share_dir=share, db_path=tmp_path / "m.db")
    )
    assert backend.art("1") == jpeg.read_bytes()


def test_art_refuses_to_leave_the_share_folder(
    cache_with_structure: Cache, tmp_path: Path
) -> None:
    """Путь приходит из базы, но выпускать сервер за пределы каталога нельзя."""
    from rbmate.config import Config
    from rbmate.webapi import Backend

    share = tmp_path / "share"
    share.mkdir()
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"\xff\xd8secret")
    cache_with_structure.conn.execute(
        "UPDATE tracks SET art_path = ? WHERE rekordbox_id = '1'", ("/../secret.jpg",)
    )
    cache_with_structure.conn.commit()

    backend = Backend(
        Config(cache_path=cache_with_structure.path, share_dir=share, db_path=tmp_path / "m.db")
    )
    assert backend.art("1") is None


def test_track_card_carries_tips_about_this_track(server: str) -> None:
    """Советы должны быть про этот трек, а не общие слова про уровни."""
    payload = json.loads(fetch(server + "/api/track?id=1")[1])
    tips = payload["tips"]
    assert tips
    # Тональность и темп называются конкретные, взятые у трека.
    assert any("8A" in tip for tip in tips), tips
    assert any("BPM" in tip for tip in tips)
    # И про строение: у фикстуры интро в восемь тактов.
    assert any("нтро" in tip for tip in tips)


def test_tips_survive_a_track_without_analysis(cache_with_structure: Cache) -> None:
    from rbmate.webapi import mixing_tips

    track = cache_with_structure.get("1")
    assert track is not None
    tips = mixing_tips(track, None)
    assert tips
    assert any("не разобрана" in tip for tip in tips)


def test_session_report_says_what_to_practise(cache_with_structure: Cache) -> None:
    """Счётчик «темп разъезжался: 3» называет болезнь, но не лечение."""
    from rbmate.webapi import session_verdict

    assert "Переходов" in session_verdict(0.0, {}, 0)
    good = session_verdict(0.9, {}, 4)
    assert "чисто" in good
    poor = session_verdict(0.2, {"tempo": 3, "beat": 1}, 4)
    assert "темп разъезжается" in poor


def test_drill_names_the_fix(cache_with_structure: Cache) -> None:
    from rbmate.coach import DRILLS, drill_for

    for kind in DRILLS:
        drill = drill_for(kind, 2)
        assert drill["title"]
        assert len(str(drill["advice"])) > 40, kind
        assert drill["times"] == 2
    # Незнакомый вид ошибки не должен ронять разбор.
    assert drill_for("новый", 1)["title"] == "новый"


def test_track_endpoint_on_unknown_id(server: str) -> None:
    url = server + "/api/track?id=" + urllib.parse.quote("нет такого")
    assert "error" in json.loads(fetch(url)[1])


def test_settings_endpoint(server: str) -> None:
    payload = json.loads(fetch(server + "/api/settings")[1])
    assert "weights" in payload
    assert payload["counts"]["total"] >= 2


def test_sessions_endpoint_is_a_list(server: str) -> None:
    assert isinstance(json.loads(fetch(server + "/api/sessions")[1]), list)


def test_session_endpoint_on_unknown_id(server: str) -> None:
    assert "error" in json.loads(fetch(server + "/api/session?id=999")[1])


def test_api_errors_do_not_crash_the_page(server: str) -> None:
    """Кривой параметр должен вернуть ошибку в JSON, а не уронить сервер."""
    url = server + "/api/session?id=" + urllib.parse.quote("неЧисло")
    status, body = fetch(url)
    assert status == 200
    assert "error" in json.loads(body)
    # Сервер после этого обязан продолжать отвечать.
    assert fetch(server + "/api/settings")[0] == 200


def test_page_mentions_every_screen(server: str) -> None:
    text = fetch(server + "/")[1].decode("utf-8")
    for screen in ("Сейчас", "Библиотека", "Сессии", "Настройки"):
        assert screen in text


def test_local_addresses_are_usable_from_another_device() -> None:
    """То, что набирают на планшете. Свой адрес и «сеть не поднялась» — не годятся."""
    from rbmate.web import local_addresses

    for address in local_addresses():
        assert not address.startswith("127.")
        assert not address.startswith("169.254.")
        assert address.count(".") == 3
    # Повторный вызов не должен ничего накапливать и обязан дать то же самое.
    assert local_addresses() == local_addresses()


def test_page_counts_down_on_its_own(server: str) -> None:
    """Отсчёт рисует сама страница: ждать ответа сервера он не должен.

    Иначе цифра дёргается на каждой задержке сети и на каждом пропущенном
    опознании — ровно то, что было видно как 22, 19, 14, 12.
    """
    text = fetch(server + "/")[1].decode("utf-8")
    assert "tickCount" in text
    assert "performance.now()" in text
    # И каркас не перерисовывается каждую секунду поверх нарисованного отсчёта.
    assert "shellFor" in text


def test_page_survives_losing_the_server(server: str) -> None:
    """Планшет уходит в сон, Wi-Fi моргает — экран не должен молча замирать."""
    text = fetch(server + "/")[1].decode("utf-8")
    assert "setOffline" in text
    assert "нет связи с программой" in text
    # Устаревшие цифры приглушаются, чтобы им не верили.
    assert "body.stale" in text


def test_page_draws_both_decks(server: str) -> None:
    """Две волны — то, ради чего экран и открывают: где деки друг относительно друга."""
    text = fetch(server + "/")[1].decode("utf-8")
    assert 'id="decks"' in text
    assert "drawDecks" in text
    assert "playhead" in text          # красная черта «сейчас»
    assert "drawBars" in text          # деления тактов
