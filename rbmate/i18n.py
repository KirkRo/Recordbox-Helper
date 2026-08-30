"""Два языка интерфейса программы: русский и английский.

Как это устроено и почему именно так.

Весь интерфейс живёт одной большой строкой в `web.py`: разметка, стили и скрипт
вместе. Русский текст вписан прямо в неё. Вынести каждую надпись в словарь и
проставить по коду вызовы — работа на несколько дней, и она сломала бы половину
из восьмисот тестов, которые сверяют строки буквально.

Поэтому перевод устроен иначе: **готовая страница переводится подстановкой**.
Словарь ниже — это пары «русская надпись → английская», и они применяются к
странице целиком перед отправкой в браузер. Русский остаётся исходником, и его
по-прежнему видно в коде.

У приёма есть слабое место, и оно закрыто тестом. Стоит поправить надпись в
`web.py`, и пара перестанет находиться: перевод молча отвалится, а по-русски всё
будет как было. Поэтому `tests/test_i18n.py` проверяет, что каждая русская
надпись из словаря в странице действительно есть. Отвалилась — тест падает,
а не пользователь получает половину интерфейса на чужом языке.

Замены идут от длинных к коротким. Иначе «ключ» подменился бы внутри «ключевые
времена», и вышла бы каша.
"""

from __future__ import annotations

LANGUAGES = ("ru", "en")
DEFAULT_LANGUAGE = "ru"

# Как язык называется на самом себе: в переключателе иначе нельзя.
LANGUAGE_NAMES = {"ru": "Русский", "en": "English"}


