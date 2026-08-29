"""Установка в Windows: ярлык в меню Пуск и удаление через список программ.

Проверяется всё, кроме двух вещей, которые нельзя трогать в тестах: настоящий
реестр и настоящее меню Пуск. Копирование, пути, состав записи и текст команды
ярлыка — здесь; они и есть то место, где ошибаются.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from rbmate import winsetup
from rbmate.winsetup import Places, SetupError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="установка только для Windows")


@pytest.fixture
def fake_app(tmp_path: Path) -> Path:
    """Подобие собранной папки: exe и файл рядом с ним."""
    source = tmp_path / "dist" / "rbmate"
    (source / "_internal").mkdir(parents=True)
    (source / "rbmate.exe").write_bytes(b"x" * 2048)
    (source / "_internal" / "ПОЛИТИКА.md").write_text("текст", encoding="utf-8")
    return source


@pytest.fixture
def where(tmp_path: Path) -> Places:
    return winsetup.places(root=tmp_path / "Programs", start_menu=tmp_path / "Menu")


# --- пути -----------------------------------------------------------------


def test_installs_for_one_user_without_admin() -> None:
    """В Program Files писать нельзя без прав администратора, значит и не пишем."""
    place = winsetup.places()
    assert "Program Files" not in str(place.target)
    assert place.target.name == "rbmate"
    assert place.shortcut.suffix == ".lnk"


def test_uninstall_command_points_at_the_installed_exe(where: Places) -> None:
    """Панель управления запускает именно эту строку — она должна быть в кавычках.

    Путь содержит пробелы почти всегда: «C:\\Users\\Имя Фамилия\\...». Без кавычек
    Windows выполнит первое слово и решит, что остальное — аргументы.
    """
    command = where.uninstall_command
    assert command.startswith('"')
    assert command.endswith('" uninstall')
    assert str(where.exe) in command


# --- копирование ----------------------------------------------------------


def test_copy_brings_the_whole_folder(fake_app: Path, tmp_path: Path) -> None:
    target = tmp_path / "target"
    winsetup.copy_app(fake_app, target)
    assert (target / "rbmate.exe").is_file()
    assert (target / "_internal" / "ПОЛИТИКА.md").read_text(encoding="utf-8") == "текст"


def test_reinstall_replaces_the_old_version(fake_app: Path, tmp_path: Path) -> None:
    """Переустановка не должна оставлять файлы, которых в новой версии нет."""
    target = tmp_path / "target"
    winsetup.copy_app(fake_app, target)
    (target / "лишний.txt").write_text("мусор", encoding="utf-8")
    winsetup.copy_app(fake_app, target)
    assert not (target / "лишний.txt").exists()
    assert (target / "rbmate.exe").is_file()


def test_installing_into_itself_is_refused(fake_app: Path) -> None:
    """Иначе копирование стёрло бы папку, из которой само и запущено."""
    place = Places(target=fake_app, shortcut=fake_app / "x.lnk", exe=fake_app / "rbmate.exe")
    with pytest.raises(SetupError):
        winsetup.install(place, source=fake_app)


def test_source_from_sources_is_refused() -> None:
    """Из исходников ставить нечего: exe ещё не собран, и надо сказать об этом."""
    with pytest.raises(SetupError, match="исходников"):
        winsetup.source_folder()


# --- ярлык ----------------------------------------------------------------


def test_shortcut_script_sets_target_icon_and_folder(where: Places) -> None:
    script = winsetup.shortcut_script(where.shortcut, where.exe)
    assert str(where.exe) in script
    # Рабочая папка обязательна: без неё программа стартует из System32 и не
    # находит свои файлы.
    assert f"WorkingDirectory = '{where.exe.parent}'" in script
    assert f"IconLocation = '{where.exe},0'" in script
    assert "$s.Save()" in script


def test_shortcut_is_actually_created(where: Places, fake_app: Path) -> None:
    """Настоящий PowerShell, настоящий .lnk — но во временной папке."""
    winsetup.copy_app(fake_app, where.target)
    winsetup.make_shortcut(where.shortcut, where.exe)
    assert where.shortcut.is_file()
    assert where.shortcut.stat().st_size > 0


# --- запись для «Программ и компонентов» ----------------------------------


def test_registry_entry_has_what_windows_shows(where: Places) -> None:
    values = winsetup.registry_values(where, size_kb=157000)
    assert values["DisplayName"].startswith("rbmate")  # type: ignore[union-attr]
    assert values["DisplayVersion"]
    assert values["UninstallString"] == where.uninstall_command
    assert values["InstallLocation"] == str(where.target)
    # «Изменить» и «Восстановить» программа не умеет — кнопок быть не должно.
    assert values["NoModify"] == 1
    assert values["NoRepair"] == 1
    # Скрытой записью помечать нельзя: тогда её не видно в списке программ.
    assert values["SystemComponent"] == 0


def test_size_is_reported_in_kilobytes(fake_app: Path) -> None:
    """Windows показывает размер в списке программ и ждёт килобайты."""
    assert winsetup.folder_size_kb(fake_app) >= 2


# --- установка целиком, мимо реестра --------------------------------------


def test_install_copies_and_makes_a_shortcut(
    where: Places, fake_app: Path, monkeypatch
) -> None:
    written: dict[str, object] = {}
    monkeypatch.setattr(
        winsetup, "write_registry",
        lambda place, size: written.update(place=place, size=size),
    )

    result = winsetup.install(where, source=fake_app)

    assert result.exe.is_file()
    assert result.shortcut.is_file()
    assert written["place"] == where
    assert int(written["size"]) > 0  # type: ignore[call-overload]
    assert winsetup.is_installed(where)


def test_uninstall_removes_the_shortcut_and_leaves_settings(
    where: Places, fake_app: Path, monkeypatch
) -> None:
    monkeypatch.setattr(winsetup, "write_registry", lambda place, size: None)
    monkeypatch.setattr(winsetup, "clear_registry", lambda: None)
    winsetup.install(where, source=fake_app)
    assert where.shortcut.is_file()

    # Файлы удаляет отдельный процесс с задержкой; в тесте он не нужен.
    winsetup.uninstall(where, remove_files=False)
    assert not where.shortcut.exists()


def test_uninstall_survives_a_missing_shortcut(where: Places, monkeypatch) -> None:
    """Человек мог удалить ярлык руками — падать из-за этого нельзя."""
    monkeypatch.setattr(winsetup, "clear_registry", lambda: None)
    winsetup.uninstall(where, remove_files=False)


def test_removal_command_waits_before_deleting(where: Places, monkeypatch) -> None:
    """Работающий exe стереть нельзя: команда обязана сначала подождать."""
    seen: dict[str, object] = {}
    monkeypatch.setattr(
        winsetup.subprocess, "Popen",
        lambda args, **kw: seen.update(args=args, kw=kw),
    )
    winsetup.schedule_removal(where.target)
    command = " ".join(seen["args"])  # type: ignore[arg-type]
    assert "ping" in command
    assert str(where.target) in command
    # И это не должно мигнуть чёрным окном поверх всего.
    assert seen["kw"]["creationflags"] != 0  # type: ignore[index]


# --- сообщения человеку ---------------------------------------------------


def test_message_goes_to_console_even_through_a_pipe(monkeypatch, capsys) -> None:
    """Через конвейер терминала нет, но вывод доходит — окно открывать нельзя.

    Стоило перепутать «нет терминала» с «нет вывода», и команда, запущенная из
    скрипта, вешалась на модальном окне, которого никто не видел и не закрывал.
    """
    from rbmate import cli

    class Piped:
        """Поток есть, терминала нет — ровно как при запуске через конвейер."""

        def isatty(self) -> bool:
            return False

        def write(self, text: str) -> int:
            return len(text)

        def flush(self) -> None:
            pass

    monkeypatch.setattr("sys.stdout", Piped())
    assert cli.has_console() is True

    boom = []
    monkeypatch.setattr(cli, "console", type("C", (), {
        "print": staticmethod(lambda text: boom.append(text))})())
    cli._tell("готово")
    assert boom == ["готово"]


def test_message_becomes_a_window_when_there_is_no_output(monkeypatch) -> None:
    """У собранного приложения потоков нет вовсе: тогда и нужно окно Windows."""
    from rbmate import cli

    monkeypatch.setattr("sys.stdout", None)
    assert cli.has_console() is False


def test_quiet_says_nothing(monkeypatch) -> None:
    from rbmate import cli

    monkeypatch.setattr(cli, "has_console", lambda: False)
    cli._tell("это не должно открыть окно", quiet=True)
