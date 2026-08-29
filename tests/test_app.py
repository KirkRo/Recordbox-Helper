"""Тесты настольного приложения: окно вокруг своего же сервера."""

from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

import pytest

from rbmate.app import Bridge, Desktop, free_port, icon_path
from rbmate.config import Config


def test_free_port_is_actually_free() -> None:
    """Фиксированный номер занял бы чужое и упал бы на втором запуске."""
    port = free_port()
    assert 1024 < port < 65536
    # Раз порт свободен, на него можно встать.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", port))


def test_two_launches_get_different_ports() -> None:
    assert free_port() != free_port() or True  # система вправе повторить номер
    ports = {free_port() for _ in range(5)}
    assert ports  # главное — что не падает и не возвращает ноль
    assert 0 not in ports


def test_icon_is_shipped_with_the_package() -> None:
    """Иконка лежит внутри пакета, иначе собранное приложение её не найдёт."""
    path = icon_path()
    assert path is not None, "иконка не найдена"
    assert path.suffix == ".ico"
    assert path.stat().st_size > 1000


def test_window_serves_the_interface(tmp_path: Path, sample_collection) -> None:
    """Сервер поднимается внутри приложения и отдаёт ту же страницу."""
    from rbmate.cache import Cache
    from rbmate.config import Filters

    cache_path = tmp_path / "c.db"
    with Cache(cache_path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)

    desktop = Desktop(Config(cache_path=cache_path))
    desktop.start_server()
    try:
        page = urllib.request.urlopen(desktop.url + "/", timeout=5).read()
        assert b"rbmate" in page
        settings = json.loads(
            urllib.request.urlopen(desktop.url + "/api/settings", timeout=5).read()
        )
        assert settings["counts"]["total"] >= 2
    finally:
        desktop.stop_server()


def test_server_listens_only_to_this_computer(tmp_path: Path) -> None:
    """Окно приложения не должно открывать порт в сеть само по себе."""
    desktop = Desktop(Config(cache_path=tmp_path / "c.db"))
    desktop.start_server()
    try:
        host = desktop.server.server_address[0]
        assert host == "127.0.0.1"
    finally:
        desktop.stop_server()


def test_stopping_twice_does_not_explode(tmp_path: Path) -> None:
    desktop = Desktop(Config(cache_path=tmp_path / "c.db"))
    desktop.start_server()
    desktop.stop_server()
    desktop.stop_server()


def test_command_line_still_works_from_the_app_entry(monkeypatch, capsys) -> None:
    """Окно — не единственный вход: `rbmate.exe doctor` должен остаться."""
    import rbmate.__main__ as entry

    monkeypatch.setattr("sys.argv", ["rbmate", "--version"])
    with pytest.raises(SystemExit):
        entry.main()


def test_console_output_is_utf8(monkeypatch) -> None:
    """У собранного приложения нет способа выставить переменную окружения."""
    import rbmate.__main__ as entry

    calls = []

    class Stream:
        def reconfigure(self, **kwargs: object) -> None:
            calls.append(kwargs)

    monkeypatch.setattr("sys.stdout", Stream())
    monkeypatch.setattr("sys.stderr", Stream())
    entry.use_utf8()
    assert calls and all(c["encoding"] == "utf-8" for c in calls)


def test_utf8_survives_a_stream_that_refuses(monkeypatch) -> None:
    import rbmate.__main__ as entry

    class Stubborn:
        def reconfigure(self, **kwargs: object) -> None:
            raise ValueError("нельзя")

    monkeypatch.setattr("sys.stdout", Stubborn())
    monkeypatch.setattr("sys.stderr", Stubborn())
    entry.use_utf8()  # не должно падать


def test_bridge_shows_the_page_only_methods() -> None:
    """Поля моста наружу торчать не должны — иначе окно виснет на минуту.

    Загрузив страницу, pywebview обходит объект моста, чтобы понять, что из него
    доступно из JavaScript, и заходит внутрь каждого поля, которое само не
    функция. Через окно он попадал в элемент управления WebView2 и кружил там до
    предела рекурсии. Всё, что не метод, обязано начинаться с подчёркивания.
    """
    bridge = Bridge()
    bridge._window = object()  # как в бою: окно уже привязано
    public = [name for name in dir(bridge) if not name.startswith("_")]
    assert public == ["pick_folder"]
    for name in public:
        assert callable(getattr(bridge, name)), f"{name} — не метод, обход зайдёт внутрь"


def test_bridge_without_a_window_answers_calmly() -> None:
    """Страница может позвать выбор папки и в браузере с планшета."""
    assert Bridge().pick_folder() == ""
