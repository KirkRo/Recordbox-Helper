"""Тарифы: бесплатный, Lite и Pro.

Сразу о главном, чтобы не было недоразумений. **Это не защита.** Программа стоит
на компьютере пользователя, проверка ключа идёт там же, и обойти её может любой,
кто откроет исходники. Настоящая проверка требует сервера, который отвечает на
каждый запуск, — а сервера у rbmate нет и по замыслу не будет: программа не ходит
в интернет.

Значит, честная схема такая: ключ подтверждает оплату, а не запирает дверь. Кто
заплатил — вводит ключ и пользуется. Кто не хочет — пользуется бесплатной частью,
которой достаточно, чтобы научиться сводить. Никаких намёков, что программа
сломана без оплаты.

Что делится и почему. Бесплатным остаётся всё, без чего нельзя научиться: подбор,
план перехода, живой режим, библиотека. Lite добавляет то, что нужно, когда уже
играешь сеты: разбор своих ошибок и возврат меток в rekordbox. Pro — тяжёлые
вычисления и то, что экономит время на большой коллекции.

Ничего из того, что раньше работало бесплатно, в платное не переносится. Забирать
у человека то, чем он уже пользовался, нельзя.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Соль для проверки ключа. Лежит в открытую и это осознанно: см. заголовок модуля.
# Прятать её бессмысленно, а делать вид, что она секретная, — обман.
_SALT = b"rbmate-2026"

# Пока программа бесплатна целиком. Флаг один и лежит здесь, а не размазан по
# экранам: выключать такое в пяти местах — верный способ однажды включить обратно
# только четыре.
#
# Что он делает: любая возможность разрешена независимо от ключа. Сами тарифы,
# выдача ключей и проверка никуда не делись и работают — их просто никто не
# спрашивает. Вернуть платное = поставить False.
EVERYTHING_FREE = True

FREE = "free"
LITE = "lite"
PRO = "pro"

# Порядок тарифов: старший включает всё, что есть в младшем.
ORDER = {FREE: 0, LITE: 1, PRO: 2}
# Буква в ключе, по которой видно тариф.
LETTERS = {LITE: "L", PRO: "P"}
BY_LETTER = {letter: tier for tier, letter in LETTERS.items()}

KEY_PATTERN = re.compile(r"^RBM-([LP])([A-Z0-9]{3})-([A-Z0-9]{4})-([A-Z0-9]{4})$")


@dataclass(frozen=True)
class Plan:
    """Тариф: сколько стоит и что даёт."""

    name: str
    title: str
    price_usd: float
    tagline: str


PLANS: tuple[Plan, ...] = (
    Plan(FREE, "Бесплатно", 0.0,
         "Всё, чтобы научиться сводить. Без ограничения по времени."),
    Plan(LITE, "Lite", 3.0,
         "Когда уже играешь сеты и хочешь разбирать свои ошибки."),
    Plan(PRO, "Pro", 10.0,
         "Тяжёлые вычисления и работа с большой коллекцией."),
)

PLAN_BY_NAME = {plan.name: plan for plan in PLANS}


@dataclass(frozen=True)
class Feature:
    """Возможность и тариф, с которого она открывается."""

    name: str
    title: str
    tier: str
    why: str


FEATURES: tuple[Feature, ...] = (
    # --- бесплатно ------------------------------------------------------
    Feature("next", "Подбор следующего трека", FREE,
            "Главное, ради чего программа есть. Платным быть не может."),
    Feature("plan", "План перехода: времена обеих дек", FREE,
            "Это и есть ответ на вопрос «когда и как свести»."),
    Feature("live", "Живой режим: отсчёт и волна двух дек", FREE,
            "Учиться сводить без него нельзя."),
    Feature("library", "Библиотека, карточка трека, советы", FREE,
            "Просмотр своей же коллекции платным быть не должен."),
    Feature("collection", "Чтение коллекции из rekordbox или из папки", FREE,
            "Без этого не работает вообще ничего."),
    Feature("folders", "Подбор из выбранных папок", FREE,
            "Уже работало бесплатно. Забирать то, чем человек пользовался, нельзя."),
    # --- Lite -----------------------------------------------------------
    Feature("sessions", "Запись сессий и разбор ошибок", LITE,
            "Нужен тому, кто уже играет сеты: что разъехалось и что тренировать."),
    Feature("export", "Выгрузка меток обратно в rekordbox", LITE,
            "Экономит вечер расстановки меток руками."),
    # --- Pro ------------------------------------------------------------
    Feature("vocals", "Разметка вокала разделением на стемы", PRO,
            "Самое тяжёлое по вычислениям и заметнее всего улучшает подсказки."),
    Feature("playlist_export", "Выгрузка плейлиста сыгранной сессии", PRO,
            "Сет одним движением возвращается в rekordbox в том же порядке."),
    Feature("early", "Ранний доступ к новым возможностям", PRO,
            "Новое приезжает сначала сюда."),
)

FEATURE_BY_NAME = {feature.name: feature for feature in FEATURES}


def features_of(tier: str) -> list[Feature]:
    """Что открывает именно этот тариф, без того, что уже было в младшем."""
    return [f for f in FEATURES if f.tier == tier]


def make_key(owner: str, tier: str = PRO) -> str:
    """Ключ по имени владельца и тарифу. Этим же выдаются ключи покупателям."""
    if tier not in LETTERS:
        raise ValueError(f"платного тарифа {tier!r} нет")
    digest = hmac.new(
        _SALT, f"{tier}:{owner}".encode(), hashlib.sha256
    ).hexdigest().upper()
    body = re.sub(r"[^A-Z0-9]", "", digest)[:11]
    return f"RBM-{LETTERS[tier]}{body[0:3]}-{body[3:7]}-{body[7:11]}"


def tier_of_key(key: str) -> str:
    """Какой тариф зашит в ключе. Неразборчивый ключ — бесплатный."""
    match = KEY_PATTERN.match((key or "").strip().upper())
    if not match:
        return FREE
    return BY_LETTER.get(match.group(1), FREE)


def key_looks_right(key: str) -> bool:
    return bool(KEY_PATTERN.match((key or "").strip().upper()))


@dataclass
class Licence:
    """Что сейчас разрешено."""

    key: str = ""
    tier: str = FREE
    valid: bool = False
    owner: str = ""

    @property
    def paid(self) -> bool:
        return self.valid and ORDER.get(self.tier, 0) > 0

    @property
    def plan(self) -> Plan:
        return PLAN_BY_NAME[self.tier if self.paid else FREE]

    def allows(self, feature: str) -> bool:
        if EVERYTHING_FREE:
            return True
        needed = FEATURE_BY_NAME.get(feature)
        if needed is None:
            # Неизвестное имя — не повод запирать: скорее опечатка в коде, чем
            # платная возможность, и падать из-за неё посреди сета не годится.
            logger.warning("Спрашивают про неизвестную возможность: %s", feature)
            return True
        have = ORDER.get(self.tier, 0) if self.valid else 0
        return have >= ORDER[needed.tier]

    def locked(self) -> list[Feature]:
        if EVERYTHING_FREE:
            return []
        return [f for f in FEATURES if not self.allows(f.name)]

    def upgrade_to(self, feature: str) -> Plan | None:
        """Какой тариф нужен, чтобы это открылось."""
        needed = FEATURE_BY_NAME.get(feature)
        if needed is None or self.allows(feature):
            return None
        return PLAN_BY_NAME[needed.tier]


def check(key: str, owner: str = "") -> Licence:
    """Проверяет ключ. Пустой ключ — это не ошибка, а бесплатный тариф."""
    key = (key or "").strip().upper()
    if not key:
        return Licence()
    if not key_looks_right(key):
        return Licence(key=key, tier=FREE, valid=False, owner=owner)

    tier = tier_of_key(key)
    # Ключ верен, если он получается из имени владельца. Имя пустое — сверять не
    # с чем, и такой ключ принимается по формату: иначе выдача ключей знакомым
    # потребовала бы хранить список.
    if owner:
        return Licence(key=key, tier=tier, valid=make_key(owner, tier) == key, owner=owner)
    return Licence(key=key, tier=tier, valid=True, owner=owner)
