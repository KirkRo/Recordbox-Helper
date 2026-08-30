"""Два языка интерфейса программы.

Главный тест здесь — `test_dictionary_still_matches_the_page`. Приём с
подстановкой ломается молча: поправил надпись в `web.py`, пара перестала
находиться, по-русски всё как было, а по-английски осталась русская строка.
Заметить это глазами можно только случайно, поэтому проверяет тест.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rbmate import i18n
from rbmate.config import Config
from rbmate.web import PAGE, page_html
from rbmate.webapi import Backend


def test_dictionary_still_matches_the_page() -> None:
    """Каждая русская надпись из словаря обязана быть в странице.

    Пропала — значит перевод для неё больше не срабатывает. Список в сообщении
    показывает, что именно чинить.
    """
    gone = i18n.missing_from(PAGE)
    assert gone == [], f"надписи изменились в web.py, перевод отвалился: {gone}"


def test_russian_page_is_untouched() -> None:
    assert page_html("ru") == page_html()
    assert "Библиотека" in page_html("ru")


def test_english_page_is_actually_translated() -> None:
    english = page_html("en")
    assert "Library" in english
    assert "Settings" in english
    assert "Библиотека" not in english


def test_unknown_language_falls_back_to_russian() -> None:
    """Мусор в настройках не должен ломать интерфейс — просто русский."""
    assert page_html("клингонский") == page_html("ru")


def test_long_phrases_are_replaced_before_short_ones() -> None:
    """Иначе «ключ» подменился бы внутри «ключевые времена», и вышла бы каша."""
    lengths = [len(russian) for russian, _ in i18n._pairs()]
    assert lengths == sorted(lengths, reverse=True)


# --- ответы сервера --------------------------------------------------------


def test_track_titles_are_never_translated() -> None:
    """Трек с названием «Ключ» обязан остаться «Ключ», а не стать «key».

    Ради этого список переводимых полей закрытый: подписи программа сочиняет
    сама, а названия и исполнителей приносит коллекция.
    """
    payload = {
        "title": "Ключ",
        "artist": "Интро",
        "playlist": "Библиотека",
        "notes": ["до сведения"],
    }
    answer = i18n.translate_payload(payload, "en")
    assert answer["title"] == "Ключ"
    assert answer["artist"] == "Интро"
    assert answer["playlist"] == "Библиотека"
    assert answer["notes"] == ["until the mix"]


def test_nested_hints_are_translated() -> None:
    payload = {"deck": {"hint": "наложение", "title": "наложение"}}
    answer = i18n.translate_payload(payload, "en")
    assert answer["deck"]["hint"] == "overlap"
    # Внутри переводимого поля переводится всё, но «title» рядом с ним — нет.
    assert answer["deck"]["title"] == "наложение"


def test_russian_payload_is_returned_as_is() -> None:
    payload = {"notes": ["до сведения"]}
    assert i18n.translate_payload(payload, "ru") == payload


# --- выбор языка -----------------------------------------------------------


def test_language_is_remembered(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    assert backend.set_language("en")["ok"] is True
    assert backend.config.language == "en"
    assert backend.settings()["language"] == "en"


def test_unknown_language_is_refused(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db", language="ru"))
    answer = backend.set_language("эльфийский")
    assert answer["ok"] is False
    assert backend.config.language == "ru"


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_every_language_has_a_name_of_its_own(language: str) -> None:
    """В переключателе язык подписывают на нём самом, иначе его не узнают."""
    assert i18n.LANGUAGE_NAMES[language]


def test_server_messages_still_exist_in_the_code() -> None:
    """Сообщения сервера в странице не лежат — проверяем их по исходникам.

    Та же беда, что и с надписями: поправил текст в Python, пара перестала
    находиться, и по-английски осталась русская фраза.
    """
    import rbmate

    package = Path(rbmate.__file__).parent
    sources = chr(10).join(
        f.read_text(encoding="utf-8") for f in package.glob("*.py")
    )
    gone = [phrase for phrase in i18n.MESSAGES if phrase not in sources]
    assert gone == [], f"сообщения изменились в коде, перевод отвалился: {gone}"
