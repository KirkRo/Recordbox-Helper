"""Удаление rbmate и его следов.

Запускается системным Python, а не тем, что лежит в .venv: иначе Windows держит
файлы открытыми и папку потом не удалить.

Ничего не удаляет молча. Сначала показывает список с размерами, потом просит
подтверждение словом. Кэш загрузок pip спрашивается отдельно, потому что он общий
для всего Python на компьютере, а не только для rbmate.

Здесь только стандартная библиотека: к моменту запуска библиотек может уже не быть.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LINE = "=" * 56


@dataclass
class Target:
    path: Path
    title: str
    note: str = ""
    shared: bool = False


def size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    if path.is_file():
        return path.stat().st_size / 1024 / 1024
    total = 0
    for current, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(current) / name).stat().st_size
            except OSError:
                pass
    return total / 1024 / 1024


def say(text: str = "") -> None:
    print(text, flush=True)


def head(text: str) -> None:
    say()
    say("  " + LINE)
    say("   " + text)
    say("  " + LINE)
    say()


def home() -> Path:
    return Path.home()


def appdata(name: str) -> Path:
    base = os.environ.get(name)
    if base:
        return Path(base)
    kind = "Roaming" if name == "APPDATA" else "Local"
    return home() / "AppData" / kind


def collect() -> tuple[list[Target], Target | None]:
    targets = [
        Target(appdata("APPDATA") / "rbmate", "Настройки rbmate"),
        Target(appdata("LOCALAPPDATA") / "rbmate", "Кэш коллекции и отпечатки треков"),
        Target(home() / ".cache" / "torch", "Модель разбора голоса",
               "её качает только rbmate"),
    ]

    temp = os.environ.get("TEMP")
    if temp:
        for leftover in Path(temp).glob("rbmate_*"):
            targets.append(Target(leftover, f"Временный файл {leftover.name}"))

    pip_cache = appdata("LOCALAPPDATA") / "pip" / "cache"
    shared = Target(
        pip_cache, "Кэш загрузок pip",
        "ОБЩИЙ для всего Python на компьютере, не только для rbmate",
        shared=True,
    ) if pip_cache.exists() else None

    return [t for t in targets if t.path.exists()], shared


def remove(path: Path) -> str:
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return "удалено"
    except OSError as exc:
        return f"НЕ УДАЛОСЬ: {exc}"


def confirm(question: str, word: str) -> bool:
    say()
    say("  " + question)
    try:
        answer = input(f"  Напиши «{word}» и нажми Enter (или просто Enter — отмена): ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() == word


def main() -> int:
    head("rbmate — удаление")

    targets, pip_cache = collect()
    program_size = size_mb(ROOT)

    say("  Что будет удалено:")
    say()
    total = 0.0
    for target in targets:
        mb = size_mb(target.path)
        total += mb
        say(f"    {target.title}")
        say(f"      {target.path}")
        say(f"      {mb:,.0f} МБ" + (f"  ({target.note})" if target.note else ""))
        say()

    if not targets:
        say("    Ничего не найдено — похоже, уже удалено.")
        say()

    say(f"  Итого будет освобождено: {total:,.0f} МБ")
    say()
    say("  Папку с самой программой скрипт удалить не может —")
    say("  он лежит внутри неё. Её нужно будет перетащить в корзину вручную:")
    say(f"    {ROOT}")
    say(f"    ({program_size:,.0f} МБ)")

    say()
    say("  Коллекция rekordbox НЕ ПОСТРАДАЕТ: rbmate открывал её только на")
    say("  чтение и никогда ничего в неё не записывал. Твои треки, метки и")
    say("  настройки rekordbox останутся как были.")

    if targets and confirm("Удалить перечисленное выше?", "удалить"):
        say()
        for target in targets:
            say(f"    {target.title}: {remove(target.path)}")
        say()
        say("  Готово.")
    else:
        say()
        say("  Отменено, ничего не тронуто.")

    if pip_cache is not None:
        mb = size_mb(pip_cache.path)
        say()
        say("  " + LINE)
        say()
        say(f"  Отдельно: кэш загрузок pip, {mb:,.0f} МБ")
        say(f"    {pip_cache.path}")
        say()
        say("  Это склад скачанных библиотек. Он ОБЩИЙ для всего Python на")
        say("  компьютере. Бо́льшую часть занял rbmate, но если ты ставил другие")
        say("  программы на Python, там лежит и их. Удалять безопасно: при")
        say("  следующей установке всё просто скачается заново.")

        if confirm("Удалить кэш pip тоже?", "да"):
            say()
            say(f"    Кэш pip: {remove(pip_cache.path)}")

    head("Что осталось сделать руками")
    say("  1. Перетащи в корзину папку с программой:")
    say(f"       {ROOT}")
    say()
    say("  2. Если Python больше ни для чего не нужен — удали и его:")
    say("       Пуск → Параметры → Приложения → найти Python → Удалить")
    say()
    input("  Нажми Enter, чтобы закрыть окно...")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(1)
