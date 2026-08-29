"""Установка приложения в Windows: ярлык в меню Пуск и запись для «Программ и компонентов».

Почему установщик, а не «распакуй папку». Папка на рабочем столе легко теряется,
переименовывается и уносится в корзину вместе с настройками. Ярлыка в меню Пуск
нет, в списке установленных программ ничего не значится, и удалить программу
«как все» невозможно.

Три решения, которые стоит понимать, прежде чем что-то здесь менять.

**Ставим только для текущего пользователя.** В `%LOCALAPPDATA%\\Programs`, а не в
`Program Files`. Прав администратора не требуется вовсе: не нужно окно «разрешить
внести изменения», не нужна подпись ради него, и удалить программу человек может
сам. Запись об установке идёт в `HKEY_CURRENT_USER`, и она честно помечена как
установка для одного пользователя.

**Ярлык делается через PowerShell.** Формат `.lnk` двоичный и недокументированный,
а библиотеки для него (pywin32, winshell) тянут в сборку лишние мегабайты ради
десяти строк. PowerShell есть в любой Windows и умеет это штатно.

**Удаление откладывает само себя.** Работающий exe нельзя стереть, пока он
работает, а «Удалить» в Панели управления запускает именно его. Поэтому файлы
удаляет отдельная команда, которая ждёт, пока программа закроется.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import __version__

logger = logging.getLogger(__name__)

APP_NAME = "rbmate"
DISPLAY_NAME = "rbmate — помощник диджея"
PUBLISHER = "rbmate"
# Ключ в реестре. Своё имя, а не GUID: GUID нужен установщикам MSI, а человеку,
# который однажды полезет в реестр руками, понятное имя дороже.
REGISTRY_PATH = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"


class SetupError(Exception):
    """Установка не удалась. Сообщение уже написано по-русски."""


@dataclass(frozen=True)
class Places:
    """Куда всё ложится. Отдельным типом, чтобы это можно было проверить тестами."""

    target: Path
    shortcut: Path
    exe: Path

    @property
    def uninstall_command(self) -> str:
        return f'"{self.exe}" uninstall'


def places(root: Path | None = None, start_menu: Path | None = None) -> Places:
    """Пути установки. Аргументы нужны тестам, в бою берутся из системы."""
    base = root or Path(
        os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    ) / "Programs"
    menu = start_menu or Path(
        os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
    ) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    target = base / APP_NAME
    return Places(
        target=target,
        shortcut=menu / f"{APP_NAME}.lnk",
        exe=target / f"{APP_NAME}.exe",
    )


def source_folder() -> Path:
    """Откуда копировать: папка рядом с работающим exe.

    В собранном виде `sys.executable` — это сам `rbmate.exe`, и рядом с ним лежит
    всё остальное. Из исходников ставить нечего: там нет exe, и об этом надо
    сказать прямо, а не скопировать половину проекта.
    """
    if not getattr(sys, "frozen", False):
        raise SetupError(
            "Устанавливать нечего: программа запущена из исходников.\n"
            'Сначала собери приложение:  .venv\\Scripts\\python.exe "Разработка\\build_app.py"'
        )
    return Path(sys.executable).resolve().parent


def shortcut_script(
    shortcut: Path, exe: Path, arguments: str = "", description: str = DISPLAY_NAME
) -> str:
    """Команда PowerShell, которая делает ярлык. Отдельно — чтобы проверить тестом.

    Аргументы нужны для ярлыка «Установить»: он запускает тот же exe, но с
    командой `install`. Ярлык, в отличие от bat-файла, можно назвать по-русски —
    его имя лежит в файловой системе, а не читается в системной кодировке.
    """
    return (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut('"
        f"{shortcut}'); "
        f"$s.TargetPath = '{exe}'; "
        f"$s.Arguments = '{arguments}'; "
        f"$s.WorkingDirectory = '{exe.parent}'; "
        f"$s.IconLocation = '{exe},0'; "
        f"$s.Description = '{description}'; "
        "$s.Save()"
    )


def make_shortcut(
    shortcut: Path, exe: Path, arguments: str = "", description: str = DISPLAY_NAME
) -> None:
    from .audio import no_console

    shortcut.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         shortcut_script(shortcut, exe, arguments, description)],
        capture_output=True,
        creationflags=no_console(),
    )
    if result.returncode != 0 or not shortcut.exists():
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise SetupError(f"Не удалось создать ярлык в меню Пуск.\n{detail}")


def registry_values(place: Places, size_kb: int) -> dict[str, str | int]:
    """Что записывается в реестр, чтобы программа появилась в списке установленных."""
    return {
        "DisplayName": DISPLAY_NAME,
        "DisplayVersion": __version__,
        "Publisher": PUBLISHER,
        "DisplayIcon": f"{place.exe},0",
        "InstallLocation": str(place.target),
        "UninstallString": place.uninstall_command,
        "QuietUninstallString": place.uninstall_command + " --quiet",
        "EstimatedSize": size_kb,
        "NoModify": 1,
        "NoRepair": 1,
        # Установка для одного пользователя, без прав администратора.
        "SystemComponent": 0,
    }


def write_registry(place: Places, size_kb: int) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGISTRY_PATH) as key:
        for name, value in registry_values(place, size_kb).items():
            # Числа и строки записываются разными типами, и объединить ветки
            # нельзя: winreg разбирает тип значения по типу аргумента.
            if isinstance(value, int):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
            else:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def clear_registry() -> None:
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REGISTRY_PATH)
    except FileNotFoundError:
        pass


def folder_size_kb(folder: Path) -> int:
    total = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    return int(total / 1024)


def copy_app(source: Path, target: Path) -> None:
    """Копирует папку приложения. Старую версию заменяет, настройки не трогает.

    Настройки и кэш лежат в другом месте (`%APPDATA%` и `%LOCALAPPDATA%\\rbmate`),
    поэтому переустановка ничего не теряет — это и требовалось.
    """
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)


def install(place: Places | None = None, source: Path | None = None) -> Places:
    """Ставит программу: копия, ярлык, запись в реестре."""
    where = place or places()
    origin = source or source_folder()
    if origin.resolve() == where.target.resolve():
        raise SetupError("Программа уже стоит в этой папке — устанавливать нечего.")

    copy_app(origin, where.target)
    make_shortcut(where.shortcut, where.exe)
    write_registry(where, folder_size_kb(where.target))
    return where


def schedule_removal(target: Path) -> None:
    """Стирает папку после выхода: работающий exe удалить нельзя.

    Отдельный процесс cmd ждёт две секунды, потом удаляет папку и себя. Пауза —
    чтобы окно успело закрыться и отпустить файлы.
    """
    from .audio import no_console

    command = f'ping 127.0.0.1 -n 3 >nul & rmdir /s /q "{target}"'
    subprocess.Popen(
        ["cmd", "/c", command],
        creationflags=no_console(),
        close_fds=True,
    )


def uninstall(place: Places | None = None, remove_files: bool = True) -> Places:
    """Убирает ярлык и запись в реестре, затем откладывает удаление папки."""
    where = place or places()
    where.shortcut.unlink(missing_ok=True)
    clear_registry()
    if remove_files and where.target.exists():
        schedule_removal(where.target)
    return where


def is_installed(place: Places | None = None) -> bool:
    where = place or places()
    return where.exe.is_file()
