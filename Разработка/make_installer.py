"""Установочный exe: подписывает программу и собирает setup одним файлом.

Запуск:  .venv\\Scripts\\python.exe "Разработка\\make_installer.py"

Порядок важен и обратному не поддаётся: сначала подписывается сама программа,
потом она упаковывается в установщик, и только потом подписывается установщик.
Подписать exe после упаковки нельзя — внутрь установщика уже не залезть.

**Про подпись — честно, без обещаний.** Сертификат здесь самоподписанный: его
делает эта же машина, и подтверждать ей нечего, кроме собственного слова.
Windows такую подпись принимает только там, где сертификат заранее объявлен
доверенным, — то есть на вашем компьютере. На чужом она не даст ничего: файл
по-прежнему будет «от неизвестного издателя».

SmartScreen самоподписанная подпись не убирает вовсе. Он смотрит не на подпись
как таковую, а на репутацию: сколько людей уже скачало этот файл и не пожалело.
Репутация зарабатывается либо временем и числом загрузок, либо сертификатом
с проверкой личности (EV), который выдаёт удостоверяющий центр за деньги.
Обойти это нельзя, и делать вид, что можно, — обманывать себя.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "rbmate.iss"

# Имя владельца сертификата. Видно в свойствах файла, вкладка «Цифровые подписи».
SUBJECT = "CN=rbmate, O=rbmate, C=RU"
FRIENDLY = "rbmate — подпись разработчика"


def powershell(command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def find_certificate() -> str:
    """Отпечаток сертификата подписи. Нет — делаем новый.

    Хранится в личном хранилище пользователя (Cert:\\CurrentUser\\My). Туда его
    кладёт New-SelfSignedCertificate, и это не меняет ничьё доверие: личное
    хранилище на то и личное.
    """
    found = powershell(
        "Get-ChildItem Cert:\\CurrentUser\\My "
        f"| Where-Object {{ $_.Subject -eq '{SUBJECT}' -and $_.HasPrivateKey }} "
        "| Sort-Object NotAfter -Descending "
        "| Select-Object -First 1 -ExpandProperty Thumbprint"
    )
    thumbprint = found.stdout.strip()
    if thumbprint:
        print(f"Сертификат найден: {thumbprint}")
        return thumbprint

    print("Сертификата нет, создаю...")
    made = powershell(
        "$c = New-SelfSignedCertificate "
        f"-Subject '{SUBJECT}' "
        f"-FriendlyName '{FRIENDLY}' "
        "-Type CodeSigningCert "
        "-KeyUsage DigitalSignature "
        "-KeyLength 3072 "
        "-CertStoreLocation Cert:\\CurrentUser\\My "
        "-NotAfter (Get-Date).AddYears(5); "
        "$c.Thumbprint"
    )
    thumbprint = made.stdout.strip().splitlines()[-1] if made.stdout.strip() else ""
    if not thumbprint:
        raise SystemExit(f"не удалось создать сертификат:\n{made.stderr}")
    print(f"Сертификат создан: {thumbprint}")
    return thumbprint


def sign(target: Path, thumbprint: str, attempts: int = 5) -> str:
    """Подписывает файл и возвращает состояние доверия словом.

    Метка времени обязательна: без неё подпись протухает вместе с сертификатом,
    и через пять лет уже подписанные файлы становятся неподписанными. Служба
    меток бесплатная и публичная.

    Тонкость, на которой легко ошибиться. `Set-AuthenticodeSignature` возвращает
    `UnknownError`, когда подпись **успешно поставлена**, но цепочка упирается в
    недоверенный корень. Для самоподписанного сертификата это не ошибка, а
    нормальное состояние: файл подписан, просто Windows пока не считает эту
    подпись своей. Проверять надо не статус, а то, появилась ли подпись.

    Повторы нужны из-за антивируса. Свежесозданный exe он открывает и проверяет
    несколько секунд, и всё это время файл занят другим процессом. Одна попытка
    падает примерно в половине случаев — а сборка при этом уже прошла, и терять
    её из-за секундной блокировки глупо.
    """
    import time

    last = ""
    for attempt in range(1, attempts + 1):
        result = powershell(
            f"$c = Get-Item Cert:\\CurrentUser\\My\\{thumbprint}; "
            f"Set-AuthenticodeSignature -FilePath '{target}' -Certificate $c "
            "-HashAlgorithm SHA256 "
            "-TimestampServer 'http://timestamp.digicert.com' | Out-Null; "
            f"$s = Get-AuthenticodeSignature -FilePath '{target}'; "
            "$s.Status.ToString() + '|' + $s.SignerCertificate.Thumbprint"
        )
        answer = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
        status, _, signer = answer.partition("|")
        last = status or "без ответа"

        if signer.strip().upper() == thumbprint.upper():
            if status == "Valid":
                print(f"Подписано и доверено: {target.name}")
                return "доверено"
            print(f"Подписано: {target.name}  (Windows пока не доверяет этому сертификату)")
            return "не доверено"

        if attempt < attempts:
            print(f"  файл занят, жду и пробую ещё раз ({attempt} из {attempts - 1})...")
            time.sleep(3)

    raise SystemExit(f"подписать {target.name} не вышло: {last}")


def compiler() -> Path:
    """Где лежит компилятор Inno Setup."""
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    # winget ставит Inno Setup в папку пользователя, а не в Program Files:
    # прав администратора у него не было. Ищем во всех трёх местах.
    import os

    bases = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6",
        Path(r"C:\Program Files (x86)\Inno Setup 6"),
        Path(r"C:\Program Files\Inno Setup 6"),
    ]
    for base in bases:
        candidate = base / "ISCC.exe"
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "не нашёл компилятор Inno Setup.\n"
        "Поставить:  winget install --id JRSoftware.InnoSetup"
    )


def build_setup() -> Path:
    result = subprocess.run(
        [str(compiler()), str(SCRIPT)],
        cwd=HERE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(f"Inno Setup не собрал установщик:\n{result.stdout}\n{result.stderr}")
    made = sorted(DIST.glob("rbmate-setup-*.exe"), key=lambda p: p.stat().st_mtime)
    if not made:
        raise SystemExit("установщик собрался, но файла нет — проверь OutputDir в rbmate.iss")
    return made[-1]


def main() -> int:
    app = DIST / "rbmate" / "rbmate.exe"
    if not app.is_file():
        raise SystemExit(
            "сначала собери программу:\n"
            '  .venv\\Scripts\\python.exe "Разработка\\build_app.py"'
        )

    thumbprint = find_certificate()
    trust = sign(app, thumbprint)

    print("\nСобираю установщик...")
    setup = build_setup()
    sign(setup, thumbprint)

    size = setup.stat().st_size / 1024 / 1024
    print(f"\nГотово: {setup}")
    print(f"Размер: {size:.0f} МБ")
    print(f"Подпись: {trust}.")
    if trust == "не доверено":
        print(
            "Чтобы Windows считала эту подпись своей, сертификат надо объявить"
            " доверенным на этом компьютере. Команда — в README, раздел про подпись."
        )
    print(
        "SmartScreen самоподписанная подпись не убирает: ему нужна репутация файла"
        " или сертификат с проверкой личности от удостоверяющего центра."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
