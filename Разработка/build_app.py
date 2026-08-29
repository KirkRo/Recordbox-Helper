"""Сборка rbmate в один exe для Windows.

Запуск:  .venv\\Scripts\\python.exe "Разработка\\build_app.py"

Что важно знать про эту сборку.

**torch сюда не кладётся.** Разметка вокала тянет за собой несколько гигабайт, и
если положить их в exe, файл станет неподъёмным ради шага, который большинство
не проходит ни разу. Команда `vocals` в собранном приложении просто скажет, что
нужна отдельная установка.

**Собирается папкой, а не одним файлом.** Один файл при каждом запуске
распаковывает себя во временный каталог: это лишние секунды ожидания и лишние
гигабайты записи на диск. Папка стартует сразу.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

# Сам файл лежит в «Разработка», а корень проекта — на уровень выше:
# там .venv, pyproject.toml и пакет rbmate.
ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
DOCS = ROOT / "Документы"
BUILD_HELPERS = ROOT / "Разработка"
NAME = "rbmate"
PRODUCT = "rbmate"
PUBLISHER = "rbmate"
DESCRIPTION = "rbmate — помощник диджея"
COPYRIGHT = "© 2026 rbmate"

# Папка с потрохами. По умолчанию PyInstaller зовёт её _internal, и внутри сразу
# видно python312.dll — программа выглядит скриптом, а не приложением. Имя ничего
# не прячет по-настоящему (dll остаётся dll), но и не сообщает лишнего с порога.
CONTENTS = "resources"


def read_version() -> str:
    """Версия из самого пакета: два места для одного числа рано или поздно разойдутся."""
    text = (ROOT / "rbmate" / "__init__.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("не нашёл __version__ в rbmate/__init__.py")


VERSION = read_version()

# Что заведомо не нужно внутри приложения. Каждый пункт — это десятки или сотни
# мегабайт, которые PyInstaller утащил бы за компанию.
EXCLUDE = [
    "torch", "torchaudio", "torchvision",
    "pytest", "mypy", "ruff", "pyinstaller",
    "matplotlib", "IPython", "tkinter", "PIL",
    "notebook", "jupyter", "setuptools", "pip",
]

# Что PyInstaller не находит сам: подключается динамически или прячется за C.
HIDDEN = [
    "rbmate.cli",
    "sqlcipher3",
    "sqlcipher3.dbapi2",
    "sounddevice",
    "webview.platforms.edgechromium",
    "clr_loader",
]


def version_tuple() -> tuple[int, int, int, int]:
    parts = [int(p) for p in VERSION.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2], 0)


def write_version_resource() -> Path:
    """Свойства файла: то, что видно в «Подробно» у exe и в окне SmartScreen.

    Без этого exe выглядит безымянным: пустой производитель, пустое описание,
    нет версии. Windows такой файл показывает как «Неизвестный издатель» с
    прочерками, и доверия он не вызывает даже подписанный.
    """
    numbers = version_tuple()
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={numbers},
    prodvers={numbers},
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041904b0',
        [StringStruct('CompanyName', '{PUBLISHER}'),
         StringStruct('FileDescription', '{DESCRIPTION}'),
         StringStruct('FileVersion', '{VERSION}'),
         StringStruct('InternalName', '{NAME}'),
         StringStruct('LegalCopyright', '{COPYRIGHT}'),
         StringStruct('OriginalFilename', '{NAME}.exe'),
         StringStruct('ProductName', '{PRODUCT}'),
         StringStruct('ProductVersion', '{VERSION}')])
    ]),
    # 1049 — русский, 1200 — кодировка Unicode. Без этой пары Windows берёт
    # свойства из английской таблицы, которой у нас нет, и показывает пустоту.
    VarFileInfo([VarStruct('Translation', [1049, 1200])])
  ]
)
"""
    path = BUILD_HELPERS / "version_info.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run(args: list[str]) -> None:
    print("$", " ".join(args))
    result = subprocess.run(args, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f"сборка прервалась на: {' '.join(args)}")


def build() -> Path:
    for path in (DIST / NAME, BUILD):
        if path.exists():
            shutil.rmtree(path)

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name", NAME,
        # Окно, а не консоль: приложение не должно показывать чёрный квадрат.
        "--windowed",
        "--icon", str(ROOT / "rbmate" / "assets" / "rbmate.ico"),
        "--contents-directory", CONTENTS,
        "--version-file", str(write_version_resource()),
        # Иконка нужна и внутри: её ставит на своё окно pywebview.
        "--add-data", f"{ROOT / 'rbmate' / 'assets'}{';'}rbmate/assets",
        # Юридические тексты открываются прямо в приложении, значит должны
        # приехать вместе с ним. Кладём рядом с исполняемым, а не в подпапку:
        # read_document ищет их и там, и там.
        "--add-data", f"{DOCS / 'ПОЛИТИКА.md'}{';'}.",
        "--add-data", f"{DOCS / 'АВТОРСКОЕ ПРАВО.md'}{';'}.",
        # Служебный файл PyInstaller — в «Разработку», чтобы не сорил в корне.
        "--specpath", str(ROOT / "Разработка"),
    ]
    for module in HIDDEN:
        args += ["--hidden-import", module]
    for module in EXCLUDE:
        args += ["--exclude-module", module]
    args.append(str(ROOT / "rbmate" / "__main__.py"))

    run(args)
    return DIST / NAME / f"{NAME}.exe"


def make_installer_shortcut(exe: Path) -> Path | None:
    """Ярлык «Установить rbmate» рядом с папкой приложения.

    Запускает тот же exe с командой `install`: отдельный установщик собирать не
    надо, всё уже внутри. Имя по-русски — ярлыку это можно, в отличие от
    bat-файла, который cmd.exe читает в системной кодировке.
    """
    import sys

    sys.path.insert(0, str(ROOT))
    from rbmate.winsetup import SetupError, make_shortcut

    link = DIST / "Установить rbmate.lnk"
    try:
        make_shortcut(link, exe, arguments="install",
                      description="Установить rbmate: ярлык в меню Пуск")
    except SetupError as error:
        print(f"Ярлык установки сделать не вышло: {error}")
        return None
    return link


def report(exe: Path) -> None:
    if not exe.is_file():
        raise SystemExit(f"не нашёл собранный файл: {exe}")
    folder = exe.parent
    total = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    print()
    print(f"Готово: {exe}")
    print(f"Размер папки: {total / 1024 / 1024:.0f} МБ")
    print("Запускать сам exe; папку рядом с ним не разбирать.")


if __name__ == "__main__":
    built = build()
    report(built)
    link = make_installer_shortcut(built)
    if link is not None:
        print(f"Ярлык установки: {link}")
