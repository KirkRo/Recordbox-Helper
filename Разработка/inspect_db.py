"""Разведка master.db rekordbox 7.

Открывает базу СТРОГО на чтение (SQLite URI mode=ro) и печатает:
  * список таблиц с количеством строк,
  * полную схему таблицы контента (DjmdContent) и связанных справочников,
  * три строки данных в читаемом виде.

Ничего не пишет в базу rekordbox. Запуск:
    python Разработка/inspect_db.py [--db PATH] [--table DjmdContent] [--rows 3]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

try:
    import sqlcipher3  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    sqlcipher3 = None  # type: ignore[assignment]


class InspectError(RuntimeError):
    """Понятная пользователю ошибка разведки базы."""


CONTENT_TABLE = "DjmdContent"
# Справочники, на которые DjmdContent ссылается по идентификатору.
LOOKUP_TABLES = ("DjmdKey", "DjmdGenre", "DjmdArtist", "DjmdAlbum", "DjmdLabel")


def rekordbox_is_running() -> list[str]:
    """Возвращает имена запущенных процессов rekordbox (пустой список, если закрыт)."""
    try:
        import psutil  # type: ignore[import-not-found]
    except ImportError:
        psutil = None  # type: ignore[assignment]

    names: list[str] = []
    if psutil is not None:
        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").lower()
            if "rekordbox" in name:
                names.append(name)
        return sorted(set(names))

    if sys.platform == "win32":
        import subprocess

        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="cp866",
            errors="replace",
        ).stdout
        for line in out.splitlines():
            head = line.split(",")[0].strip('"').lower()
            if "rekordbox" in head:
                names.append(head)
    return sorted(set(names))


def find_db_path() -> Path:
    """Ищет master.db через options.json агента rekordbox, затем по дефолтному пути."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise InspectError("Переменная окружения APPDATA не задана.")
    pioneer = Path(appdata) / "Pioneer"

    options = pioneer / "rekordboxAgent" / "storage" / "options.json"
    if options.is_file():
        data = json.loads(options.read_text(encoding="utf-8"))
        for key, value in data.get("options", []):
            if key == "db-path" and value:
                path = Path(value)
                if path.is_file():
                    return path

    fallback = pioneer / "rekordbox" / "master.db"
    if fallback.is_file():
        return fallback

    raise InspectError(
        f"master.db не найден. Проверены {options} и {fallback}. "
        "Укажи путь явно через --db."
    )


def get_key() -> str:
    """Берёт ключ SQLCipher из pyrekordbox (он зашит в пакет, сеть не нужна)."""
    try:
        from pyrekordbox.db6.database import BLOB
        from pyrekordbox.utils import deobfuscate
    except ImportError as exc:  # pragma: no cover
        raise InspectError(
            "Не установлен pyrekordbox. Поставь его: pip install pyrekordbox"
        ) from exc
    return deobfuscate(BLOB)


def connect_readonly(db_path: Path, key: str) -> Any:
    if sqlcipher3 is None:
        raise InspectError(
            "Не установлен sqlcipher3. На Windows работает пакет sqlcipher3-wheels: "
            "pip install sqlcipher3-wheels"
        )
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlcipher3.dbapi2.connect(uri, uri=True)
    conn.execute(f"PRAGMA key='{key}'")
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except Exception as exc:
        conn.close()
        raise InspectError(
            "Не удалось расшифровать базу. Ключ не подошёл или файл повреждён."
        ) from exc
    return conn


def fetch_all(conn: Any, sql: str, params: Sequence[Any] = ()) -> list[tuple[Any, ...]]:
    return list(conn.execute(sql, params).fetchall())


def print_header(text: str) -> None:
    print()
    print("=" * 78)
    print(text)
    print("=" * 78)


def list_tables(conn: Any) -> list[str]:
    rows = fetch_all(
        conn,
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name",
    )
    return [r[0] for r in rows]


def print_tables(conn: Any, tables: Iterable[str]) -> None:
    print_header("ТАБЛИЦЫ")
    for name in tables:
        try:
            count: Any = fetch_all(conn, f'SELECT count(*) FROM "{name}"')[0][0]
        except Exception as exc:
            count = f"ошибка: {exc}"
        print(f"  {name:<40} {count}")


def print_schema(conn: Any, table: str) -> None:
    print_header(f"СХЕМА {table}")
    ddl = fetch_all(
        conn,
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    )
    if not ddl:
        print(f"  таблицы {table} нет в базе")
        return

    print("  -- columns (cid, name, type, flags)")
    info = fetch_all(conn, f'PRAGMA table_info("{table}")')
    for cid, name, ctype, notnull, dflt, pk in info:
        flags = []
        if pk:
            flags.append(f"pk={pk}")
        if notnull:
            flags.append("NOT NULL")
        if dflt is not None:
            flags.append(f"default={dflt}")
        suffix = ("  [" + ", ".join(flags) + "]") if flags else ""
        print(f"  {cid:>3}  {name:<28} {ctype or '?':<12}{suffix}")

    idx = fetch_all(conn, f'PRAGMA index_list("{table}")')
    if idx:
        print("\n  -- indexes")
        for row in idx:
            print(f"     {row[1]}  unique={row[2]}")


def print_rows(conn: Any, table: str, limit: int) -> None:
    print_header(f"ДАННЫЕ {table}, первые {limit} строк")
    cur = conn.execute(f'SELECT * FROM "{table}" LIMIT {int(limit)}')
    columns = [d[0] for d in cur.description]
    rows = cur.fetchall()
    if not rows:
        print("  пусто")
        return
    width = max(len(c) for c in columns)
    for i, row in enumerate(rows, 1):
        print(f"\n  --- строка {i} ---")
        for col, value in zip(columns, row, strict=False):
            if isinstance(value, bytes):
                shown: Any = f"<bytes len={len(value)}>"
            elif value is None:
                shown = "NULL"
            else:
                shown = value
            print(f"    {col:<{width}} : {shown}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разведка схемы master.db rekordbox")
    parser.add_argument("--db", type=Path, default=None, help="путь к master.db")
    parser.add_argument("--table", default=CONTENT_TABLE, help="таблица контента")
    parser.add_argument("--rows", type=int, default=3, help="сколько строк данных печатать")
    parser.add_argument(
        "--all-schemas",
        action="store_true",
        help="печатать схему всех таблиц, а не только контента и справочников",
    )
    args = parser.parse_args(argv)

    try:
        running = rekordbox_is_running()
        if running:
            raise InspectError(
                "rekordbox запущен (" + ", ".join(running) + "). "
                "Закрой его полностью, включая rekordboxAgent, и повтори."
            )

        db_path = args.db or find_db_path()
        if not db_path.is_file():
            raise InspectError(f"Файл {db_path} не найден.")

        print(f"База:   {db_path}")
        print(f"Размер: {db_path.stat().st_size / 1024 / 1024:.2f} МБ")

        conn = connect_readonly(db_path, get_key())
        try:
            tables = list_tables(conn)
            print_tables(conn, tables)

            # В rekordbox 7 таблицы называются djmdContent, а не DjmdContent,
            # поэтому сверяем имена без учёта регистра.
            by_lower = {t.lower(): t for t in tables}
            targets = tables if args.all_schemas else [args.table, *LOOKUP_TABLES]
            for name in targets:
                real = by_lower.get(name.lower())
                if real:
                    print_schema(conn, real)

            print_rows(conn, args.table, args.rows)
        finally:
            conn.close()
    except InspectError as exc:
        print(f"\nОШИБКА: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
