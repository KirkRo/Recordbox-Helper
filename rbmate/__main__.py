"""Точка входа приложения.

`python -m rbmate` и собранный `rbmate.exe` открывают окно программы. Командная
строка никуда не делась и живёт по-прежнему в `python -m rbmate.cli`: она удобна
для отладки и для того, что делается раз в жизни.
"""

from __future__ import annotations

import sys


def use_utf8() -> None:
    """Заставляет консоль писать в UTF-8.

    Windows отдаёт консоли системную кодировку, и русский вывод превращается в
    кракозябры. Раньше это лечилось переменной окружения, которую надо было не
    забыть выставить; у собранного приложения такой возможности нет — его
    запускают двойным щелчком.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main() -> int:
    use_utf8()
    # Импорты абсолютные, а не относительные: собранное приложение запускает этот
    # файл как обычный скрипт, вне пакета, и относительный импорт там падает.
    # Аргументы командной строки означают, что человек хочет консольную команду,
    # а не окно: `rbmate.exe doctor` должен работать как раньше.
    if len(sys.argv) > 1:
        from rbmate.cli import main as cli_main

        return cli_main(sys.argv[1:])

    from rbmate.app import main as app_main

    return app_main()


if __name__ == "__main__":
    raise SystemExit(main())
