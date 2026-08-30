"""Тесты поиска базы и разрешения путей."""

from __future__ import annotations

import json
import pathlib
from pathlib import Path

import pytest

from rbmate import config as config_module
from rbmate.config import Config, autodetect_master_db
from rbmate.errors import DatabaseNotFoundError


def make_pioneer_tree(root: Path, db_relative: str = "rekordbox/master.db") -> Path:
    db = root / "Pioneer" / db_relative
    db.parent.mkdir(parents=True, exist_ok=True)
    db.write_bytes(b"not a real database")
    return db


def test_autodetect_reads_agent_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = make_pioneer_tree(tmp_path)
    options = tmp_path / "Pioneer" / "rekordboxAgent" / "storage" / "options.json"
    options.parent.mkdir(parents=True, exist_ok=True)
    options.write_text(
        json.dumps({"options": [["port", 30001], ["db-path", str(db)]]}), encoding="utf-8"
    )

    monkeypatch.setattr(config_module, "pioneer_app_dir", lambda: tmp_path / "Pioneer")
    assert autodetect_master_db() == db


def test_autodetect_falls_back_to_default_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Если options.json нет или он битый, ищем базу там, где она лежит обычно."""
    db = make_pioneer_tree(tmp_path)
    options = tmp_path / "Pioneer" / "rekordboxAgent" / "storage" / "options.json"
    options.parent.mkdir(parents=True, exist_ok=True)
    options.write_text("{ это не json", encoding="utf-8")

    monkeypatch.setattr(config_module, "pioneer_app_dir", lambda: tmp_path / "Pioneer")
    assert autodetect_master_db() == db


def test_autodetect_returns_none_without_pioneer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config_module, "pioneer_app_dir", lambda: None)
    assert autodetect_master_db() is None


def test_resolved_db_path_prefers_explicit_setting(tmp_path: Path) -> None:
    explicit = tmp_path / "custom.db"
    explicit.write_bytes(b"x")
    assert Config(db_path=explicit).resolved_db_path() == explicit


def test_resolved_db_path_explains_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config_module, "autodetect_master_db", lambda: None)
    with pytest.raises(DatabaseNotFoundError) as info:
        Config().resolved_db_path()
    assert info.value.hint


def test_config_dirs_are_platform_specific() -> None:
    assert config_module.user_config_dir().name == "rbmate"
    assert config_module.user_data_dir().name == "rbmate"


def test_apply_overrides_does_not_mutate_original(tmp_path: Path) -> None:
    original = Config()
    changed = config_module.apply_overrides(original, db=tmp_path / "a.db")
    assert original.db_path is None
    assert changed.db_path == tmp_path / "a.db"


def test_apply_overrides_without_arguments_returns_same_object() -> None:
    original = Config()
    assert config_module.apply_overrides(original) is original


# --- сторож настоящих настроек --------------------------------------------


def test_tests_never_see_the_real_settings() -> None:
    """Дважды тесты стёрли настоящие настройки пользователя. Больше не должны.

    Первый раз тест мастера записал в них пути во временную папку pytest,
    второй раз тест «забыть всё» удалил файл целиком. Оба раза виновата была
    подмена по имени: её обходил модуль, который связал имя при импорте.

    Теперь путь уводят переменные среды, и этот тест проверяет именно результат,
    а не способ: куда бы ни считался путь, он обязан оказаться не там, где живут
    настоящие настройки.
    """
    import os

    from rbmate.config import config_path, user_data_dir

    settings = config_path()
    data = user_data_dir()

    for path in (settings, data):
        assert "pytest" in str(path).lower() or "temp" in str(path).lower(), (
            f"тест видит настоящий путь: {path}"
        )

    # И сам домашний каталог не должен просвечивать.
    real = os.path.expanduser("~")
    assert not str(settings).startswith(str(pathlib.Path(real) / "AppData" / "Roaming" / "rbmate"))


def test_forgetting_everything_cannot_reach_the_real_config(tmp_path) -> None:
    """Удаление данных обязано считать путь через модуль, а не по связанному имени.

    Проверяем не текст кода, а поведение: подменяем путь там, где он считается,
    и смотрим, что удалено именно подменённое.
    """
    from rbmate.config import Config, config_path
    from rbmate.webapi import Backend

    settings = config_path()
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text("{}", encoding="utf-8")

    backend = Backend(Config(cache_path=tmp_path / "c.db", index_path=tmp_path / "i.npz"))
    answer = backend.forget_everything("удалить")

    assert str(settings) in answer["removed"]
    assert not settings.exists()
