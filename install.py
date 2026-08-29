"""Установка rbmate для человека, который не открывает командную строку.

Запускается из Ustanovka.bat системным Python — тем, что стоит в Windows. Создаёт
рабочую папку .venv, ставит туда библиотеки и объясняет по-русски, что происходит.

Здесь нельзя пользоваться ничем, кроме стандартной библиотеки: пакеты ещё не стоят,
в том числе rich.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / "Scripts" / "python.exe"
LINE = "=" * 52


def say(text: str = "") -> None:
    print(text, flush=True)


def head(text: str) -> None:
    say()
    say("  " + LINE)
    say("   " + text)
    say("  " + LINE)
    say()


def fail(text: str, *steps: str) -> int:
    say()
    say("  ОШИБКА: " + text)
    if steps:
        say()
        say("  Что делать:")
        for step in steps:
            say("    " + step)
    say()
    input("  Нажми Enter, чтобы закрыть окно...")
    return 1


def run(*args: str) -> int:
    return subprocess.call(list(args))


def main() -> int:
    head("rbmate — установка")
    say("  Это нужно сделать один раз.")
    say("  Программа скачает из интернета всё необходимое.")
    say("  Займёт несколько минут.")
    say()
    input("  Нажми Enter, чтобы начать...")

    version = sys.version_info
    say()
    say(f"  [1 из 3] Python {version.major}.{version.minor}.{version.micro} — годится.")
    if version < (3, 11):
        return fail(
            f"нужен Python 3.11 или новее, а стоит {version.major}.{version.minor}.",
            "1. Открой https://www.python.org/downloads/",
            "2. Скачай и установи свежую версию",
            "3. Не забудь галочку «Add python.exe to PATH» внизу окна установщика",
        )

    say()
    say("  [2 из 3] Готовлю рабочую папку...")
    if not VENV_PYTHON.exists():
        if run(sys.executable, "-m", "venv", str(VENV)) != 0:
            return fail(
                "не удалось создать рабочую папку .venv",
                "Попробуй запустить установку ещё раз.",
                "Если не помогает — перенеси папку с программой туда,",
                "где в пути нет длинных или необычных названий.",
            )
    say("  Готово.")

    say()
    say("  [3 из 3] Скачиваю библиотеки. Это самая долгая часть, подожди...")
    say()
    run(str(VENV_PYTHON), "-m", "pip", "install", "--upgrade", "pip", "--quiet")
    if run(str(VENV_PYTHON), "-m", "pip", "install", "-e", str(ROOT), "--quiet") != 0:
        return fail(
            "не удалось скачать библиотеки.",
            "1. Проверь, что интернет работает",
            "2. Запусти установку ещё раз",
        )

    head("Готово!")
    say("  Дальше запускай файл   rbmate.bat")
    say()
    say("  Первым делом выбери в меню пункт 2 —")
    say("  «Прочитать мою коллекцию». Перед этим закрой rekordbox.")
    say()
    input("  Нажми Enter, чтобы закрыть окно...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
