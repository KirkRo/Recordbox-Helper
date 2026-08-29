"""Мастер первого запуска: три шага на одном экране.

Раньше путь новичка был разорван: источник музыки жил на экране «Данные», а
выбор звукового входа — в «Настройках». Человек, открывший программу впервые,
не знал ни про то, ни про другое, и до работающего состояния не доходил.

Главное свойство, которое проверяют эти тесты: **шаги показывают правду, а не
память о нажатых кнопках**. Поэтому мастер можно открыть повторно, и он не
соврёт о том, что уже сделано.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

import pytest

from rbmate.cache import Cache
from rbmate.config import Config, Filters, load_config, save_config
from rbmate.sources import Collection
from rbmate.web import SharedState, serve_in_background
from rbmate.webapi import Backend


@pytest.fixture
def backend(tmp_path: Path, sample_collection: Collection) -> Backend:
    cache_path = tmp_path / "c.db"
    with Cache(cache_path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
    return Backend(Config(cache_path=cache_path, index_path=tmp_path / "fp.npz"))


@pytest.fixture
def server(backend: Backend):
    httpd, _ = serve_in_background(SharedState(), backend, "127.0.0.1", 0)
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as answer:
        return json.loads(answer.read())


def post(url: str) -> dict:
    request = urllib.request.Request(url, method="POST")
    with urllib.request.urlopen(request, timeout=5) as answer:
        return json.loads(answer.read())


# --- состояние шагов ------------------------------------------------------


def test_source_is_rekordbox_until_a_folder_is_chosen(backend: Backend) -> None:
    assert backend.wizard()["source"]["kind"] == "rekordbox"
    backend.config.music_folder = Path("D:/Музыка")
    assert backend.wizard()["source"]["kind"] == "folder"
    assert "Музыка" in backend.wizard()["source"]["folder"]


def test_collection_is_ready_when_there_are_tracks(backend: Backend) -> None:
    """Готовность считается по трекам, а не по тому, нажимали ли «Подготовить»."""
    state = backend.wizard()
    assert state["collection"]["playable"] > 0
    assert state["collection"]["ready"] is True


def test_empty_collection_is_not_ready(tmp_path: Path) -> None:
    empty = Backend(Config(cache_path=tmp_path / "empty.db", index_path=tmp_path / "n.npz"))
    state = empty.wizard()
    assert state["collection"]["playable"] == 0
    assert state["collection"]["ready"] is False


def test_listening_is_not_ready_without_a_chosen_input(backend: Backend, monkeypatch) -> None:
    monkeypatch.setattr(backend, "devices", lambda: [
        {"id": 0, "name": "Микрофон", "channels": 1, "chosen": False, "suggested": False},
        {"id": 1, "name": "Стерео микшер", "channels": 2, "chosen": False, "suggested": True},
    ])
    state = backend.wizard()
    assert state["listening"]["ready"] is False
    # Подсказка есть даже без выбора: человеку надо показать, что нажимать.
    assert state["listening"]["suggested"] == "Стерео микшер"


def test_listening_is_ready_once_an_input_is_chosen(backend: Backend, monkeypatch) -> None:
    monkeypatch.setattr(backend, "devices", lambda: [
        {"id": 1, "name": "Стерео микшер", "channels": 2, "chosen": True, "suggested": True},
    ])
    state = backend.wizard()
    assert state["listening"]["ready"] is True
    assert state["listening"]["chosen"] == "Стерео микшер"


def test_missing_sound_library_does_not_break_the_wizard(backend: Backend, monkeypatch) -> None:
    """Без звуковой библиотеки мастер обязан открыться и показать первые два шага."""
    monkeypatch.setattr(backend, "devices", list)
    state = backend.wizard()
    assert state["listening"]["available"] is False
    assert state["listening"]["ready"] is False
    assert state["collection"]["ready"] is True


# --- отметка «пройдено» ---------------------------------------------------


def test_finishing_is_remembered(backend: Backend, tmp_path: Path, monkeypatch) -> None:
    saved = tmp_path / "config.json"
    monkeypatch.setattr("rbmate.config.config_path", lambda: saved)

    assert backend.wizard()["done"] is False
    backend.finish_wizard()
    assert backend.wizard()["done"] is True
    assert json.loads(saved.read_text(encoding="utf-8"))["wizard_done"] is True


def test_flag_survives_saving_and_loading(tmp_path: Path, monkeypatch) -> None:
    saved = tmp_path / "config.json"
    monkeypatch.setattr("rbmate.config.config_path", lambda: saved)
    config = Config(wizard_done=True)
    save_config(config)
    assert load_config().wizard_done is True


def test_old_config_without_the_flag_reads_as_not_done(tmp_path: Path, monkeypatch) -> None:
    """Настройки от прошлой версии не должны мешать: мастер просто покажется."""
    saved = tmp_path / "config.json"
    saved.write_text(json.dumps({"licence_key": ""}), encoding="utf-8")
    monkeypatch.setattr("rbmate.config.config_path", lambda: saved)
    assert load_config().wizard_done is False


# --- через сеть -----------------------------------------------------------


def test_wizard_is_served_and_can_be_finished(server: str) -> None:
    state = get(server + "/api/wizard")
    assert state["done"] is False
    assert set(state) >= {"source", "collection", "listening", "devices"}

    assert post(server + "/api/wizard?done=1")["done"] is True
    assert get(server + "/api/wizard")["done"] is True

    # Отменить тоже можно: иначе мастер нельзя было бы вернуть, не правя файл.
    assert post(server + "/api/wizard?done=0")["done"] is False


def test_page_opens_the_wizard_on_the_first_run(server: str) -> None:
    """Проверяем саму страницу: экран есть, и на первом запуске она идёт туда."""
    with urllib.request.urlopen(server + "/", timeout=5) as answer:
        page = answer.read().decode("utf-8")
    assert "function viewWizard" in page
    assert "location.hash = 'wizard'" in page
    # Мастер должен открываться и потом, руками, из «Настроек».
    assert "location.hash='wizard'" in page
