"""Конфигурация rbmate: пути, веса скоринга, правила фильтрации коллекции.

Ничего не хардкодим: любой путь можно переопределить в файле конфига или флагом.
Конфиг лежит в JSON, потому что он читается и пишется стандартной библиотекой без
потерь — а веса придётся крутить руками после первых прогонов.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .errors import DatabaseNotFoundError
from .scoring import DEFAULT_WEIGHTS

APP_NAME = "rbmate"


def user_config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def pioneer_app_dir() -> Path | None:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return None
        path = Path(appdata) / "Pioneer"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "Pioneer"
    else:
        return None
    return path if path.is_dir() else None


def autodetect_master_db() -> Path | None:
    """Находит master.db так же, как это делает сам rekordbox.

    Штатный автодетект pyrekordbox опирается на каталог установки в Program Files и
    ломается, если rekordbox поставлен на другой диск. Поэтому идём напрямую в
    options.json агента: там лежит путь, которым пользуется само приложение.
    """
    pioneer = pioneer_app_dir()
    if pioneer is None:
        return None

    options = pioneer / "rekordboxAgent" / "storage" / "options.json"
    if options.is_file():
        try:
            data = json.loads(options.read_text(encoding="utf-8"))
            for key, value in data.get("options", []):
                if key == "db-path" and value:
                    path = Path(value)
                    if path.is_file():
                        return path
        except (OSError, ValueError, TypeError):
            pass

    for candidate in (pioneer / "rekordbox" / "master.db", pioneer / "rekordbox6" / "master.db"):
        if candidate.is_file():
            return candidate
    return None


@dataclass
class Filters:
    """Что считать треком, который можно поставить в сет.

    В коллекции rekordbox вперемешку лежат настоящие треки, заводские лупы для
    сэмплера и демки Pioneer. Новичку они в подборе не нужны, но из кэша мы их не
    выбрасываем: `doctor` должен уметь сказать, сколько и чего скрыто.
    """

    min_duration_sec: int = 60
    require_analysed: bool = True
    require_bpm: bool = True
    exclude_path_parts: list[str] = field(
        default_factory=lambda: ["/Sampler/", "/Demo Tracks/", "/PioneerDJ/"]
    )


@dataclass
class Config:
    db_path: Path | None = None
    cache_path: Path = field(default_factory=lambda: user_data_dir() / "cache.db")
    # Индекс отпечатков лежит отдельным файлом, а не в кэше: это массивы numpy,
    # которым формат npz подходит куда лучше таблиц sqlite.
    index_path: Path = field(default_factory=lambda: user_data_dir() / "fingerprints.npz")
    xml_path: Path | None = None
    # Каталог с файлами анализа rekordbox. По умолчанию лежит рядом с базой.
    share_dir: Path | None = None
    # Какой вход слушать. Запоминается один раз, чтобы не выбирать при каждом запуске.
    input_device: str | None = None
    # Папка с музыкой. Если задана, коллекция читается из неё, а не из rekordbox.
    music_folder: Path | None = None
    # Из каких папок брать кандидатов на сведение. Пустой список — из всех.
    # Диджей играет сет из одной-двух стопок, и подсовывать ему хип-хоп посреди
    # афро-хауса бессмысленно, даже если темп совпал.
    mix_folders: list[str] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    filters: Filters = field(default_factory=Filters)
    # Насколько сильно режим --energy тянет подбор в сторону роста темпа.
    energy_bpm_bonus: float = 0.10
    energy_key_bonus: float = 0.30

    # Ключ и имя владельца. Пустой ключ — бесплатная версия, это не ошибка.
    licence_key: str = ""
    licence_owner: str = ""
    # Проверка обновлений выключена, пока её не включили. Это единственное место,
    # где программа выходит в сеть, и включать его молча нельзя.
    check_updates: bool = False
    # Пусто означает адрес по умолчанию из `updates`. Отдельное поле нужно, чтобы
    # можно было указать свой сервер или подставить файл в тестах.
    update_url: str = ""
    # Язык интерфейса: "ru" или "en". Хранится здесь, а не в браузере: окно
    # приложения и планшет должны показывать одно и то же.
    language: str = "ru"
    # Прошёл ли человек мастер первого запуска. Отдельный флаг, а не «пусто ли в
    # коллекции»: пустая коллекция бывает и осознанной, а показывать мастер
    # каждый раз, пока не прочитана музыка, — навязчиво.
    wizard_done: bool = False

    def resolved_db_path(self) -> Path:
        path = self.db_path or autodetect_master_db()
        if path is None:
            raise DatabaseNotFoundError(
                "Не нашёл master.db rekordbox.",
                "Укажи путь явно: rbmate --db \"C:\\путь\\к\\master.db\" doctor, "
                "или пропиши db_path в конфиге. Путь можно подсмотреть в rekordbox: "
                "Preferences, Advanced, Database.",
            )
        return path

    def resolved_share_dir(self) -> Path:
        """Каталог share с файлами анализа.

        Явная настройка важнее автоопределения: у пользователя база может лежать не
        там, где её ищет rekordbox по умолчанию.
        """
        if self.share_dir is not None:
            return self.share_dir
        return self.resolved_db_path().parent / "share"

    def to_dict(self) -> dict[str, Any]:
        return {
            "db_path": str(self.db_path) if self.db_path else None,
            "cache_path": str(self.cache_path),
            "index_path": str(self.index_path),
            "xml_path": str(self.xml_path) if self.xml_path else None,
            "share_dir": str(self.share_dir) if self.share_dir else None,
            "input_device": self.input_device,
            "music_folder": str(self.music_folder) if self.music_folder else None,
            "mix_folders": self.mix_folders,
            "weights": self.weights,
            "filters": {
                "min_duration_sec": self.filters.min_duration_sec,
                "require_analysed": self.filters.require_analysed,
                "require_bpm": self.filters.require_bpm,
                "exclude_path_parts": self.filters.exclude_path_parts,
            },
            "energy_bpm_bonus": self.energy_bpm_bonus,
            "energy_key_bonus": self.energy_key_bonus,
            "language": self.language,
            "wizard_done": self.wizard_done,
            "licence_key": self.licence_key,
            "licence_owner": self.licence_owner,
            "check_updates": self.check_updates,
            "update_url": self.update_url,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        filters_data = data.get("filters") or {}
        defaults = Filters()
        filters = Filters(
            min_duration_sec=int(filters_data.get("min_duration_sec", defaults.min_duration_sec)),
            require_analysed=bool(filters_data.get("require_analysed", defaults.require_analysed)),
            require_bpm=bool(filters_data.get("require_bpm", defaults.require_bpm)),
            exclude_path_parts=list(
                filters_data.get("exclude_path_parts", defaults.exclude_path_parts)
            ),
        )
        weights = dict(DEFAULT_WEIGHTS)
        weights.update({k: float(v) for k, v in (data.get("weights") or {}).items()})

        cache = data.get("cache_path")
        index = data.get("index_path")
        return cls(
            db_path=Path(data["db_path"]) if data.get("db_path") else None,
            cache_path=Path(cache) if cache else user_data_dir() / "cache.db",
            index_path=Path(index) if index else user_data_dir() / "fingerprints.npz",
            xml_path=Path(data["xml_path"]) if data.get("xml_path") else None,
            share_dir=Path(data["share_dir"]) if data.get("share_dir") else None,
            input_device=data.get("input_device") or None,
            music_folder=Path(data["music_folder"]) if data.get("music_folder") else None,
            mix_folders=[str(name) for name in (data.get("mix_folders") or [])],
            weights=weights,
            filters=filters,
            energy_bpm_bonus=float(data.get("energy_bpm_bonus", 0.10)),
            energy_key_bonus=float(data.get("energy_key_bonus", 0.30)),
            language=str(data.get("language") or "ru"),
            wizard_done=bool(data.get("wizard_done", False)),
            licence_key=str(data.get("licence_key") or ""),
            licence_owner=str(data.get("licence_owner") or ""),
            check_updates=bool(data.get("check_updates", False)),
            update_url=str(data.get("update_url") or ""),
        )


def config_path() -> Path:
    return user_config_dir() / "config.json"


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    if not path.is_file():
        return Config()
    try:
        return Config.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise DatabaseNotFoundError(
            f"Конфиг {path} повреждён: {exc}",
            "Удали файл, rbmate создаст его заново со значениями по умолчанию.",
        ) from exc


def save_config(config: Config, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def apply_overrides(config: Config, db: Path | None = None, cache: Path | None = None) -> Config:
    """Флаги командной строки перекрывают конфиг, но не пишутся в него."""
    changes: dict[str, Any] = {}
    if db is not None:
        changes["db_path"] = db
    if cache is not None:
        changes["cache_path"] = cache
    return replace(config, **changes) if changes else config