# Русская надпись -> английская. Порядок в файле произвольный: перед применением
# пары сортируются по длине, от длинных к коротким.
#
# Пустая строка справа — не пропуск, а приём. Длинная фраза в исходнике разбита
# на несколько строк и склеивается в браузере; английский вариант целиком кладут
# в первый кусок, а остальные обнуляют. Иначе перевод пришлось бы резать по тем
# же местам, что и русский, а порядок слов в языках разный.
UI: dict[str, str] = {
    # --- меню и названия экранов ------------------------------------------
    "помощник диджея": "a DJ's second pair of ears",
    "Сейчас играет": "Now playing",
    "Сейчас": "Now",
    "Библиотека": "Library",
    "История сессий": "Session history",
    "Разбор сессии": "Session review",
    "Карточка трека": "Track",
    "Настройки": "Settings",
    "Данные и подготовка": "Data and preparation",
    "Данные": "Data",
    "Конфиденциальность": "Privacy",
    "Служебная панель": "Service panel",
    "О программе": "About",
    "Первый запуск": "First run",
    "Подписка": "Subscription",

    # --- живой экран -------------------------------------------------------
    "не запущено": "not running",
    "опознано кусков:": "chunks recognised:",
    "источник": "source",
    "слушаю:": "listening to:",
    "слушаю…": "listening...",
    "спрашиваю…": "asking...",
    "вторым слышу:": "also hearing:",
    "до сведения": "until the mix",
    "ПОРА": "GO",
    "ПАУЗА": "PAUSED",
    "уходящая дека": "outgoing deck",
    "новая дека": "incoming deck",
    "следующий:": "next up:",
    "следующий": "next up",
    "куда сводить дальше": "where to go next",
    "куда сводить": "where to mix",
    "ключевые времена": "key timings",
    "Начинай на": "Start at",
    "Новый ставь с начала": "Start the new track from the top",
    "Новый ставь с": "Start the new track at",
    "уходящий уже убран.": "the outgoing track is already out.",
    "уходящего уже не слышно": "the outgoing track is no longer audible",
    "по уходящему: включай новый на": "against the outgoing track: bring the new one in at",
    "по новому: ставь": "on the new track: cue it at",
    "уже с нового, с": "already on the new one, from",
    "Разгон кончается": "The pitch range runs out",
    "он остаётся один": "it is left alone",
    "по его экрану он остаётся один.": "on its own display it is left alone.",
    "наложения": "of overlap",
    "наложение": "overlap",
    "тактов": "bars",
    "такта": "bars",
    "такт": "bar",
    "интро": "intro",
    "аутро": "outro",
    "куплет": "verse",
    "припев": "chorus",
    "бридж": "bridge",
    "подъём": "build",
    "спад": "breakdown",
    "трек А": "track A",
    "трек Б": "track B",
    "питч:": "pitch:",
    "ключ:": "key:",
    "время:": "time:",
    "верх": "top",
    "низ": "bottom",
    "высота": "pitch",
    "громкость, тепло цвета": "loudness, warmth of colour",
    "детализация переходов": "transition detail",
    "Запустить": "Run",
    "Из rekordbox": "From rekordbox",
    "из rekordbox": "from rekordbox",
    "Сессии": "Sessions",
    "Сессия": "Session",
    "Записей пока нет.": "No recordings yet.",
    "Записанных сессий": "Recorded sessions",
    "Записи твоих сетов и разбор ошибок": "Your recorded sets and what went wrong",
    "Замечаний нет": "Nothing to flag",
    "над чем поработать": "what to work on",
    "что это был за сет": "what kind of set this was",
    "Версия": "Version",
    "Проверить сейчас": "Check now",
    "Есть новая версия:": "A new version is out:",
    "У тебя последняя версия,": "You are on the latest version,",
    "Проверять новую версию": "Check for new versions",
    "включено": "on",
    "выключено": "off",
    "включена": "on",
    "выключена": "off",
    "на диске": "on disk",
    "Удалить": "Delete",
    "Убрать": "Remove",
    "внимание": "note",
    "Платформа": "Platform",
    "Сборка": "Build",
    "проверка": "check",
    "проверки": "checks",


    # --- экран «Сейчас» ----------------------------------------------------
    "Если ничего не узнаётся": "If nothing is recognised",
    "проверь на экране «Настройки»,": "check the Settings screen for",
    "какой вход слушается, и включи музыку погромче.":
        "which input is being listened to, and turn the music up.",
    "Нет связи с программой.": "No connection to the app.",
    "нет связи с программой": "no connection to the app",
    "Закрой и открой программу заново.": "Close the app and open it again.",
    "Запусти помощника": "Start the assistant",
    "Открыть библиотеку": "Open the library",
    "советы по сведению этого трека": "how to mix this track",
    "Структура не разобрана": "Structure not analysed",
    "или ссылка осталась от старой версии.":
        "or the link is left over from an older version.",

    # --- экран «Данные» и подготовка ---------------------------------------
    "Всё, что программа знает о твоей музыке, и кнопки, чтобы это обновить":
        "Everything the app knows about your music, and the buttons to refresh it",
    "откуда брать музыку": "where the music comes from",
    "Программа разбирает файлы сама: темп, тональность, энергия.":
        "The app analyses the files itself: tempo, key, energy.",
    "Программа разберёт файлы сама: темп, тональность, энергия.":
        "The app will analyse the files itself: tempo, key, energy.",
    "уже всё посчитал": "has already done the analysis",
    "его данные точнее.": "its data is more accurate.",
    "должен быть закрыт.": "must be closed.",
    "Взять из папки": "Use this folder",
    "Выбрать папку…": "Choose a folder...",
    "Вернуть": "Switch back to",
    "Запомнить": "Remember",
    "Запомнил. Теперь нажми «Прочитать коллекцию».":
        "Saved. Now press Read my collection.",
    "Запомнил. Теперь шаг 2.": "Saved. Step 2 next.",
    "подготовка": "preparation",
    "Прочитать коллекцию": "Read my collection",
    "Прочитать": "Read",
    "Забирает список треков: названия, темп, тональность, плейлисты.":
        "Pulls the track list: titles, tempo, key, playlists.",
    "Разобрать структуру": "Analyse structure",
    "Разобрать заново": "Analyse again",
    "Фразы, интро, аутро и карта энергии. Идёт за секунды.":
        "Phrases, intro, outro and the energy map. Takes seconds.",
    "Собрать отпечатки": "Build fingerprints",
    "По ним программа узнаёт трек на слух. Пара минут на сотни треков.":
        "These let the app recognise a track by ear. Minutes for hundreds of tracks.",
    "Сделать всё сразу": "Do all of it",
    "что уже посчитано": "what has been computed",
    "треков в подборе": "tracks available",
    "Треков в подборе": "Tracks available",
    "с тональностью": "with a key",
    "со структурой": "with structure",
    "Со структурой": "With structure",
    "с разметкой голоса": "with vocal markup",
    "С разметкой голоса": "With vocal markup",
    "отпечатки": "fingerprints",
    "скрыто из подбора": "hidden from suggestions",
    "Удалено файлов:": "Files removed:",
    "Сейчас:": "Currently:",

    # --- мастер первого запуска --------------------------------------------
    "Три шага. Делаются один раз, дальше программа просто работает.":
        "Three steps. Done once, and after that the app simply works.",
    "Шаг 1. Откуда брать музыку": "Step 1. Where the music comes from",
    "Шаг 2. Подготовить коллекцию": "Step 2. Prepare the collection",
    "Шаг 3. Что слушать": "Step 3. What to listen to",
    "Прочитать треки, разобрать структуру и собрать отпечатки,":
        "Read the tracks, analyse their structure and build the fingerprints",
    "по которым программа узнаёт музыку на слух. Несколько минут на сотни треков.":
        "that let the app recognise music by ear. A few minutes for hundreds of tracks.",
    "Программа слушает то, что звучит на компьютере, и узнаёт трек.":
        "The app listens to whatever your computer plays and recognises the track.",
    "Нужен вход-петля: обычно он называется «Стерео микшер».":
        "It needs a loopback input, usually called Stereo Mix.",
    "Звёздочкой отмечено то, что похоже на петлю звука.":
        "A star marks what looks like a loopback input.",
    "Звёздочкой отмечено то, что похоже на петлю звука":
        "A star marks what looks like a loopback input",
    "обычно нужно именно оно.": "that is usually the one you want.",
    "Список входов недоступен:": "Input list unavailable:",
    "Список входов недоступен": "Input list unavailable",
    "не установлена библиотека звука.": "the audio library is not installed.",
    "Подготовить": "Prepare",
    "Обновить": "Refresh",
    "Пройдено шагов:": "Steps done:",
    "Всё готово": "All set",
    "Можно включать музыку и открывать «Сейчас».":
        "Put some music on and open the Now screen.",
    "Незаконченные шаги можно доделать позже": "Unfinished steps can wait",
    "мастер откроется из «Настроек».": "the wizard opens from Settings.",
    "Начать работу": "Get started",
    "Больше не показывать": "Do not show again",
    "нужно сделать": "to do",
    "готово": "done",

    # --- настройки ----------------------------------------------------------
    "Что программа знает о твоей музыке": "What the app knows about your music",
    "откуда музыка": "music source",
    "Сменить источник можно в меню программы,":
        "The source can be changed in the app menu,",
    "пункт «Прочитать мою коллекцию».": "under Read my collection.",
    "из каких папок подбирать": "which folders to suggest from",
    "Сейчас подбор идёт по всей коллекции. Нажми папку, чтобы сузить.":
        "Suggestions come from the whole collection. Tap a folder to narrow it.",
    "Кандидаты только из выбранного:": "Candidates only from your pick:",
    "все папки": "all folders",
    "подбор из папок": "folder picking",
    "что слушать": "what to listen to",
    "веса подбора": "matching weights",
    "Правятся в файле настроек. Признаки, под которые нет данных,":
        "Edited in the settings file. Signals with no data behind them",
    "отключаются сами, а их вес уходит остальным.":
        "switch themselves off, and their weight goes to the rest.",
    "язык интерфейса": "interface language",
    "Данные и подготовка коллекции": "Collection data and preparation",
    "Мастер первого запуска: источник, коллекция, звук":
        "First-run wizard: source, collection, sound",
    "Политика конфиденциальности": "Privacy policy",
    "Служебная панель: лицензия, обновления, данные":
        "Service panel: licence, updates, data",
    "Открыть": "Open",
    "Применить": "Apply",

    # --- общие кнопки и слова ----------------------------------------------
    "Поиск треков, исполнителей…": "Search tracks and artists...",
    "Ничего не нашлось": "Nothing found",
    "Название": "Title",
    "Длина": "Length",
    "Откуда": "From",
    "Ключ": "Key",
    "ключ": "key",
    "общая оценка": "overall score",
    "оценка": "score",
    "треков": "tracks",
    "дальше": "next",
    "назад": "back",
    "к списку": "back to the list",
    "Готово.": "Done.",
    "загружаю…": "loading...",
    "открываю…": "opening...",
    "ошибка": "error",
    "есть": "yes",
    "нет": "no",
}


