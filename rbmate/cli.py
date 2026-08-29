"""Командный интерфейс rbmate.

    rbmate doctor          проверка окружения
    rbmate scan            прочитать коллекцию и обновить кэш
    rbmate list            показать коллекцию с фильтрами
    rbmate next <запрос>   подобрать следующий трек
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
)
from rich.table import Table

from . import __version__
from .analysis import build_analysis, plan_mix
from .anlz import PHRASE_NAMES_RU, analysis_path, read_analysis
from .cache import Cache
from .config import (
    Config,
    apply_overrides,
    autodetect_master_db,
    config_path,
    load_config,
    save_config,
)
from .errors import AmbiguousTrackError, RbmateError, TrackNotFoundError
from .scoring import Track, rank_candidates
from .sources.masterdb import MasterDbSource, get_sqlcipher_key
from .sources.xml import XmlSource

console = Console()
logger = logging.getLogger("rbmate")


# --- вспомогательное -----------------------------------------------------


def rekordbox_processes() -> list[str]:
    """Имена запущенных процессов rekordbox. Пустой список — можно читать базу."""
    try:
        import psutil
    except ImportError:
        return []

    names: list[str] = []
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info.get("name") or "").lower()
        except Exception:
            continue
        # rekordboxAgent держит базу открытой и не всегда виден в окнах,
        # поэтому ловим всё семейство процессов, а не только rekordbox.exe.
        if "rekordbox" in name:
            names.append(name)
    return sorted(set(names))


def ensure_rekordbox_closed() -> None:
    running = rekordbox_processes()
    if running:
        raise RbmateError(
            "rekordbox сейчас запущен: " + ", ".join(running),
            "Закрой rekordbox полностью и подожди пару секунд, пока завершится "
            "rekordboxAgent. Пока приложение работает, базу читать нельзя.",
        )


def build_source(config: Config, use_xml: bool, folder: Path | None = None):  # type: ignore[no-untyped-def]
    if folder or config.music_folder:
        from .sources.folder import FolderSource

        return FolderSource(folder or config.music_folder)  # type: ignore[arg-type]
    if use_xml or config.xml_path:
        path = config.xml_path
        if path is None:
            raise RbmateError(
                "Не указан путь к XML-экспорту.",
                "rbmate --xml \"C:\\путь\\rekordbox.xml\" scan",
            )
        return XmlSource(path)
    return MasterDbSource(config.resolved_db_path())


def open_cache(config: Config) -> Cache:
    return Cache(config.cache_path)


def require_scanned(cache: Cache) -> None:
    if cache.is_empty():
        raise RbmateError(
            "Кэш пуст, коллекция ещё не прочитана.",
            "Закрой rekordbox и выполни: rbmate scan",
        )


def effective_weights(config: Config, cache: Cache) -> tuple[dict[str, float], list[str]]:
    """Убирает веса, под которые в коллекции нет данных, и объясняет почему.

    Возвращает веса и список пояснений для пользователя.
    """
    weights = dict(config.weights)
    notes: list[str] = []

    if not cache.has_signal("play_count"):
        notes.append(
            "счётчик проигрываний в rekordbox пуст, вес «свежести» отдан темпу и тональности"
        )
    if not cache.has_signal("rating"):
        notes.append("звёзды у треков не расставлены, вес рейтинга отдан темпу и тональности")
    return weights, notes


def resolve_track(cache: Cache, query: str, include_hidden: bool) -> Track:
    """Находит трек по идентификатору или части названия."""
    exact = cache.get(query)
    if exact is not None:
        return exact

    matches = cache.query(search=query, include_hidden=include_hidden)
    if not matches:
        wider = cache.query(search=query, include_hidden=True)
        if wider:
            raise TrackNotFoundError(
                f"Под запрос «{query}» подходят только скрытые треки "
                f"({len(wider)} шт.: сэмплы, лупы или непроанализированное).",
                "Добавь флаг --all, чтобы искать среди них тоже.",
            )
        raise TrackNotFoundError(
            f"Ничего не нашёл по запросу «{query}».",
            "Посмотри, что вообще есть: rbmate list",
        )
    if len(matches) == 1:
        return matches[0]

    raise AmbiguousTrackError(
        f"Под запрос «{query}» подходит {len(matches)} треков, уточни.",
        [(t.track_id, t.label) for t in matches[:20]],
    )


def chosen_device(args: argparse.Namespace, config: Config) -> int | str | None:
    """Вход из флага, иначе запомненный в конфиге, иначе системный по умолчанию."""
    value = args.device or config.input_device
    if value is None:
        return None
    return int(value) if str(value).isdigit() else str(value)


def other_than_folder(names: list[str] | None, folder: str) -> list[str]:
    """Плейлисты, кроме того, что назван как папка.

    У многих папка и плейлист называются одинаково — «AfroHouse» и «AfroHouse».
    Показывать оба значит удваивать строку ради нуля смысла.
    """
    return [n for n in (names or []) if n.strip().lower() != folder.strip().lower()]


def with_playlists(label: str, names: list[str] | None, folder: str = "") -> str:
    """Название трека и под ним, тускло, откуда он взят: папка и плейлисты.

    Отдельной колонкой это не влезает: таблица подбора и так широкая, и лишний
    столбец сжимает объяснение до нечитаемой лапши.
    """
    parts = ([folder] if folder else []) + other_than_folder(names, folder)
    if not parts:
        return label
    return f"{label}\n[dim]{', '.join(parts)}[/dim]"


def format_duration(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def plural_ru(count: int, one: str, few: str, many: str) -> str:
    """Согласование числа с существительным: 1 файл, 2 файла, 5 файлов."""
    if 11 <= count % 100 <= 14:
        return f"{count} {many}"
    last = count % 10
    if last == 1:
        return f"{count} {one}"
    if 2 <= last <= 4:
        return f"{count} {few}"
    return f"{count} {many}"


# --- команды -------------------------------------------------------------


def require_paid(config: Config, feature: str) -> None:
    """Останавливает платную команду, если ключа нет.

    Отказ должен называть возможность и говорить, что делать. Молчаливый выход
    человек читает как поломку программы, а не как «за это надо заплатить».
    """
    from .licence import FEATURES
    from .licence import check as check_licence

    state = check_licence(config.licence_key, config.licence_owner)
    if state.allows(feature):
        return
    found = next((f for f in FEATURES if f.name == feature), None)
    title = found.title if found else feature
    raise RbmateError(
        f"«{title}» — платная часть, а ключ не введён.",
        "Ключ вводится в приложении: Настройки, Служебная панель. "
        "Всё остальное — подбор, план перехода, живой режим — работает бесплатно.",
    )


def has_console() -> bool:
    """Есть ли куда печатать.

    Признак — не «интерактивный ли терминал», а «существует ли поток вывода
    вообще». Разница важная: при запуске через конвейер (`... | head`) терминала
    нет, но вывод прекрасно доходит. Если ориентироваться на терминал, команда
    в такой ситуации откроет модальное окно и повиснет, ожидая щелчка, которого
    никто не сделает.

    У собранного приложения (--windowed) потоков вывода нет вовсе: там `None`.
    Вот тогда и нужно окно Windows.
    """
    return sys.stdout is not None


def _tell(text: str, quiet: bool = False) -> None:
    """Сообщение человеку: в консоль, а если её нет — окном Windows.

    Установку запускают двойным щелчком по ярлыку, а у собранного приложения
    консоли нет: обычный print ушёл бы в никуда, и человек не узнал бы ни что
    всё получилось, ни что нет.
    """
    if quiet:
        return
    if has_console():
        console.print(text)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "rbmate", 0x40)
    except Exception:  # noqa: BLE001 — окна может не быть вовсе
        pass


def cmd_install(args: argparse.Namespace, config: Config) -> int:
    """Ставит программу для текущего пользователя. Прав администратора не нужно."""
    from .winsetup import DISPLAY_NAME, SetupError, install

    try:
        where = install()
    except SetupError as exc:
        _tell("Установить не вышло.\n\n" + str(exc), args.quiet)
        return 1

    _tell(
        f"{DISPLAY_NAME} установлена.\n\n"
        f"Папка: {where.target}\n"
        "Ярлык: меню Пуск, значок rbmate\n\n"
        "Удалить можно там же, где остальные программы: "
        "Параметры — Приложения — Установленные приложения.",
        args.quiet,
    )
    return 0


def cmd_uninstall(args: argparse.Namespace, config: Config) -> int:
    """Убирает ярлык, запись в реестре и саму папку.

    Настройки и кэш не трогает: их удаляет `forget` в служебной панели. Человек,
    переустанавливающий программу, не должен терять прочитанную коллекцию.
    """
    from .winsetup import uninstall

    where = uninstall()
    _tell(
        "rbmate удалена.\n\n"
        f"Папка {where.target} исчезнет через пару секунд, после закрытия программы.\n\n"
        "Настройки и прочитанная коллекция остались — на случай, если поставишь заново.",
        args.quiet,
    )
    return 0


def cmd_doctor(args: argparse.Namespace, config: Config) -> int:
    console.print(f"[bold]rbmate {__version__}[/bold], проверка окружения\n")
    problems: list[str] = []

    def ok(text: str) -> None:
        console.print(f"  [green]OK[/green]    {text}")

    def bad(text: str, fix: str) -> None:
        console.print(f"  [red]НЕТ[/red]   {text}")
        console.print(f"        [dim]{fix}[/dim]")
        problems.append(text)

    def warn(text: str, fix: str = "") -> None:
        console.print(f"  [yellow]ВНИМ[/yellow]  {text}")
        if fix:
            console.print(f"        [dim]{fix}[/dim]")

    ok(f"Python {sys.version.split()[0]}")

    try:
        import pyrekordbox

        ok(f"pyrekordbox {pyrekordbox.__version__}")
    except ImportError:
        bad("pyrekordbox не установлен", "pip install pyrekordbox")

    try:
        import sqlcipher3  # noqa: F401

        ok("sqlcipher3 установлен")
    except ImportError:
        bad("sqlcipher3 не установлен", "pip install sqlcipher3-wheels")

    try:
        key = get_sqlcipher_key()
        ok(f"ключ шифрования получен ({key[:6]}…, длина {len(key)})")
    except RbmateError as exc:
        bad("ключ шифрования не получен", exc.hint or str(exc))

    running = rekordbox_processes()
    if running:
        bad(
            "rekordbox запущен: " + ", ".join(running),
            "Закрой приложение, дождись завершения rekordboxAgent.",
        )
    else:
        ok("rekordbox закрыт")

    db_path = config.db_path or autodetect_master_db()
    if db_path and db_path.is_file():
        size = db_path.stat().st_size / 1024 / 1024
        ok(f"база найдена: {db_path} ({size:.1f} МБ)")
        if not running:
            try:
                collection = MasterDbSource(db_path).read()
                ok(f"база открылась на чтение, треков в ней: {len(collection.tracks)}")
            except RbmateError as exc:
                bad("база не открылась", exc.hint or str(exc))
    else:
        bad(
            "master.db не найден",
            "Укажи путь: rbmate --db \"...\\master.db\" doctor. "
            "Либо сделай экспорт XML и работай через --xml.",
        )

    exists = "" if config_path().is_file() else " (ещё нет)"
    console.print(f"\n  Конфиг: {config_path()}{exists}")
    console.print(f"  Кэш:    {config.cache_path}")

    try:
        with open_cache(config) as cache:
            if cache.is_empty():
                warn("кэш пуст", "Выполни: rbmate scan")
            else:
                counts = cache.counts()
                ok(
                    f"в кэше {counts['total']} записей, "
                    f"годятся для подбора {counts['playable']}, "
                    f"с распознанной тональностью {counts['with_key']}"
                )
                for reason, count in cache.skip_reasons():
                    if "не проанализирован" in reason:
                        warn(
                            f"{count} треков не проанализированы rekordbox",
                            "В rekordbox выдели их в коллекции, правой кнопкой — "
                            "Analyze Track. Без анализа у трека нет ни BPM, ни тональности.",
                        )
                    else:
                        console.print(f"        [dim]скрыто {count}: {reason}[/dim]")

                analysis = cache.analysis_counts()
                pending = len(cache.pending_analysis())
                if analysis["total"] == 0:
                    warn(
                        "структура треков не разобрана, плана сведения не будет",
                        "Выполни: rbmate analyze",
                    )
                else:
                    ok(
                        f"структура разобрана у {analysis['total']} треков, "
                        f"из них с разметкой фраз {analysis['with_outro']}"
                    )
                    if pending:
                        warn(
                            f"{pending} треков ждут разбора структуры",
                            "Выполни: rbmate analyze",
                        )
                    if not analysis["with_vocals"]:
                        warn(
                            "вокал не размечен, конфликт вокалов не проверяется",
                            "Это отдельный проход через стемы, будет командой rbmate vocals.",
                        )

                if config.index_path.exists():
                    try:
                        from .fpindex import FingerprintIndex

                        fp = FingerprintIndex.load(config.index_path)
                        ok(
                            f"индекс отпечатков: {fp.track_count} треков, "
                            f"{len(fp)} хэшей"
                        )
                        if fp.track_count < analysis["total"]:
                            warn(
                                f"в индексе {fp.track_count} треков, а в кэше "
                                f"{analysis['total']}",
                                "Пересобери индекс: rbmate index --force",
                            )
                    except (ValueError, OSError) as exc:
                        bad(f"индекс отпечатков не читается: {exc}", "rbmate index --force")
                else:
                    warn(
                        "индекс отпечатков не собран, распознавать на слух нечем",
                        "Выполни: rbmate index",
                    )

                _, notes = effective_weights(config, cache)
                for note in notes:
                    warn(note)
    except RbmateError as exc:
        bad("кэш не открылся", str(exc))

    if problems:
        console.print(f"\n[red]Не в порядке: {len(problems)}.[/red] Исправь пункты выше.")
        return 1
    console.print(
        "\n[green]Всё на месте.[/green] Дальше: rbmate scan, потом rbmate next <название>"
    )
    return 0


def cmd_scan(args: argparse.Namespace, config: Config) -> int:
    folder = getattr(args, "folder", None)
    from_folder = bool(folder or config.music_folder)

    if not from_folder and not args.xml and not config.xml_path:
        ensure_rekordbox_closed()

    source = build_source(config, args.xml, folder)
    console.print(f"Читаю коллекцию из [bold]{source.name}[/bold]…")

    if from_folder:
        console.print(
            "[dim]Разбираю каждый файл сам: темп, тональность, энергия. "
            "Примерно секунда на трек.[/dim]"
        )
        with Progress(
            SpinnerColumn(), TextColumn("[progress.description]{task.description}"),
            BarColumn(), TaskProgressColumn(), TimeRemainingColumn(), console=console,
        ) as progress:
            task = progress.add_task("разбираю", total=None)

            def report(done: int, total: int, name: str) -> None:
                progress.update(task, total=total, completed=done, description=name[:38])

            source.on_progress = report  # type: ignore[attr-defined]
            collection = source.read()
    else:
        collection = source.read()
    with open_cache(config) as cache:
        stats = cache.sync(collection, config.filters, hash_files=not args.no_hash)

    console.print(
        f"Готово. Записей: [bold]{stats.total}[/bold], "
        f"годятся для подбора: [bold green]{stats.playable}[/bold green], "
        f"плейлистов: {stats.playlists}."
    )
    unreadable = list(getattr(source, "unreadable", []))
    if unreadable:
        console.print(
            "\n[yellow]Не удалось прочитать "
            f"{plural_ru(len(unreadable), 'файл', 'файла', 'файлов')}.[/yellow] "
            "Обычно это повреждённые копии: скачались не до конца или сохранились "
            "битыми."
        )
        rescued = 0
        for path, _ in unreadable[:8]:
            twins = source.duplicates_of(path)  # type: ignore[attr-defined]
            if twins:
                rescued += 1
                console.print(
                    f"  [dim]{path.name[:52]}[/dim]\n"
                    f"     [green]целая копия есть здесь:[/green] {twins[0].parent.name}"
                )
            else:
                console.print(f"  [dim]{path.name[:52]}[/dim]")
        if len(unreadable) > 8:
            console.print(f"  [dim]…и ещё {len(unreadable) - 8}[/dim]")
        if rescued:
            console.print(
                "\n[dim]Там, где целая копия нашлась, делать ничего не надо — "
                "она уже в коллекции.[/dim]"
            )
        console.print()

    for reason, count in sorted(stats.skipped.items(), key=lambda kv: -kv[1]):
        console.print(f"  [dim]скрыто {count}: {reason}[/dim]")
    if stats.skipped:
        console.print(
            "\n[dim]Скрытое остаётся в кэше. Чтобы увидеть его, добавляй --all.[/dim]"
        )
    return 0


def cmd_analyze(args: argparse.Namespace, config: Config) -> int:
    """Разбирает структуру треков по данным, которые rekordbox уже посчитал."""
    share = config.resolved_share_dir()
    if not share.is_dir():
        raise RbmateError(
            f"Каталог с файлами анализа не найден: {share}",
            "Обычно он лежит рядом с master.db. Укажи его в конфиге полем share_dir.",
        )

    with open_cache(config) as cache:
        require_scanned(cache)
        pending = cache.pending_analysis(only_missing=not args.force)
        if not pending:
            console.print("[green]Всё уже разобрано.[/green] Пересчитать заново: --force")
            return 0

        console.print(f"Разбираю структуру: {len(pending)} треков из {share}")
        done = no_files = no_grid = 0
        no_phrases = 0

        for track_id, rel_path, file_hash, duration in pending:
            dat = analysis_path(share, rel_path)
            if dat is None:
                no_files += 1
                continue

            data = read_analysis(dat)
            if not data.has_beats:
                no_grid += 1
                continue

            analysis = build_analysis(data, duration_sec=float(duration))
            if not analysis.sections:
                no_phrases += 1
            cache.save_analysis(track_id, analysis, file_hash=file_hash)
            done += 1

        counts = cache.analysis_counts()
        console.print(
            f"Готово. Разобрано: [bold green]{done}[/bold green], "
            f"с разметкой фраз: {counts['with_outro']}, всего в кэше: {counts['total']}."
        )
        if no_files:
            console.print(f"  [dim]нет файлов анализа: {no_files}[/dim]")
        if no_grid:
            console.print(f"  [dim]нет сетки битов: {no_grid}[/dim]")
        if no_phrases:
            console.print(
                f"  [yellow]без разметки фраз: {no_phrases}[/yellow] — "
                "в rekordbox включи Preferences, Analysis, Phrase и переанализируй их"
            )
        if not counts["with_vocals"]:
            console.print(
                "\n[dim]Вокал пока не размечен: это отдельный проход через стемы, "
                "команда rbmate vocals.[/dim]"
            )
    return 0


def cmd_vocals(args: argparse.Namespace, config: Config) -> int:
    """Размечает вокал, разделяя треки на стемы.

    Единственная долгая операция в rbmate. Каждый трек сохраняется сразу, поэтому
    команду можно прервать и запустить снова — она продолжит с того же места.
    """
    require_paid(config, "vocals")

    from .audio import AudioDecodeError, decode
    from .vocals import VocalSeparator, vocal_ratio_per_bar

    with open_cache(config) as cache:
        require_scanned(cache)
        pending = cache.pending_vocals(only_missing=not args.force)
        if args.limit:
            pending = pending[: args.limit]

        if not pending:
            counts = cache.analysis_counts()
            if counts["total"] == 0:
                raise RbmateError(
                    "Структура треков ещё не разобрана.",
                    "Сначала выполни: rbmate analyze",
                )
            console.print("[green]Вокал размечен у всех треков.[/green] Заново: --force")
            return 0

        console.print(
            "[dim]При первом запуске скачается модель разделения, около 300 МБ.[/dim]"
        )
        separator = VocalSeparator(device=args.device)
        total_seconds = sum(duration for _, _, duration in pending)
        console.print(
            f"Размечаю вокал: {len(pending)} треков, "
            f"{total_seconds / 60:.0f} минут музыки, устройство [bold]{separator.device}[/bold]."
        )
        if separator.device == "cpu":
            console.print(
                "[yellow]Видеокарта не найдена, считаю на процессоре — "
                "это в разы дольше.[/yellow]"
            )

        done = failed = 0
        try:
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                TimeRemainingColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("разделяю на стемы", total=len(pending))
                for track_id, path, _duration in pending:
                    try:
                        mix = decode(path, sample_rate=separator.sample_rate)
                        stem = separator.separate_vocals(mix)
                        downbeats = cache.downbeats_for(track_id)
                        curve = vocal_ratio_per_bar(
                            mix, stem, separator.sample_rate, downbeats
                        )
                        cache.save_vocals(track_id, curve)
                        done += 1
                    except (AudioDecodeError, RbmateError) as exc:
                        logger.warning("Пропускаю %s: %s", path, exc.message)
                        failed += 1
                    progress.advance(task)
        except KeyboardInterrupt:
            console.print(
                f"\n[yellow]Прервано.[/yellow] Размечено {done}, "
                "прогресс сохранён — запусти команду снова, чтобы продолжить."
            )
            return 130
        finally:
            separator.close()

        console.print(f"Готово. Размечено: [bold green]{done}[/bold green].")
        if failed:
            console.print(f"  [yellow]не удалось прочитать: {failed}[/yellow]")
        left = len(cache.pending_vocals())
        if left:
            console.print(f"  [dim]осталось: {left}[/dim]")
    return 0


def cmd_index(args: argparse.Namespace, config: Config) -> int:
    """Строит индекс отпечатков коллекции для распознавания на слух.

    Сама работа живёт в `jobs`: её же запускает кнопка в приложении, и чинить
    одно и то же в двух местах не хочется. Здесь остаётся только показ хода.
    """
    from .jobs import run_index

    with open_cache(config) as cache:
        require_scanned(cache)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("считаю отпечатки", total=None)

        def report(done: int, total: int, text: str) -> None:
            progress.update(task, total=total or None, completed=done, description=text)

        result = run_index(config, force=args.force, progress=report)

    console.print("Готово. " + " ".join(result.lines))
    for warning in result.warnings:
        console.print(f"  [yellow]{warning}[/yellow]")
    console.print(f"  [dim]{config.index_path}[/dim]")
    return 0


def cmd_devices(args: argparse.Namespace, config: Config) -> int:
    """Показывает, откуда можно слушать звук."""
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise RbmateError(
            "Не установлен sounddevice.", "pip install sounddevice"
        ) from exc

    if args.set is not None:
        try:
            info = sd.query_devices(args.set, "input")
        except Exception as exc:
            raise RbmateError(
                f"Вход №{args.set} не найден или не умеет записывать.",
                "Посмотри список: rbmate devices",
            ) from exc
        config.input_device = str(args.set)
        path = save_config(config)
        console.print(
            f"Запомнил: слушаю [bold]{info['name']}[/bold].\n"
            f"[dim]Записано в {path}[/dim]"
        )
        return 0

    apis = {i: a["name"] for i, a in enumerate(sd.query_hostapis())}
    current = config.input_device
    table = Table(title="Входы звука", header_style="bold")
    table.add_column("№", justify="right", style="dim")
    table.add_column("Устройство")
    table.add_column("Каналов", justify="right")
    table.add_column("Частота", justify="right")
    table.add_column("Драйвер")

    loopback: list[str] = []
    for i, device in enumerate(sd.query_devices()):
        if device["max_input_channels"] <= 0:
            continue
        name = str(device["name"])
        lowered = name.lower()
        # Петля и возвратный канал контроллера — то, что нам реально нужно.
        interesting = any(
            key in lowered
            for key in ("микшер", "mix", "loopback", "ddj", "flx", "pioneer", "rekordbox")
        )
        if interesting:
            loopback.append(f"[{i}] {name}")
        chosen = current is not None and current == str(i)
        table.add_row(
            ("→ " + str(i)) if chosen else str(i),
            f"[green]{name}[/green]" if interesting or chosen else name,
            str(device["max_input_channels"]),
            f"{int(device['default_samplerate'])}",
            apis.get(int(device["hostapi"]), "?"),
        )
    console.print(table)

    if current is not None:
        console.print(f"\n[bold]Сейчас слушаю вход №{current}[/bold] — он помечен стрелкой.")

    if loopback:
        console.print("\n[bold]Похоже на то, что нужно:[/bold]")
        for item in loopback:
            console.print(f"  {item}")
        console.print("\n[dim]Запомнить нужный: rbmate devices --set <номер>[/dim]")
    else:
        console.print(
            "\n[yellow]Петли звука не видно.[/yellow] Включи «Стерео микшер» в "
            "параметрах звука Windows, либо слушай через файл: "
            "rbmate listen --file \"путь\\к\\треку.mp3\""
        )
    return 0


def cmd_listen(args: argparse.Namespace, config: Config) -> int:
    """Слушает звук и подсказывает, куда сводить дальше."""
    from .assistant import Assistant, SessionRecorder
    from .fpindex import FingerprintIndex
    from .listen import FileSource, Listener

    if not config.index_path.exists():
        raise RbmateError(
            "Индекс отпечатков не собран, распознавать нечем.",
            "Выполни: rbmate index",
        )
    index = FingerprintIndex.load(config.index_path)

    if args.file:
        source: object = FileSource(
            Path(args.file), speed=args.speed, start_sec=args.start,
            realtime=not args.fast,
        )
    else:
        from .listen import DeviceSource

        source = DeviceSource(device=chosen_device(args, config))

    with open_cache(config) as cache:
        require_scanned(cache)
        durations = {
            t.track_id: float(t.duration_sec) for t in cache.query(include_hidden=True)
        }
        weights, _ = effective_weights(config, cache)
        assistant = Assistant(
            cache, weights=weights, limit=args.limit,
            energy_boost=args.energy, playlist=args.playlist,
            folders=config.mix_folders,
        )
        listener = Listener(index, source, durations=durations)  # type: ignore[arg-type]

        recorder = (
            SessionRecorder(cache, source=str(getattr(source, "name", "")))
            if args.record
            else None
        )
        console.print(
            f"Слушаю: [bold]{getattr(source, 'name', '?')}[/bold]. "
            "Останов по Ctrl+C.\n"
        )
        if recorder is not None:
            console.print(f"[dim]Пишу сессию №{recorder.session_id}.[/dim]\n")

        def on_update(state: object) -> None:
            if recorder is not None:
                recorder.log(state.playing, state.also_playing)  # type: ignore[attr-defined]
            _print_advice(assistant, state)

        try:
            listener.run(on_update=on_update)
        except KeyboardInterrupt:
            console.print("\nОстановлено.")
        finally:
            if recorder is not None:
                recorder.finish()
                console.print(
                    f"Сессия №{recorder.session_id} записана. "
                    f"Разбор: rbmate session {recorder.session_id}"
                )

        if listener.state.attempts and not listener.state.recognized:
            console.print(
                "\n[yellow]Ни один кусок не опознан.[/yellow] "
                "Проверь, что выбран правильный вход и что звук реально идёт: "
                "rbmate devices"
            )
    return 0


def _print_advice(assistant: object, state: object) -> None:
    """Печатает один снимок совета. Вынесено, чтобы цикл слушателя ничего не знал о выводе."""
    from .assistant import format_clock

    advice = assistant.advise(state.playing, state.also_playing)  # type: ignore[attr-defined]
    if advice.playing is None:
        console.print("[dim]слушаю…[/dim]")
        return

    colour = {"now": "red", "soon": "yellow", "calm": "green"}.get(advice.urgency, "white")
    header = (
        f"[bold]{advice.playing.label}[/bold]  "
        f"{format_clock(advice.position_sec)}"
    )
    if advice.remaining_sec is not None:
        header += f" / осталось {format_clock(advice.remaining_sec)}"
    if advice.deck_bpm:
        header += f"  {advice.deck_bpm:.1f} BPM"
    console.print(header)

    if advice.playlists:
        console.print(f"  [dim]из плейлиста: {', '.join(advice.playlists)}[/dim]")

    if advice.also_playing is not None:
        console.print(f"  [dim]вторым слышу: {advice.also_playing.label}[/dim]")

    if advice.seconds_to_mix is not None:
        if advice.mixing_now:
            console.print(f"  [{colour}]ПОРА СВОДИТЬ[/{colour}]")
        else:
            console.print(
                f"  [{colour}]до сведения {format_clock(advice.seconds_to_mix)}"
                f"[/{colour}] (на {format_clock(advice.mix_at_sec)}"
                f", до {format_clock(advice.mix_end_sec)})"
            )

    best = advice.candidates[0].plan if advice.candidates else None
    if best is not None:
        # Время уходящей деки уже названо в строке отсчёта выше, здесь про входящую.
        console.print(f"  [cyan]{best.incoming_line}[/cyan]")

    for i, candidate in enumerate(advice.candidates[:3], 1):
        line = (
            f"   {i}. {candidate.track.label[:46]}  "
            f"{candidate.result.score:.2f}  {candidate.track.camelot or '—'}"
        )
        if candidate.plan:
            line += f"  наложение {candidate.plan.overlap_bars}т"
        if candidate.playlists:
            line += f"  [dim]{', '.join(candidate.playlists)[:28]}[/dim]"
        console.print(line)
    console.print()


def cmd_web(args: argparse.Namespace, config: Config) -> int:
    """Поднимает веб-морду и слушает звук: смотреть удобно с телефона."""
    from .assistant import Assistant, SessionRecorder
    from .fpindex import FingerprintIndex
    from .listen import DeviceSource, FileSource, Listener
    from .web import ANY_HOST, SharedState, local_addresses, serve_in_background, updater
    from .webapi import Backend

    if not config.index_path.exists():
        raise RbmateError(
            "Индекс отпечатков не собран, распознавать нечем.",
            "Выполни: rbmate index",
        )
    index = FingerprintIndex.load(config.index_path)

    source = (
        FileSource(Path(args.file), speed=args.speed, start_sec=args.start)
        if args.file
        else DeviceSource(device=chosen_device(args, config))
    )

    with open_cache(config) as cache:
        require_scanned(cache)
        durations = {
            t.track_id: float(t.duration_sec) for t in cache.query(include_hidden=True)
        }
        weights, _ = effective_weights(config, cache)
        assistant = Assistant(
            cache, weights=weights, limit=args.limit,
            energy_boost=args.energy, playlist=args.playlist,
            folders=config.mix_folders,
        )
        state = SharedState(assistant=assistant)
        listener = Listener(index, source, durations=durations)  # type: ignore[arg-type]

        try:
            server, _ = serve_in_background(state, Backend(config), args.host, args.port)
        except OSError as exc:
            raise RbmateError(
                f"Не удалось занять порт {args.port}: {exc}",
                "Укажи другой: rbmate web --port 8800",
            ) from exc

        if args.host == ANY_HOST:
            # Набирать адрес руками на планшете: показываем его крупно и целиком.
            addresses = local_addresses()
            console.print(
                f"Открой на этом компьютере: [bold]http://127.0.0.1:{args.port}[/bold]"
            )
            if addresses:
                console.print("\n[bold]На телефоне или планшете набери в браузере:[/bold]")
                for address in addresses:
                    console.print(f"   [bold green]http://{address}:{args.port}[/bold green]")
                if len(addresses) > 1:
                    console.print(
                        "[dim]Адресов несколько — рабочий обычно первый. "
                        "Если не открылось, попробуй следующий.[/dim]"
                    )
                console.print(
                    "[dim]Планшет должен быть в той же сети, что и компьютер: "
                    "тот же Wi-Fi.[/dim]"
                )
            else:
                console.print(
                    "\n[yellow]Не удалось определить адрес компьютера в сети.[/yellow] "
                    "Похоже, он никуда не подключён — включи Wi-Fi или воткни кабель."
                )
        else:
            console.print(f"Открой [bold]http://{args.host}:{args.port}[/bold]")
            console.print(
                "[dim]Чтобы смотреть с телефона или планшета, запусти с флагом "
                "--host 0.0.0.0 — тогда покажу адрес, который надо там набрать.[/dim]"
            )
        console.print(f"\nСлушаю: {getattr(source, 'name', '?')}. Останов по Ctrl+C.")

        recorder = (
            SessionRecorder(cache, source=str(getattr(source, "name", "")))
            if args.record
            else None
        )
        if recorder is not None:
            console.print(f"[dim]Пишу сессию №{recorder.session_id}.[/dim]")

        publish = updater(state, assistant)

        def on_update(listener_state: object) -> None:
            if recorder is not None:
                recorder.log(
                    listener_state.playing,  # type: ignore[attr-defined]
                    listener_state.also_playing,  # type: ignore[attr-defined]
                )
            publish(listener_state)  # type: ignore[arg-type]

        try:
            listener.run(on_update=on_update)
        except KeyboardInterrupt:
            console.print("\nОстановлено.")
        finally:
            server.shutdown()
            if recorder is not None:
                recorder.finish()
                console.print(
                    f"Сессия №{recorder.session_id} записана. "
                    f"Разбор: rbmate session {recorder.session_id}"
                )
    return 0


def cmd_session(args: argparse.Namespace, config: Config) -> int:
    """Разбирает записанную сессию: где что пошло не так.

    Список сессий и удаление остаются бесплатными: это распоряжение своими же
    записями. Платный здесь только сам разбор.
    """
    from .coach import analyse_session

    with open_cache(config) as cache:
        if args.delete is not None:
            if not cache.session_events(args.delete):
                raise RbmateError(
                    f"Сессии №{args.delete} нет.", "Список: rbmate session --list"
                )
            cache.delete_session(args.delete)
            console.print(f"Сессия №{args.delete} удалена.")
            return 0

        if not args.list and args.session_id is not None:
            require_paid(config, "sessions")
        if args.list or args.session_id is None:
            sessions = cache.sessions()
            if not sessions:
                console.print(
                    "[yellow]Записанных сессий нет.[/yellow] "
                    "Запиши: rbmate web --record"
                )
                return 0
            table = Table(title="Сессии", header_style="bold")
            table.add_column("№", justify="right")
            table.add_column("Начата")
            table.add_column("Длина", justify="right")
            table.add_column("Треков", justify="right")
            table.add_column("Источник")
            for row in sessions:
                length = float(row.get("length_sec") or 0)
                table.add_row(
                    str(row["id"]),
                    str(row["started_at"])[:16].replace("T", " "),
                    format_duration(int(length)),
                    str(row.get("tracks") or 0),
                    str(row.get("source") or "")[:28],
                )
            console.print(table)
            if not args.list:
                console.print("\n[dim]Разбор: rbmate session <номер>[/dim]")
            return 0

        session_id = args.session_id
        events = cache.session_events(session_id)
        if not events:
            raise RbmateError(
                f"У сессии №{session_id} нет записанных событий.",
                "Посмотри список: rbmate session --list",
            )

        tracks = {t.track_id: t for t in cache.query(include_hidden=True)}
        analyses = cache.load_all_analyses()

    report = analyse_session(session_id, events, tracks, analyses)
    _print_report(report, tracks, verbose=args.verbose)
    return 0


def _print_report(report: object, tracks: dict[str, Track], verbose: bool = False) -> None:
    from .coach import SessionReport

    assert isinstance(report, SessionReport)

    def label(track_id: str) -> str:
        track = tracks.get(track_id)
        return track.label if track else track_id

    console.print(
        f"\n[bold]Сессия №{report.session_id}[/bold]  "
        f"{format_duration(int(report.length_sec))}  "
        f"треков {len(report.decks)}  переходов {len(report.transitions)}"
    )
    for note in report.notes:
        console.print(f"[dim]{note}[/dim]")

    if not report.transitions:
        return

    grade = report.score
    colour = "green" if grade >= 0.8 else ("yellow" if grade >= 0.55 else "red")
    console.print(f"Общая оценка сведения: [{colour}]{grade:.2f}[/{colour}]\n")

    for i, transition in enumerate(report.transitions, 1):
        mark = {"ok": "green", "warn": "yellow", "bad": "red"}[transition.severity]
        console.print(
            f"[{mark}]{i}.[/{mark}] {format_duration(int(transition.at_sec))}  "
            f"{label(transition.from_deck.track_id)[:34]} → "
            f"{label(transition.to_deck.track_id)[:34]}  "
            f"[{mark}]{transition.score:.2f}[/{mark}]"
        )
        if transition.overlap_sec:
            console.print(
                f"     [dim]наложение {transition.overlap_sec:.0f} с[/dim]"
            )
        for issue in transition.issues:
            if issue.severity == "ok" and not verbose:
                continue
            tint = {"ok": "dim", "warn": "yellow", "bad": "red"}[issue.severity]
            console.print(f"     [{tint}]{issue.text}[/{tint}]")
            if issue.advice:
                console.print(f"       [dim]{issue.advice}[/dim]")
        console.print()

    counts = report.issues_by_kind()
    if counts:
        names = {
            "tempo": "темп разъезжался",
            "beat": "не попадал в долю",
            "phrase": "заходил не на границе фразы",
            "vocal": "накладывал вокал на вокал",
            "bass": "не убирал низ",
        }
        console.print("[bold]Над чем поработать:[/bold]")
        for kind, count in sorted(counts.items(), key=lambda kv: -kv[1]):
            console.print(f"  {names.get(kind, kind)}: {count} раз")
    else:
        console.print("[green]Замечаний нет.[/green]")


def cmd_setup(args: argparse.Namespace, config: Config) -> int:
    """Делает всю подготовку одной командой: прочитать, разобрать, проиндексировать.

    Отдельная команда нужна, потому что три подготовительных шага всегда идут вместе
    и в одном порядке. Помнить их наизусть незачем.
    """
    steps = [
        ("Читаю коллекцию", cmd_scan,
         argparse.Namespace(xml=None, no_hash=False, folder=args.folder)),
        ("Разбираю структуру треков", cmd_analyze, argparse.Namespace(force=False)),
        ("Считаю отпечатки для распознавания", cmd_index,
         argparse.Namespace(force=args.force)),
    ]
    if args.vocals:
        steps.append(
            ("Размечаю вокал (это надолго)", cmd_vocals,
             argparse.Namespace(device=None, limit=None, force=False))
        )

    for number, (title, handler, sub_args) in enumerate(steps, 1):
        console.print(f"\n[bold]Шаг {number} из {len(steps)}: {title}[/bold]")
        code = handler(sub_args, config)
        if code != 0:
            console.print(
                f"\n[red]Остановился на шаге {number}.[/red] "
                "Исправь то, что написано выше, и запусти подготовку заново."
            )
            return code

    console.print("\n[bold green]Всё готово.[/bold green]")
    with open_cache(config) as cache:
        if not cache.analysis_counts()["with_vocals"]:
            console.print(
                "[dim]Вокал не размечен. Это отдельный долгий шаг, он делает подсказки "
                "точнее: rbmate vocals[/dim]"
            )
    console.print("Запускай помощника: [bold]rbmate web[/bold]")
    return 0


def cmd_export(args: argparse.Namespace, config: Config) -> int:
    """Выгружает точки сведения в XML для импорта в rekordbox."""
    require_paid(config, "export")

    from .coach import build_decks
    from .rbexport import build_document, write_document

    out = Path(args.out)
    with open_cache(config) as cache:
        require_scanned(cache)
        paths = cache.track_paths()
        tracks = {t.track_id: t for t in cache.query(include_hidden=True)}
        analyses = cache.load_all_analyses()

        playlists: list[tuple[str, list[str]]] = []
        wanted: list[str]

        if args.session is not None:
            events = cache.session_events(args.session)
            if not events:
                raise RbmateError(
                    f"У сессии №{args.session} нет событий.",
                    "Список сессий: rbmate session --list",
                )
            order = [d.track_id for d in sorted(build_decks(events), key=lambda d: d.start_sec)]
            wanted = order
            playlists.append((f"rbmate сессия {args.session}", order))
        elif args.playlist:
            wanted = [t.track_id for t in cache.query(playlist=args.playlist)]
            if not wanted:
                raise RbmateError(
                    f"В плейлисте «{args.playlist}» ничего не нашлось.",
                    "Список плейлистов: rbmate list --playlists",
                )
        else:
            wanted = [t.track_id for t in cache.query()]

    entries = []
    missing = 0
    for track_id in dict.fromkeys(wanted):
        track = tracks.get(track_id)
        path = paths.get(track_id)
        if track is None or not path:
            missing += 1
            continue
        entries.append((track, path, analyses.get(track_id)))

    if not entries:
        raise RbmateError("Нечего выгружать.", "Сначала выполни rbmate scan и rbmate analyze.")

    hot_cues = not args.memory_cues
    root, stats = build_document(
        entries, playlists, with_marks=not args.no_marks, hot_cues=hot_cues
    )
    write_document(root, out)

    console.print(
        f"Записан [bold]{out}[/bold]: треков {stats.tracks}, "
        f"меток {stats.marks}, плейлистов {stats.playlists}."
    )
    if missing:
        console.print(f"  [dim]пропущено без файла или данных: {missing}[/dim]")
    if hot_cues and not args.no_marks:
        console.print(
            "\n[yellow]Метки лягут в горячие A, B, C[/yellow] — по порядку времени: "
            "конец интро, последний\nприпев, откуда выводить.\n"
            "[dim]Если эти три ячейки у тебя заняты своими метками, они заменятся. "
            "Чтобы их\nне трогать, выгрузи с флагом --memory-cues: точки станут "
            "метками памяти, но на\nволне будут безымянными треугольниками.[/dim]"
        )
    # Подписи взяты из русской локализации самого rekordbox 7. Часть строк Pioneer
    # не перевела, и в русском окне они остаются английскими — про это сказано
    # прямо, иначе человек ищет русский текст, которого там нет.
    console.print(
        "\n[bold]Как подключить в rekordbox 7:[/bold]\n"
        "  1. Открой настройки: [bold]шестерёнка[/bold] в правом верхнем углу окна\n"
        "     rekordbox (рядом с надписью Free Plus).\n"
        "  2. Вкладка [bold]Дополнит.[/bold] → раздел [bold]База данных[/bold] →\n"
        "     строка [bold]Файл rekordbox xml[/bold] → укажи этот файл.\n"
        "  3. Вкладка [bold]Просмотр[/bold] → [bold]Схема[/bold] → в списке того, что\n"
        "     показывать слева, поставь галочку [bold]Display rekordbox xml[/bold]\n"
        "     [dim](эта строка у Pioneer не переведена и остаётся английской)[/dim]\n"
        "  4. Закрой настройки. Слева в дереве появится [bold]rekordbox xml[/bold].\n"
        "     Открой его, найди треки и перетащи их в [bold]Сборник[/bold] —\n"
        "     метки лягут на те же треки, что уже есть в коллекции.\n"
        "\n[dim]Метки rbmate подписаны, их всегда видно среди своих. "
        "master.db при этом не меняется: импорт делает сам rekordbox.[/dim]"
    )
    return 0


def cmd_structure(args: argparse.Namespace, config: Config) -> int:
    """Показывает структуру одного трека: фразы, интро, аутро, энергию."""
    with open_cache(config) as cache:
        require_scanned(cache)
        track = resolve_track(cache, args.query, args.all)
        analysis = cache.load_analysis(track.track_id)
        in_playlists = other_than_folder(
            cache.playlists_of([track.track_id]).get(track.track_id), track.folder
        )

    if analysis is None:
        raise RbmateError(
            f"Структура трека «{track.label}» ещё не разобрана.",
            "Выполни: rbmate analyze",
        )

    console.print(
        f"\n[bold]{track.label}[/bold]  "
        f"{analysis.grid_bpm:.1f} BPM по сетке  {analysis.total_bars} тактов"
    )
    if track.folder:
        console.print(f"[dim]из папки: {track.folder}[/dim]")
    if in_playlists:
        console.print(f"[dim]из плейлиста: {', '.join(in_playlists)}[/dim]")
    console.print(
        f"Запускать с [bold]{format_duration(int(analysis.first_downbeat_sec))}[/bold] — "
        "там первая доля."
    )
    mix_in = analysis.mix_in_sec
    if mix_in is not None:
        console.print(f"Разгон кончается на [bold]{format_duration(int(mix_in))}[/bold].")
    mix_out = analysis.mix_out_sec
    if mix_out is not None:
        console.print(
            f"Выводить с [bold]{format_duration(int(mix_out))}[/bold], "
            f"аутро {analysis.outro_bars} тактов. "
            f"Интро {analysis.intro_bars} тактов."
        )

    table = Table(title="Структура", header_style="bold")
    table.add_column("Начало", justify="right")
    table.add_column("Фраза")
    table.add_column("Тактов", justify="right")
    table.add_column("Энергия", justify="right")
    table.add_column("Низ", justify="right")

    for section in analysis.sections:
        bar = analysis.sec_to_bar(section.start_sec)
        table.add_row(
            format_duration(int(section.start_sec)),
            PHRASE_NAMES_RU.get(section.kind, section.kind),
            str(section.bars),
            f"{analysis.window(analysis.energy_curve, bar, section.bars):.2f}",
            f"{analysis.band_window(bar, section.bars, 0):.2f}",
        )
    console.print(table)
    return 0


def cmd_list(args: argparse.Namespace, config: Config) -> int:
    with open_cache(config) as cache:
        require_scanned(cache)
        tracks = cache.query(
            genre=args.genre,
            playlist=args.playlist,
            bpm_min=args.bpm_min,
            bpm_max=args.bpm_max,
            include_hidden=args.all,
            search=args.search,
        )

        if args.playlists:
            table = Table(title="Плейлисты", header_style="bold")
            table.add_column("Название")
            table.add_column("Треков", justify="right")
            for _, name, count in cache.playlists():
                table.add_row(name, str(count))
            console.print(table)
            return 0

        if not tracks:
            console.print("[yellow]Ничего не подошло под фильтры.[/yellow]")
            return 0

        shown = tracks[: args.limit]
        in_playlists = cache.playlists_of([t.track_id for t in shown])

        table = Table(title=f"Коллекция: {len(tracks)} треков", header_style="bold")
        table.add_column("#", justify="right", style="dim")
        table.add_column("Исполнитель и название")
        table.add_column("BPM", justify="right")
        table.add_column("Камелот", justify="center")
        table.add_column("Длина", justify="right")
        table.add_column("Жанр")

        for i, track in enumerate(shown, 1):
            camelot = track.camelot
            table.add_row(
                str(i),
                with_playlists(track.label, in_playlists.get(track.track_id), track.folder),
                f"{track.bpm:.1f}" if track.bpm else "—",
                str(camelot) if camelot else "—",
                format_duration(track.duration_sec),
                track.genre or "—",
            )
        console.print(table)
        if len(tracks) > args.limit:
            console.print(f"[dim]Показаны первые {args.limit} из {len(tracks)}. "
                          f"Больше: --limit {len(tracks)}[/dim]")
    return 0


def cmd_next(args: argparse.Namespace, config: Config) -> int:
    with open_cache(config) as cache:
        require_scanned(cache)
        current = resolve_track(cache, args.query, args.all)
        weights, notes = effective_weights(config, cache)

        # Флаг важнее запомненного выбора, а --all-folders снимает и то, и другое.
        folders = [] if args.all_folders else (args.folder or config.mix_folders)
        candidates = cache.query(
            genre=args.genre,
            playlist=args.playlist,
            bpm_min=args.bpm_min,
            bpm_max=args.bpm_max,
            include_hidden=args.all,
            folders=folders,
        )
        ranked = rank_candidates(
            current, candidates, weights=weights, energy_boost=args.energy, limit=args.limit
        )
        current_analysis = cache.load_analysis(current.track_id)
        best_analysis = (
            cache.load_analysis(ranked[0][0].track_id) if ranked else None
        )
        in_playlists = cache.playlists_of(
            [current.track_id] + [t.track_id for t, _ in ranked]
        )

    camelot = current.camelot
    console.print(
        f"\nСейчас играет: [bold]{current.label}[/bold]  "
        f"{current.bpm:.1f} BPM  {camelot or '—'}  {format_duration(current.duration_sec)}"
        if current.bpm
        else f"\nСейчас играет: [bold]{current.label}[/bold]  BPM неизвестен  {camelot or '—'}"
    )
    if current.folder:
        console.print(f"[dim]из папки: {current.folder}[/dim]")
    here = other_than_folder(in_playlists.get(current.track_id), current.folder)
    if here:
        console.print(f"[dim]из плейлиста: {', '.join(here)}[/dim]")
    if folders:
        console.print(f"[dim]Ищу кандидатов только в папках: {', '.join(folders)}.[/dim]")
    if args.energy:
        console.print(
            "[magenta]Режим подъёма энергии: "
            "тяну к более быстрым трекам и скачку +7.[/magenta]"
        )
    for note in notes:
        console.print(f"[dim]Замечание: {note}.[/dim]")

    if not ranked:
        console.print("[yellow]Кандидатов не нашлось. Ослабь фильтры.[/yellow]")
        return 0

    table = Table(title="Куда сводить дальше", header_style="bold")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Исполнитель и название")
    table.add_column("BPM", justify="right")
    table.add_column("Камелот", justify="center")
    table.add_column("Балл", justify="right")
    table.add_column("Почему")

    for i, (track, result) in enumerate(ranked, 1):
        percent = result.bpm_delta_percent
        delta = f" ({percent:+.1f}%)" if percent is not None else ""
        style = "green" if result.score >= 0.8 else ("yellow" if result.score >= 0.6 else "dim")
        table.add_row(
            str(i),
            with_playlists(track.label, in_playlists.get(track.track_id), track.folder),
            (f"{track.bpm:.1f}{delta}" if track.bpm else "—"),
            str(track.camelot) if track.camelot else "—",
            f"[{style}]{result.score:.2f}[/{style}]",
            result.explanation,
        )
    console.print(table)

    best_track, best = ranked[0]
    console.print(f"\n[bold green]Совет:[/bold green] ставь «{best_track.label}». {best.mix_hint}.")

    plan = (
        plan_mix(current_analysis, best_analysis)
        if current_analysis and best_analysis
        else None
    )
    if plan is not None:
        console.print("\n[bold]План сведения[/bold]")
        for line in (plan.outgoing_line, plan.incoming_line, plan.next_line):
            if line:
                console.print(f"  [cyan]{line}[/cyan]")
        for i, step in enumerate(plan.steps, 1):
            colour = "yellow" if ("низ" in step and plan.bass_conflict) else "white"
            console.print(f"  {i}. [{colour}]{step}[/{colour}]")
    else:
        missing = "текущего трека" if current_analysis is None else "кандидата"
        console.print(
            f"\n[dim]План сведения не построить: структура {missing} не разобрана. "
            "Выполни rbmate analyze.[/dim]"
        )
    return 0


def cmd_config(args: argparse.Namespace, config: Config) -> int:
    path = save_config(config)
    console.print(f"Конфиг записан: {path}")
    console.print("[dim]Веса скоринга и правила фильтрации правятся прямо в этом файле.[/dim]")
    return 0


# --- разбор аргументов ---------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rbmate",
        description="Ассистент для начинающего диджея поверх rekordbox.",
    )
    parser.add_argument("--version", action="version", version=f"rbmate {__version__}")
    parser.add_argument("--db", type=Path, help="путь к master.db")
    parser.add_argument("--cache", type=Path, help="путь к локальному кэшу")
    parser.add_argument("--xml", type=Path, help="читать коллекцию из XML-экспорта")
    parser.add_argument(
        "--log-level",
        default="warning",
        choices=["debug", "info", "warning", "error"],
        help="подробность логов",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="проверить окружение").set_defaults(func=cmd_doctor)

    scan = sub.add_parser("scan", help="прочитать коллекцию и обновить кэш")
    scan.add_argument("--folder", type=Path, help="читать музыку из папки, без rekordbox")
    scan.add_argument("--no-hash", action="store_true", help="не считать хэши файлов, быстрее")
    scan.set_defaults(func=cmd_scan)

    analyze = sub.add_parser("analyze", help="разобрать структуру треков")
    analyze.add_argument(
        "--force", action="store_true", help="пересчитать даже то, что уже разобрано"
    )
    analyze.set_defaults(func=cmd_analyze)

    devices = sub.add_parser("devices", help="показать входы звука")
    devices.add_argument("--set", type=int, metavar="N", help="запомнить этот вход")
    devices.set_defaults(func=cmd_devices)

    listen = sub.add_parser("listen", help="слушать звук и подсказывать вживую")
    listen.add_argument("--device", help="номер или имя входа, см. rbmate devices")
    listen.add_argument("--file", help="слушать файл вместо звуковой карты")
    listen.add_argument("--start", type=float, default=0.0, help="с какой секунды файла")
    listen.add_argument("--speed", type=float, default=1.0, help="скорость проигрывания файла")
    listen.add_argument("--fast", action="store_true", help="без задержек, для проверки")
    listen.add_argument("--limit", type=int, default=6, help="сколько кандидатов держать")
    listen.add_argument("--playlist", help="искать кандидатов только в этом плейлисте")
    listen.add_argument("--energy", action="store_true", help="режим подъёма энергии")
    listen.add_argument("--record", action="store_true", help="записать сессию для разбора")
    listen.set_defaults(func=cmd_listen)

    web = sub.add_parser("web", help="веб-морда на localhost, удобно с телефона")
    web.add_argument("--host", default="127.0.0.1", help="0.0.0.0, чтобы открыть с телефона")
    web.add_argument("--port", type=int, default=8733)
    web.add_argument("--device", help="номер или имя входа, см. rbmate devices")
    web.add_argument("--file", help="слушать файл вместо звуковой карты")
    web.add_argument("--start", type=float, default=0.0, help="с какой секунды файла")
    web.add_argument("--speed", type=float, default=1.0, help="скорость проигрывания файла")
    web.add_argument("--limit", type=int, default=6, help="сколько кандидатов показывать")
    web.add_argument("--playlist", help="искать кандидатов только в этом плейлисте")
    web.add_argument("--energy", action="store_true", help="режим подъёма энергии")
    web.add_argument("--record", action="store_true", help="записать сессию для разбора")
    web.set_defaults(func=cmd_web)

    setup = sub.add_parser("setup", help="подготовить всё за один раз: scan, analyze, index")
    setup.add_argument("--folder", type=Path, help="читать музыку из папки, без rekordbox")
    setup.add_argument("--vocals", action="store_true", help="заодно разметить вокал")
    setup.add_argument("--force", action="store_true", help="пересобрать индекс заново")
    setup.set_defaults(func=cmd_setup)

    export = sub.add_parser("export", help="выгрузить точки сведения в XML для rekordbox")
    export.add_argument("--out", default="rbmate.xml", help="куда записать файл")
    export.add_argument("--session", type=int, help="выгрузить сессию как плейлист")
    export.add_argument("--playlist", help="выгрузить только этот плейлист")
    export.add_argument("--no-marks", action="store_true", help="без меток, только треки")
    export.add_argument(
        "--memory-cues", action="store_true",
        help="метками памяти вместо горячих: не тронет твои A–H, но на волне "
             "они безымянные треугольники",
    )
    export.set_defaults(func=cmd_export)

    session = sub.add_parser("session", help="разбор записанной сессии")
    session.add_argument("session_id", nargs="?", type=int, help="номер сессии")
    session.add_argument("--list", action="store_true", help="показать список сессий")
    session.add_argument("--verbose", action="store_true", help="показать и удачные места")
    session.add_argument("--delete", type=int, metavar="N", help="удалить сессию")
    session.set_defaults(func=cmd_session)

    index = sub.add_parser("index", help="построить индекс отпечатков для распознавания")
    index.add_argument("--force", action="store_true", help="пересобрать заново")
    index.set_defaults(func=cmd_index)

    vocals = sub.add_parser("vocals", help="разметить вокал через разделение на стемы")
    vocals.add_argument("--device", help="cuda или cpu, по умолчанию выбирается сам")
    vocals.add_argument("--limit", type=int, help="обработать только N треков")
    vocals.add_argument("--force", action="store_true", help="пересчитать уже размеченное")
    vocals.set_defaults(func=cmd_vocals)

    structure = sub.add_parser("structure", help="показать структуру одного трека")
    structure.add_argument("query", help="часть названия трека или его идентификатор")
    structure.add_argument("--all", action="store_true", help="искать и среди скрытого")
    structure.set_defaults(func=cmd_structure)

    listing = sub.add_parser("list", help="показать коллекцию")
    listing.add_argument("search", nargs="?", help="часть названия или исполнителя")
    listing.add_argument("--genre", help="фильтр по жанру")
    listing.add_argument("--playlist", help="фильтр по плейлисту rekordbox")
    listing.add_argument("--bpm-min", type=float, help="нижняя граница темпа")
    listing.add_argument("--bpm-max", type=float, help="верхняя граница темпа")
    listing.add_argument("--limit", type=int, default=50, help="сколько строк показать")
    listing.add_argument("--all", action="store_true", help="показать и скрытое: сэмплы, лупы")
    listing.add_argument("--playlists", action="store_true", help="показать список плейлистов")
    listing.set_defaults(func=cmd_list)

    nxt = sub.add_parser("next", help="подобрать следующий трек")
    nxt.add_argument("query", help="часть названия трека или его идентификатор")
    nxt.add_argument("--limit", "-n", type=int, default=10, help="сколько кандидатов показать")
    nxt.add_argument("--genre", help="фильтр по жанру")
    nxt.add_argument("--playlist", help="фильтр по плейлисту rekordbox")
    nxt.add_argument(
        "--folder", action="append", default=None, metavar="ИМЯ",
        help="искать только в этой папке; можно повторить для нескольких",
    )
    nxt.add_argument(
        "--all-folders", action="store_true",
        help="не учитывать папки, выбранные в интерфейсе",
    )
    nxt.add_argument("--bpm-min", type=float, help="нижняя граница темпа")
    nxt.add_argument("--bpm-max", type=float, help="верхняя граница темпа")
    nxt.add_argument("--energy", action="store_true", help="режим подъёма энергии")
    nxt.add_argument("--all", action="store_true", help="искать и среди скрытого")
    nxt.set_defaults(func=cmd_next)

    cfg = sub.add_parser("config", help="записать конфиг со значениями по умолчанию")
    cfg.set_defaults(func=cmd_config)

    setup_cmd = sub.add_parser(
        "install", help="установить программу: ярлык в меню Пуск и запись для удаления"
    )
    setup_cmd.add_argument("--quiet", action="store_true", help="без сообщений")
    setup_cmd.set_defaults(func=cmd_install)

    remove_cmd = sub.add_parser("uninstall", help="удалить установленную программу")
    remove_cmd.add_argument("--quiet", action="store_true", help="без сообщений")
    remove_cmd.set_defaults(func=cmd_uninstall)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        config = apply_overrides(load_config(), db=args.db, cache=args.cache)
        if args.xml:
            config.xml_path = args.xml
        return int(args.func(args, config))
    except AmbiguousTrackError as exc:
        console.print(f"[yellow]{exc.message}[/yellow]")
        table = Table(header_style="bold")
        table.add_column("Идентификатор", style="dim")
        table.add_column("Трек")
        for track_id, label in exc.matches:
            table.add_row(track_id, label)
        console.print(table)
        console.print("[dim]Повтори команду с более точным запросом или с идентификатором.[/dim]")
        return 2
    except RbmateError as exc:
        console.print(f"[red]Ошибка:[/red] {exc.message}")
        if exc.hint:
            console.print(f"[dim]{exc.hint}[/dim]")
        return 1
    except KeyboardInterrupt:
        console.print("\nПрервано.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
