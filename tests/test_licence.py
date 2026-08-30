"""Лицензия, обновления и служебная панель.

Здесь же проверяется, что бесплатная версия честно отказывает: фикстура с
лицензией отключается меткой `free_version`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rbmate import cli
from rbmate.config import Config
from rbmate.errors import RbmateError
from rbmate.licence import FEATURES, check, key_looks_right, make_key
from rbmate.updates import UpdateInfo, is_newer, parse_version
from rbmate.updates import check as check_updates
from rbmate.webapi import Backend, human_size


@pytest.fixture(autouse=True)
def paid_tiers_exist(monkeypatch):
    """Весь этот файл проверяет разделение бесплатного и платного.

    Сейчас платного нет: `licence.EVERYTHING_FREE` открывает всё всем, пока
    программа раздаётся даром. Без этой фикстуры файл проверял бы пустоту, и
    разделение осталось бы без единой проверки до того дня, когда подписки
    включат обратно, — то есть ровно до момента, когда ошибка будет стоить денег.
    """
    monkeypatch.setattr("rbmate.licence.EVERYTHING_FREE", False)


# --- ключ ---------------------------------------------------------------


def test_no_key_means_free_not_broken() -> None:
    """Пустой ключ — это бесплатная версия, а не ошибка."""
    state = check("")
    assert state.paid is False
    assert state.allows("next")
    assert state.allows("live")
    assert not state.allows("sessions")


def test_key_matches_its_owner() -> None:
    key = make_key("Кирк")
    assert key_looks_right(key)
    assert check(key, "Кирк").paid
    assert not check(key, "Кто-то другой").paid


def test_nonsense_key_is_refused() -> None:
    for bad in ("просто текст", "RBM-1", "12345678", "rbm-aaaa-bbbb-cccc-dddd"):
        assert not check(bad).paid, bad


def test_free_part_covers_learning_to_mix() -> None:
    """Без чего нельзя научиться сводить — то бесплатно. Это осознанное деление."""
    from rbmate.licence import FREE, LITE, PRO

    free = {f.name for f in FEATURES if f.tier == FREE}
    assert {"next", "plan", "live", "library", "collection"} <= free
    # Выбор папок работал бесплатно с самого начала: забирать его нельзя.
    assert "folders" in free
    assert {f.name for f in FEATURES if f.tier == LITE} == {"sessions", "export"}
    assert {"vocals"} <= {f.name for f in FEATURES if f.tier == PRO}


def test_tiers_are_nested() -> None:
    """Старший тариф обязан включать всё, что даёт младший."""
    from rbmate.licence import LITE, PRO, make_key

    lite = check(make_key("Кто-то", LITE), "Кто-то")
    pro = check(make_key("Кто-то", PRO), "Кто-то")
    for feature in FEATURES:
        if lite.allows(feature.name):
            assert pro.allows(feature.name), feature.name


def test_key_carries_its_tier() -> None:
    from rbmate.licence import LITE, PRO, make_key, tier_of_key

    assert tier_of_key(make_key("Кирк", LITE)) == LITE
    assert tier_of_key(make_key("Кирк", PRO)) == PRO
    assert tier_of_key("не ключ") == "free"


def test_lite_does_not_open_pro(tmp_path: Path) -> None:
    from rbmate.licence import LITE, make_key

    state = check(make_key("Кирк", LITE), "Кирк")
    assert state.paid
    assert state.allows("sessions") and state.allows("export")
    assert not state.allows("vocals")
    # И подсказывает, куда идти за этим.
    assert state.upgrade_to("vocals").title == "Pro"


def test_prices_match_what_was_agreed() -> None:
    from rbmate.licence import PLAN_BY_NAME

    assert PLAN_BY_NAME["free"].price_usd == 0
    assert PLAN_BY_NAME["lite"].price_usd == 3
    assert PLAN_BY_NAME["pro"].price_usd == 10


def test_unknown_feature_does_not_lock_anything() -> None:
    """Опечатка в имени не должна запирать программу посреди сета."""
    assert check("").allows("такой возможности нет")


def test_every_feature_explains_itself() -> None:
    for feature in FEATURES:
        assert feature.title and feature.why, feature.name


# --- отказ без ключа ----------------------------------------------------


@pytest.mark.free_version
def test_paid_command_refuses_and_says_what_to_do() -> None:
    """Отказ обязан назвать возможность и объяснить, что делать."""
    with pytest.raises(RbmateError) as info:
        cli.require_paid(Config(), "export")
    assert "платная" in str(info.value)
    assert "Служебная панель" in (info.value.hint or "")
    # И сказать, что остальное работает: иначе это читается как поломка.
    assert "бесплатно" in (info.value.hint or "")


@pytest.mark.free_version
def test_free_commands_are_not_touched() -> None:
    cli.require_paid(Config(), "next")
    cli.require_paid(Config(), "live")


@pytest.mark.free_version
def test_session_report_is_locked_but_explains(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    answer = backend.session(1)
    assert answer["locked"] is True
    assert answer["title"]
    assert "ключ" in answer["error"].lower()


def test_licence_opens_everything_when_present(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    state = backend.licence()
    assert state["paid"] is True
    assert all(f["open"] for f in state["features"])


# --- обновления ---------------------------------------------------------


@pytest.mark.parametrize(
    "left,right,newer",
    [("1.0.1", "1.0.0", True), ("1.10.0", "1.9.9", True),
     ("0.1.0", "0.1.0", False), ("0.0.9", "0.1.0", False)],
)
def test_version_compare_is_numeric(left: str, right: str, newer: bool) -> None:
    """По строкам «1.10» меньше «1.9», и это неверно."""
    assert is_newer(left, right) is newer


def test_version_survives_junk() -> None:
    assert parse_version("") == (0,)
    # Цифры берутся с начала куска: иначе «1.0-beta3» вышла бы новее готовой 1.0.
    assert parse_version("2.0-beta3") == (2, 0)
    assert is_newer("2.0", "2.0-beta3") is False
    assert is_newer("2.1", "2.0-beta3") is True


def test_update_check_is_off_until_asked(tmp_path: Path) -> None:
    """Единственный выход в сеть не должен включаться сам собой."""
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    state = backend.updates()
    assert state["enabled"] is False
    assert state["checked"] is False

    forced = backend.updates(force=True)
    assert forced["checked"] is False
    assert "выключена" in forced["error"]


def test_update_check_reads_a_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "version.json"
    manifest.write_text(
        json.dumps({"version": "9.9.9", "notes": ["новое окно", "быстрее"]}),
        encoding="utf-8",
    )
    info = check_updates(manifest.as_uri(), current="0.1.0")
    assert info.checked and info.newer
    assert info.latest == "9.9.9"
    assert "новое окно" in info.notes


def test_update_check_survives_a_dead_server() -> None:
    """Нет связи — это не беда и не повод пугать."""
    info = check_updates("http://127.0.0.1:9/version.json", current="0.1.0")
    assert info.checked is False
    assert info.error
    assert info.newer is False


def test_update_check_survives_garbage(tmp_path: Path) -> None:
    broken = tmp_path / "version.json"
    broken.write_text("это не json", encoding="utf-8")
    info = check_updates(broken.as_uri())
    assert info.checked is False
    assert "не тем" in info.error


def test_update_info_is_json_serialisable() -> None:
    assert json.dumps(UpdateInfo().as_dict())


# --- служебная панель ---------------------------------------------------


def test_service_panel_reports_state(tmp_path: Path, sample_collection) -> None:
    from rbmate.cache import Cache
    from rbmate.config import Filters

    cache_path = tmp_path / "c.db"
    with Cache(cache_path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)

    backend = Backend(Config(cache_path=cache_path, index_path=tmp_path / "fp.npz"))
    state = backend.service()
    assert state["version"]
    assert [c for c in state["checks"] if c["name"] == "Библиотеки"][0]["ok"]
    assert state["counts"]["total"] >= 2
    assert any(x["title"] == "Кэш коллекции" and x["exists"] for x in state["storage"])


def test_deleting_data_needs_the_word(tmp_path: Path) -> None:
    """Кнопка, на которую можно нажать случайно, стёрла бы часы разбора."""
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    for wrong in ("", "да", "yes", "УДАЛИТЬ ВСЁ"):
        assert backend.forget_everything(wrong)["ok"] is False


def test_deleting_data_removes_what_it_promised(tmp_path: Path) -> None:
    """Проверяем на настройках, уведённых во временную папку общей фикстурой.

    Раньше здесь подменяли `rbmate.webapi.config_path` по имени — и это ровно
    тот способ, которым тест однажды стёр настоящий файл пользователя: имя
    подменили в одном модуле, а удаляли через другое. Теперь путь уводит
    переменная среды, и подменять нечего.
    """
    from rbmate.config import config_path

    cache_path = tmp_path / "c.db"
    index_path = tmp_path / "fp.npz"
    cache_path.write_bytes(b"cache")
    index_path.write_bytes(b"index")

    settings = config_path()
    assert tmp_path.drive == settings.drive  # обе во временной папке, не у человека
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text("{}", encoding="utf-8")

    backend = Backend(Config(cache_path=cache_path, index_path=index_path))
    answer = backend.forget_everything("удалить")
    assert answer["ok"] is True
    assert len(answer["removed"]) == 3
    assert not cache_path.exists() and not index_path.exists()


def test_deleting_data_is_fine_when_there_is_nothing(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "нет.db", index_path=tmp_path / "нет.npz"))
    assert backend.forget_everything("удалить")["ok"] is True


@pytest.mark.parametrize(
    "size,expected",
    [(0, "—"), (512, "512 Б"), (2048, "2 КБ"), (5 * 1024**2, "5 МБ")],
)
def test_sizes_are_readable(size: int, expected: str) -> None:
    assert human_size(size) == expected


# --- экран «О программе» ------------------------------------------------


def test_about_carries_version_history_and_documents(tmp_path: Path) -> None:
    """История версий читается без интернета: сервер знает только номер."""
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    about = backend.about()
    assert about["version"] and about["build"]
    assert "©" in about["copyright"]
    assert about["releases"], "история версий пуста"
    assert all(r["version"] and r["notes"] for r in about["releases"])
    assert {d["name"] for d in about["documents"]} == {"privacy", "terms"}


def test_release_history_goes_newest_first() -> None:
    from rbmate.changelog import RELEASES, latest
    from rbmate.updates import is_newer

    assert latest() is RELEASES[0]
    for older, newer in zip(RELEASES[1:], RELEASES[:-1], strict=False):
        assert not is_newer(older.version, newer.version), older.version


def test_latest_release_matches_the_package_version() -> None:
    """Иначе экран «О программе» покажет одно, а сервер сравнит другое."""
    from rbmate import __version__
    from rbmate.changelog import latest

    assert latest().version == __version__


def test_both_legal_documents_open(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    privacy = backend.document("privacy")
    terms = backend.document("terms")
    assert "не найден" not in privacy["text"]
    assert "не найден" not in terms["text"]
    assert "©" in terms["text"]
    # Документ обязан честно предупреждать, что его не смотрел юрист.
    assert "юрист" in terms["text"]


def test_unknown_document_falls_back_to_privacy(tmp_path: Path) -> None:
    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    assert backend.document("нет такого")["title"] == "Политика конфиденциальности"


def test_update_address_is_reachable_by_shape() -> None:
    """Адрес обновлений должен быть настоящим https, а не заготовкой.

    Проверка стоит тут потому, что промахнуться легко и молча: программа просто
    перестанет находить обновления, а человек увидит «не удалось связаться».
    Домен намеренно на бесплатном поддомене Vercel — свой покупать рано.
    """
    from rbmate.updates import DEFAULT_MANIFEST

    assert DEFAULT_MANIFEST.startswith("https://")
    assert DEFAULT_MANIFEST.endswith("/version.json")
    # Заготовки вроде example.com в готовую сборку попадать не должны.
    assert "example." not in DEFAULT_MANIFEST
    assert "localhost" not in DEFAULT_MANIFEST


def test_settings_can_override_the_update_address() -> None:
    """Поддомен занимает тот, кто первым назвал так проект на Vercel.

    Если имя окажется занято, адрес должен меняться настройкой, а не правкой
    кода: у уже установленных копий правка кода ничего не изменит.
    """
    from rbmate.config import Config
    from rbmate.updates import DEFAULT_MANIFEST
    from rbmate.webapi import Backend

    backend = Backend(Config(update_url="https://свой-адрес.example/version.json"))
    assert backend.updates()["url"] == "https://свой-адрес.example/version.json"

    assert Backend(Config()).updates()["url"] == DEFAULT_MANIFEST


# --- пока программа бесплатна ---------------------------------------------


def test_subscription_tab_is_hidden_while_everything_is_free(monkeypatch) -> None:
    """Экран, предлагающий купить уже отданное даром, только сбивает с толку.

    Прячется и кнопка, и маршрут: иначе тарифы открывались бы по адресу,
    набранному руками.
    """
    from rbmate.web import page_html

    monkeypatch.setattr("rbmate.licence.EVERYTHING_FREE", True)
    html = page_html()
    assert 'data-go="plans"' not in html
    assert "plans:viewPlans" not in html
    # Остальное меню на месте: убрать лишнее не значит сломать соседнее.
    assert 'data-go="library"' in html
    assert 'data-go="about"' in html


def test_subscription_tab_returns_with_paid_plans(monkeypatch) -> None:
    """Вернуть платное — это поменять один флаг, а не искать по коду вырезанное."""
    from rbmate.web import page_html

    monkeypatch.setattr("rbmate.licence.EVERYTHING_FREE", False)
    html = page_html()
    assert 'data-go="plans"' in html
    assert "plans:viewPlans" in html
