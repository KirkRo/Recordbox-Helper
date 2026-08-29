"""Меню для запуска без командной строки.

Зачем отдельный модуль. Меню можно было бы написать прямо в bat-файле, но cmd.exe
читает bat-файлы в системной кодировке и на русском тексте ломается: строки
рассыпаются, а goto перестаёт находить метки. Поэтому bat-файл сделан крошечным и
целиком на латинице, а всё, что видит человек, рисуется отсюда.
"""

from __future__ import annotations

import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

console = Console()

WEB_URL = "http://127.0.0.1:8733"


@dataclass
class Item:
    key: str
    title: str
    hint: str = ""


# Порядок пунктов — это порядок, в котором их проходят при первой настройке.
ITEMS = [
    Item("1", "Проверить, всё ли в порядке", "покажет, чего не хватает"),
    Item("2", "Откуда брать музыку", "rekordbox или папка на диске"),
    Item("3", "Прочитать мою коллекцию", "после того как добавил новые треки"),
    Item("4", "Выбрать, что слушать", "один раз, потом запомнится"),
    Item("5", "ЗАПУСТИТЬ ПОМОЩНИКА", "вживую, можно смотреть с планшета"),
    Item("6", "Разобрать сессию", "что пошло не так в прошлый раз"),
    Item("7", "Выгрузить метки для rekordbox", "точки сведения на волне"),
    Item("8", "Подсказать трек", "без прослушивания, по названию"),
    Item("9", "Разметить голос в треках", "долго, но подсказки станут точнее"),
    Item("0", "Выход"),
]


def run(*args: str) -> int:
    """Запускает rbmate тем же интерпретатором, что и меню."""
    return subprocess.call([sys.executable, "-m", "rbmate.cli", *args])


def pause() -> None:
    console.print()
    try:
        input("   Нажми Enter, чтобы вернуться в меню...")
    except (EOFError, KeyboardInterrupt):
        pass


