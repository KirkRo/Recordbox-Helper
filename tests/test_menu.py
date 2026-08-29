"""Тесты меню запуска. Сам ввод-вывод не гоняем, проверяем связность."""

from __future__ import annotations

import pytest

from rbmate import menu


def test_every_menu_item_has_an_action() -> None:
    """Пункт без обработчика — это молча ничего не делающая кнопка."""
    for item in menu.ITEMS:
        if item.key == "0":
            continue
        assert item.key in menu.ACTIONS, f"пункт «{item.title}» никуда не ведёт"


def test_no_stray_actions() -> None:
    keys = {item.key for item in menu.ITEMS}
    assert set(menu.ACTIONS) <= keys


def test_menu_has_an_exit() -> None:
    assert any(item.key == "0" for item in menu.ITEMS)


def test_menu_keys_are_unique() -> None:
    keys = [item.key for item in menu.ITEMS]
    assert len(keys) == len(set(keys))


def test_menu_draws_without_errors(capsys) -> None:
    menu.draw()
    out = capsys.readouterr().out
    assert "rbmate" in out
    for item in menu.ITEMS:
        assert item.title in out


def test_run_calls_rbmate(monkeypatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(menu.subprocess, "call", lambda args: seen.append(args) or 0)
    menu.run("doctor")
    assert seen[0][-2:] == ["rbmate.cli", "doctor"]


def test_menu_exits_on_zero(monkeypatch) -> None:
    monkeypatch.setattr(menu, "first_run_hint", lambda: None)
    monkeypatch.setattr(menu, "draw", lambda: None)
    monkeypatch.setattr("builtins.input", lambda *a: "0")
    assert menu.main() == 0


def test_menu_survives_a_wrong_key(monkeypatch) -> None:
    answers = iter(["ерунда", "0"])
    monkeypatch.setattr(menu, "first_run_hint", lambda: None)
    monkeypatch.setattr(menu, "draw", lambda: None)
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    assert menu.main() == 0


def test_menu_exits_on_ctrl_c(monkeypatch) -> None:
    def interrupt(*args: object) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(menu, "first_run_hint", lambda: None)
    monkeypatch.setattr(menu, "draw", lambda: None)
    monkeypatch.setattr("builtins.input", interrupt)
    assert menu.main() == 0


def test_scan_asks_to_close_rekordbox(monkeypatch) -> None:
    """Шаг чтения базы обязан предупредить: с открытым rekordbox он не сработает."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: "нет")
    menu.action_scan()
    assert calls == []

    monkeypatch.setattr(menu, "ask", lambda prompt: "да")
    menu.action_scan()
    assert calls == [("setup",)]


def test_session_action_needs_a_number(monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: "")
    menu.action_session()
    assert calls == [("session", "--list")]


def test_session_action_opens_the_report(monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: "7")
    menu.action_session()
    assert ("session", "7") in calls


def test_web_action_stays_on_this_computer_by_default(monkeypatch) -> None:
    """Порт в сеть открывается только по явному согласию, а не сам собой."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(menu, "ask", lambda prompt: "")
    menu.action_web()
    assert calls == [("web", "--record")]


def test_web_action_opens_to_the_network_for_a_tablet(monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(menu, "ask", lambda prompt: "да")
    menu.action_web()
    assert calls == [("web", "--record", "--host", "0.0.0.0")]


def test_next_action_skips_an_empty_query(monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: "")
    menu.action_next()
    assert calls == []


def test_vocals_action_can_be_declined(monkeypatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: "нет")
    menu.action_vocals()
    assert calls == []


@pytest.mark.parametrize("answer", ["да", "ДА", "y", "yes", "д"])
def test_confirmations_accept_common_spellings(monkeypatch, answer: str) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(menu, "run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(menu, "ask", lambda prompt: answer)
    menu.action_scan()
    assert calls == [("setup",)]
