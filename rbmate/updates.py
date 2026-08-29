"""Проверка новой версии.

Единственное место во всей программе, которое выходит в интернет, и поэтому
устроено так, чтобы про него нельзя было забыть.

Три правила, которые здесь соблюдаются.

**Только по запросу.** Проверка выключена, пока человек её не включил. Никаких
«по умолчанию включим, всё равно никто не заметит».

**Ничего о пользователе не уходит.** Запрашивается один маленький файл с номером
последней версии. Ни коллекция, ни ключ, ни идентификатор машины, ни даже нынешняя
версия в запрос не попадают: сравнение делается уже здесь, на месте.

**Никакой тихой самоустановки.** Программа может сказать, что вышло новое, и
показать что именно. Скачивать и подменять себя она не будет: подменять
исполняемый файл за спиной у человека — это ровно то поведение, от которого
антивирусы и существуют.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import __version__

logger = logging.getLogger(__name__)

TIMEOUT_SEC = 6.0
# Куда ходить за номером версии. Обычный статический файл, никакого приёма данных.
#
# Адрес — бесплатный поддомен Netlify, а не свой домен: покупать домен ради одного
# файла рано. Не Vercel, хотя изначально планировался он: с российского подключения
# `vercel.com` и `api.vercel.com` недоступны, завести там проект нельзя.
#
# Следствие, о котором надо помнить: поддомен занимает тот, кто первым назвал так
# сайт. Если при развёртывании имя окажется занято, правильный адрес вписывается в
# настройках (`update_url`), а не правится здесь — иначе у уже установленных копий
# он останется старым.
DEFAULT_MANIFEST = "https://rbmate.netlify.app/version.json"


@dataclass
class UpdateInfo:
    """Ответ проверки в том виде, в каком его показывают человеку."""

    checked: bool = False
    current: str = __version__
    latest: str = ""
    newer: bool = False
    notes: list[str] = field(default_factory=list)
    error: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "checked": self.checked,
            "current": self.current,
            "latest": self.latest,
            "newer": self.newer,
            "notes": self.notes,
            "error": self.error,
        }


def parse_version(text: str) -> tuple[int, ...]:
    """Версия числами: «1.10.2» больше, чем «1.9.9», а по строкам — наоборот.

    Цифры берутся только с начала куска. Если собирать их отовсюду, «1.0-beta3»
    превращается в (1, 3) и оказывается новее, чем вышедшая 1.0.
    """
    parts: list[int] = []
    for chunk in (text or "").split("."):
        digits = ""
        for character in chunk.strip():
            if not character.isdigit():
                break
            digits += character
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def check(url: str = DEFAULT_MANIFEST, current: str = __version__) -> UpdateInfo:
    """Спрашивает у сервера номер последней версии.

    Ошибка сети — это не беда и не повод пугать: значит, проверить не вышло.
    Программа от этого работать не перестаёт.
    """
    info = UpdateInfo(current=current)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"rbmate/{current}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as answer:
            payload = json.loads(answer.read(64 * 1024).decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        info.error = f"не удалось связаться с сервером обновлений: {exc}"
        return info
    except (ValueError, UnicodeDecodeError) as exc:
        info.error = f"сервер ответил не тем, чем ожидалось: {exc}"
        return info

    info.checked = True
    info.latest = str(payload.get("version") or "")
    notes = payload.get("notes") or []
    if isinstance(notes, list):
        info.notes = [str(n) for n in notes[:10]]
    info.newer = bool(info.latest) and is_newer(info.latest, current)
    return info