def ask(prompt: str) -> str:
    try:
        return input(f"   {prompt}: ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def draw() -> None:
    console.clear()
    lines = []
    for item in ITEMS:
        if item.key == "0":
            lines.append("")
        mark = f"[bold cyan]{item.key}[/bold cyan]"
        title = (
            f"[bold]{item.title}[/bold]" if item.key == "5" else item.title
        )
        hint = f"  [dim]{item.hint}[/dim]" if item.hint else ""
        lines.append(f"  {mark}  {title}{hint}")
    console.print(
        Panel(
            "\n".join(lines),
            title="[bold]rbmate — помощник диджея[/bold]",
            border_style="cyan",
            padding=(1, 2),
        )
    )


def first_run_hint() -> None:
    """Подсказывает первый шаг, если программа ещё ничего не знает о коллекции."""
    from .config import load_config

    config = load_config()
    if not config.cache_path.exists():
        console.print(
            Panel(
                "Похоже, это первый запуск.\n\n"
                "Если пользуешься rekordbox — [bold]закрой его[/bold] и выбирай "
                "пункт [bold cyan]3[/bold cyan], «Прочитать мою коллекцию».\n\n"
                "Если rekordbox нет — начни с пункта [bold cyan]2[/bold cyan], "
                "«Откуда брать музыку», и укажи папку с треками.",
                border_style="yellow",
                padding=(1, 2),
            )
        )


def action_source() -> None:
    """Откуда брать музыку: из rekordbox или прямо из папки на диске."""
    from .config import load_config, save_config

    config = load_config()
    current = str(config.music_folder) if config.music_folder else "rekordbox"
    console.print(
        Panel(
            f"Сейчас музыка берётся из: [bold]{current}[/bold]\n\n"
            "[bold]rekordbox[/bold] — точнее. Он уже посчитал темп, тональность и "
            "разметку фраз, и всё это заметно надёжнее нашего разбора. Если "
            "rekordbox у тебя есть, лучше оставить так.\n\n"
            "[bold]Папка на диске[/bold] — если rekordbox нет. Тогда программа "
            "разбирает файлы сама: темп находит почти всегда, тональность примерно "
            "в трёх случаях из четырёх, разметка фраз выходит грубее.",
            border_style="cyan",
            padding=(1, 2),
        )
    )
    answer = ask("Путь к папке (Enter — вернуться к rekordbox, «отмена» — ничего не менять)")
    if answer.lower() in ("отмена", "cancel"):
        return

    if not answer:
        config.music_folder = None
        save_config(config)
        console.print("\nБуду читать из rekordbox.")
        return

    folder = Path(answer.strip().strip('"'))
    if not folder.is_dir():
        console.print(f"\n[yellow]Папка не найдена:[/yellow] {folder}")
        return

    config.music_folder = folder
    save_config(config)
    console.print(f"\nБуду читать музыку из {folder}.")
    console.print("[dim]Теперь выбери пункт 3, чтобы её прочитать.[/dim]")


def action_scan() -> None:
    from .config import load_config

    folder = load_config().music_folder
    if folder is not None:
        console.print(
            Panel(
                f"Читаю музыку из папки:\n[bold]{folder}[/bold]\n\n"
                "Каждый файл разбирается заново: темп, тональность, энергия. "
                "Примерно секунда на трек.",
                border_style="cyan",
                padding=(1, 2),
            )
        )
        run("setup")
        return

    console.print(
        Panel(
            "[bold]Закрой rekordbox перед этим шагом.[/bold]\n\n"
            "Пока он открыт, читать его базу нельзя — так устроен сам rekordbox.",
            border_style="yellow",
            padding=(1, 2),
        )
    )
    if ask("Закрыл? Напиши «да» или нажми Enter для отмены").lower() not in (
        "да", "y", "yes", "д"
    ):
        return
    run("setup")


def action_web() -> None:
    console.print(
        Panel(
            "Помощник откроется в браузере на этом компьютере.\n\n"
            "[bold]Смотреть с планшета или телефона?[/bold] Тогда экран будет виден и "
            "там — удобно, если компьютер стоит далеко. Планшет должен быть в том же "
            "Wi-Fi, что и компьютер.\n\n"
            "Windows один раз спросит, разрешить ли доступ к сети — "
            "нажми [bold]«Разрешить доступ»[/bold], иначе планшет ничего не увидит.\n\n"
            "[bold]Остановить:[/bold] нажми Ctrl+C в этом окне.",
            border_style="green",
            padding=(1, 2),
        )
    )
    on_tablet = ask("Смотреть с планшета или телефона? «да» или Enter — только тут").lower()
    extra: list[str] = []
    if on_tablet in ("да", "y", "yes", "д"):
        # Открываем порт в домашнюю сеть только по явному ответу: по умолчанию
        # страница видна лишь этому компьютеру.
        extra = ["--host", "0.0.0.0"]
    else:
        console.print(f"\nОткрываю [bold]{WEB_URL}[/bold]")

    try:
        webbrowser.open(WEB_URL)
    except Exception:
        pass
    run("web", "--record", *extra)


def action_session() -> None:
    run("session", "--list")
    number = ask("Номер сессии для разбора (Enter — назад)")
    if number.isdigit():
        run("session", number)


def action_export() -> None:
    target = Path.cwd() / "rbmate.xml"
    run("export", "--out", str(target))


def action_next() -> None:
    query = ask("Название трека или его часть")
    if query:
        run("next", query)


def action_vocals() -> None:
    console.print(
        Panel(
            "Для разбора голоса нужны дополнительные библиотеки — несколько гигабайт.\n"
            "Если их ещё нет, они скачаются сейчас. Это надолго.\n\n"
            "Шаг необязательный: без него всё работает, просто подсказки чуть грубее.",
            border_style="yellow",
            padding=(1, 2),
        )
    )
    if ask("Продолжить? Напиши «да»").lower() not in ("да", "y", "yes", "д"):
        return

    try:
        import torch  # noqa: F401
    except ImportError:
        console.print("\n[bold]Скачиваю библиотеки…[/bold]\n")
        subprocess.call([sys.executable, "-m", "pip", "install", "imageio-ffmpeg"])
        subprocess.call([
            sys.executable, "-m", "pip", "install",
            "torch==2.6.0", "torchaudio==2.6.0",
            "--index-url", "https://download.pytorch.org/whl/cu124",
        ])
    run("vocals")


def action_device() -> None:
    """Выбор входа — самый важный шаг настройки и самый неочевидный."""
    console.print(
        Panel(
            "Помощник слушает звук с компьютера. Надо показать ему, откуда.\n\n"
            "[bold]Если музыка играет на этом же компьютере[/bold] — выбирай строку со "
            "словами «Стерео микшер» или «Stereo Mix». Она подсвечена зелёным.\n\n"
            "[bold]Если такой строки нет[/bold] — включи её в Windows: правой кнопкой по "
            "значку громкости → «Параметры звука» → «Дополнительные параметры звука» → "
            "вкладка «Запись» → правой кнопкой по пустому месту → «Показать отключённые "
            "устройства» → включить «Стерео микшер».\n\n"
            "[bold]Крайний случай[/bold] — выбери микрофон. Работать будет хуже, "
            "но будет.",
            border_style="cyan",
            padding=(1, 2),
        )
    )
    run("devices")
    number = ask("Номер входа (Enter — оставить как есть)")
    if number.isdigit():
        run("devices", "--set", number)


ACTIONS = {
    "1": lambda: run("doctor"),
    "2": action_source,
    "3": action_scan,
    "4": action_device,
    "5": action_web,
    "6": action_session,
    "7": action_export,
    "8": action_next,
    "9": action_vocals,
}


def main() -> int:
    first_run_hint()
    while True:
        draw()
        try:
            choice = input("   Введи номер и нажми Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0

        if choice == "0":
            return 0
        action = ACTIONS.get(choice)
        if action is None:
            continue

        console.clear()
        console.print()
        try:
            action()
        except KeyboardInterrupt:
            console.print("\n[yellow]Прервано.[/yellow]")
        pause()


if __name__ == "__main__":
    raise SystemExit(main())