# Строки, которые программа сочиняет на стороне Python и присылает в ответе.
# В странице их нет, поэтому проверяются отдельно — по исходникам пакета.
MESSAGES: dict[str, str] = {
    "ещё ничего не узнал": "nothing recognised yet",
    "слушаю, но пока ничего не узнал": "listening, nothing recognised yet",
}


def _pairs() -> list[tuple[str, str]]:
    """Пары для замены, от длинных к коротким.

    Порядок решает всё: подмени «ключ» первым, и он превратится в «key» внутри
    «ключевые времена», а та фраза уже не найдётся.
    """
    both = {**UI, **MESSAGES}
    return sorted(both.items(), key=lambda pair: len(pair[0]), reverse=True)


def translate(page: str, language: str) -> str:
    """Переводит готовую страницу. Незнакомый язык — возвращаем как есть."""
    if language == DEFAULT_LANGUAGE or language not in LANGUAGES:
        return page
    for russian, english in _pairs():
        page = page.replace(russian, english)
    return page


# Поля ответов сервера, которые можно переводить. Список закрытый, и это
# принципиально: в тех же ответах едут названия треков и имена исполнителей, а
# трек «Ключ» после перевода стал бы «key». Здесь только то, что программа
# сочинила сама.
TRANSLATABLE_FIELDS = frozenset({"notes", "hint", "text", "verdict", "error", "advice"})


def translate_payload(value: object, language: str) -> object:
    """Переводит подписи внутри ответа сервера, не трогая данные коллекции."""
    if language == DEFAULT_LANGUAGE or language not in LANGUAGES:
        return value
    return _walk(value, language, translate_this=False)


def _walk(value: object, language: str, translate_this: bool) -> object:
    if isinstance(value, str):
        return translate(value, language) if translate_this else value
    if isinstance(value, list):
        return [_walk(item, language, translate_this) for item in value]
    if isinstance(value, dict):
        return {
            key: _walk(item, language, translate_this or key in TRANSLATABLE_FIELDS)
            for key, item in value.items()
        }
    return value


def missing_from(page: str) -> list[str]:
    """Надписи из словаря, которых в странице больше нет.

    Ровно то место, где приём ломается молча: текст в `web.py` поправили, пара
    перестала находиться, и по-английски осталась русская надпись. Тест зовёт
    эту функцию и падает, если список непустой.
    """
    return [russian for russian in UI if russian not in page]
