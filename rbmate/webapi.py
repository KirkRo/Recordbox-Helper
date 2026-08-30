"""Данные для веб-интерфейса: библиотека, карточка трека, сессии, настройки.

Отдельно от `web`, потому что здесь чистая работа с данными, а там — сервер и
страница. Так это можно проверять тестами, не поднимая сервер.

Каждый запрос открывает своё соединение с кэшем. Сервер многопоточный, а sqlite не
разрешает делить соединение между потоками; открытие стоит микросекунды, так что
проще открывать заново, чем городить блокировки.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any

from . import __version__
from . import config as config_module
from .analysis import STANDARD_MIX_BARS, MixPlan, TrackAnalysis, bars_ru, plan_mix
from .assistant import format_clock
from .cache import Cache
from .coach import DRILLS, analyse_session, drill_for
from .config import Config
from .jobs import JobRunner
from .licence import FEATURES
from .scoring import VOCAL_CLASH, Track, rank_candidates

logger = logging.getLogger(__name__)

PAGE_SIZE = 60
# С какой доли низа считать, что он плотный. То же значение, по которому план
# сведения решает, что низы конфликтуют.
BASS_HEAVY = 0.45
# Обложки rekordbox — жатые jpeg под сотню килобайт. Что-то заметно большее это уже
# не обложка, и грузить его в страницу незачем.
MAX_ART_BYTES = 4 * 1024 * 1024


def plan_timing(plan: MixPlan | None) -> dict[str, Any] | None:
    """Четыре времени перехода: два по уходящей деке, два по входящей.

    Держим их врозь и подписанными, потому что путать деки — самая обидная ошибка:
    «начинай на 2:52» относится к тому, что играет, а «ставь с 0:00» — к новому.
    """
    if plan is None:
        return None
    return {
        "start": plan.start_label,
        "start_sec": round(plan.start_sec, 2),
        "end": plan.end_label,
        "end_sec": round(plan.end_sec, 2),
        "cue": plan.cue_label,
        "cue_sec": round(plan.cue_sec, 2),
        "cue_from_start": plan.cue_from_start,
        "cue_end": plan.cue_end_label,
        "next_out": plan.next_mix_out_label if plan.next_mix_out_sec is not None else None,
        "overlap_sec": round(plan.overlap_sec),
        "bars": plan.overlap_bars,
    }


def current_licence(config: Config) -> Any:
    """Состояние лицензии. Импорт внутри — чтобы проверку можно было подменить.

    Проверка живёт в одном месте, `licence.check`, и вызывается по имени модуля.
    Если связать имя при импорте модуля, подменить её в тестах станет нельзя, и
    каждый тест платной части пришлось бы обвешивать ключом.
    """
    from .licence import check

    return check(config.licence_key, config.licence_owner)


def human_size(size: int) -> str:
    """Размер словами: «13 МБ» понятнее, чем 13631488."""
    if size <= 0:
        return "—"
    for unit, step in (("ГБ", 1024**3), ("МБ", 1024**2), ("КБ", 1024)):
        if size >= step:
            return f"{size / step:.1f} {unit}".replace(".0 ", " ")
    return f"{size} Б"


def read_document(name: str) -> str:
    """Текст документа, лежащего рядом с программой.

    В собранном приложении файлы лежат рядом с исполняемым, в исходниках — в
    папке «Документы». Ищем во всех местах: документы должны открываться всегда,
    иначе они существуют только на бумаге.
    """
    project = Path(__file__).resolve().parent.parent
    roots = [project / "Документы", project]
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        roots.insert(0, Path(bundled))
    for root in roots:
        path = root / name
        if path.is_file():
            return path.read_text(encoding="utf-8")
    logger.warning("Документ %s не найден, искал в %s", name, roots)
    return (
        f"# {name}\n\nФайл не найден рядом с программой. Это ошибка сборки: "
        "текст должен приезжать вместе с приложением."
    )


def read_privacy() -> str:
    return read_document("ПОЛИТИКА.md")


def latest_release() -> Any:
    from .changelog import latest

    return latest()


def session_verdict(score: float, counts: dict[str, int], transitions: int) -> str:
    """Одна фраза про весь сет: что это было и куда смотреть.

    Балл сам по себе ничего не говорит новичку. «0.42» — это плохо или нормально
    для второго раза в жизни? Поэтому рядом словами.
    """
    if not transitions:
        return "Переходов в записи нет — разбирать пока нечего."
    worst = max(counts.items(), key=lambda kv: kv[1])[0] if counts else ""
    name = DRILLS.get(worst, ("", ""))[0].lower()
    if score >= 0.8:
        base = "Сет собран чисто, переходы держатся."
    elif score >= 0.55:
        base = "В целом ровно, но есть что подтянуть."
    elif score >= 0.3:
        base = "Переходы пока рассыпаются — это нормально, это и тренируют."
    else:
        base = "Сведения почти не получилось: пока переходы держатся на удаче."
    return f"{base} Чаще всего мешало одно: {name}." if name else base


def mixing_tips(track: Track, analysis: TrackAnalysis | None) -> list[str]:
    """Советы по одному треку: что учесть, когда будешь его сводить.

    Всё выведено из того, что мы про трек знаем, а не придумано: длина интро и
    аутро, плотность низа на краях, наличие вокала, тональность и темп. Ничего
    общего вроде «следи за уровнями» здесь нет — такой совет не про этот трек.
    """
    tips: list[str] = []
    camelot = track.camelot
    if camelot is not None:
        friends = [camelot, camelot.shift(1), camelot.shift(-1), camelot.flip()]
        tips.append(
            "Без спора по тональности сводится с "
            + ", ".join(str(k) for k in friends)
            + f". Скачок на {camelot.shift(7)} поднимет энергию."
        )
    if track.bpm:
        # Питч-фейдер FLX4 ходит на ±6%, но выше трёх процентов уже слышно.
        tips.append(
            f"Питч почти не трогая, подойдут треки {track.bpm * 0.97:.0f}–"
            f"{track.bpm * 1.03:.0f} BPM. Крайний предел фейдера — "
            f"{track.bpm * 0.94:.0f}–{track.bpm * 1.06:.0f}."
        )

    if analysis is None:
        tips.append("Структура не разобрана: выполни «Прочитать мою коллекцию».")
        return tips

    intro = analysis.intro_bars
    if intro >= 16:
        tips.append(
            f"Интро {bars_ru(intro)} — разгона много, можно накладывать целую фразу "
            "и уводить фейдер не спеша."
        )
    elif intro >= 8:
        tips.append(f"Интро {bars_ru(intro)} — на восьмёрку хватит, но тянуть нечего.")
    else:
        tips.append(
            f"Интро всего {bars_ru(intro)} — плавно не войти. Вводи через эффект "
            "или с паузы, длинное наложение здесь не получится."
        )

    if analysis.intro_bass(STANDARD_MIX_BARS) >= BASS_HEAVY:
        tips.append(
            "Низ у трека вступает сразу, с первых тактов. Как заведёшь его — "
            "убирай низ на уходящей деке, иначе бочка на бочку."
        )
    if analysis.outro_bass(STANDARD_MIX_BARS) >= BASS_HEAVY:
        tips.append(
            "И в хвосте низ плотный: когда будешь выводить этот трек, низ придётся "
            "снимать с него, а не со следующего."
        )
    if analysis.vocal_curve:
        if analysis.intro_vocal(STANDARD_MIX_BARS) >= VOCAL_CLASH:
            tips.append(
                "В начале уже поёт голос — не заводи его поверх вокала уходящего."
            )
        elif analysis.outro_vocal(STANDARD_MIX_BARS) >= VOCAL_CLASH:
            tips.append("Хвост вокальный: следующий заводи инструментальным вступлением.")

    outro = analysis.outro_bars
    if outro < 8:
        tips.append(
            f"Размеченное аутро короткое, {bars_ru(outro)}. Выводить придётся раньше "
            "разметки — я это уже учёл во времени вывода."
        )
    return tips


def track_summary(
    track: Track, playlists: list[str] | None = None, art: bool = False
) -> dict[str, Any]:
    camelot = track.camelot
    return {
        "id": track.track_id,
        "title": track.title,
        "artist": track.artist,
        "label": track.label,
        "playlists": playlists or [],
        "folder": track.folder,
        "art": art,
        "bpm": round(track.bpm, 1) if track.bpm else None,
        "camelot": str(camelot) if camelot else None,
        "key": track.key_raw,
        "genre": track.genre,
        "duration": format_clock(track.duration_sec),
        "duration_sec": track.duration_sec,
        "rating": track.rating,
        "energy": round(track.energy_intro, 2) if track.energy_intro is not None else None,
        "has_vocals": track.vocal_intro is not None,
    }


def analysis_summary(analysis: TrackAnalysis | None) -> dict[str, Any] | None:
    if analysis is None:
        return None
    return {
        "grid_bpm": round(analysis.grid_bpm, 1),
        "total_bars": analysis.total_bars,
        "bar_sec": round(analysis.bar_sec, 3),
        "intro_bars": analysis.intro_bars,
        "outro_bars": analysis.outro_bars,
        "mix_out": format_clock(analysis.mix_out_sec),
        "mix_out_sec": analysis.mix_out_sec,
        # Откуда трек запускать и где у него кончается разгон.
        "cue": format_clock(analysis.first_downbeat_sec),
        "cue_sec": round(analysis.first_downbeat_sec, 2),
        "mix_in": format_clock(analysis.mix_in_sec),
        "mix_in_sec": analysis.mix_in_sec,
        "energy": [round(v, 3) for v in analysis.energy_curve],
        "bass": [round(b[0], 3) for b in analysis.band_curve],
        "vocal": [round(v, 3) for v in analysis.vocal_curve],
        "sections": [
            {
                "kind": s.kind,
                "bars": s.bars,
                "start": format_clock(s.start_sec),
                "start_sec": round(s.start_sec, 2),
                "end_sec": round(s.end_sec, 2),
            }
            for s in analysis.sections
        ],
    }


class Backend:
    """Всё, что умеет отдавать интерфейс."""

    def __init__(self, config: Config) -> None:
        self.config = config
        # Долгие работы: одна за раз, ход показывается на экране.
        self.jobs = JobRunner(config)

    def _cache(self) -> Cache:
        return Cache(self.config.cache_path)

    # --- долгие работы ---------------------------------------------------

    def job_status(self) -> dict[str, Any]:
        return self.jobs.snapshot()

    def start_job(self, name: str, folder: str = "", force: bool = False) -> dict[str, Any]:
        if name not in ("scan", "analyze", "index", "setup"):
            return {"started": False, "reason": f"неизвестная работа: {name}"}
        options: dict[str, Any] = {"force": force}
        if folder:
            options["folder"] = Path(folder)
        return self.jobs.start(name, **options)

    def set_music_folder(self, folder: str) -> dict[str, Any]:
        """Запоминает папку с музыкой как источник коллекции.

        Пустая строка возвращает чтение из rekordbox: это не «ничего не выбрано»,
        а осознанный выбор второго источника.
        """
        from .config import save_config

        if folder:
            path = Path(folder)
            if not path.is_dir():
                return {"ok": False, "error": f"Папка не найдена: {folder}"}
            self.config.music_folder = path
        else:
            self.config.music_folder = None
        save_config(self.config)
        return {
            "ok": True,
            "music_folder": str(self.config.music_folder) if self.config.music_folder else "",
        }

    def privacy(self) -> dict[str, Any]:
        """Текст политики конфиденциальности для экрана внутри приложения."""
        return {"text": read_privacy()}

    # --- лицензия и обновления ------------------------------------------

    def licence(self) -> dict[str, Any]:
        from .licence import PLANS, features_of

        state = current_licence(self.config)
        return {
            "key": state.key,
            "owner": state.owner,
            "paid": state.paid,
            "valid": state.valid,
            "tier": state.plan.name,
            "plan": {
                "name": state.plan.name,
                "title": state.plan.title,
                "price": state.plan.price_usd,
                "tagline": state.plan.tagline,
            },
            "plans": [
                {
                    "name": plan.name,
                    "title": plan.title,
                    "price": plan.price_usd,
                    "tagline": plan.tagline,
                    "current": plan.name == state.plan.name,
                    # Что даёт именно этот тариф сверх младшего.
                    "adds": [
                        {"title": f.title, "why": f.why, "open": state.allows(f.name)}
                        for f in features_of(plan.name)
                    ],
                }
                for plan in PLANS
            ],
            "features": [
                {
                    "name": f.name,
                    "title": f.title,
                    "tier": f.tier,
                    "why": f.why,
                    "open": state.allows(f.name),
                }
                for f in FEATURES
            ],
        }

    def set_licence(self, key: str, owner: str = "") -> dict[str, Any]:
        from .config import save_config
        from .licence import check as check_key

        state = check_key(key, owner)
        if key and not state.valid:
            return {
                "ok": False,
                "error": "Ключ не подошёл. Проверь, что он вида RBM-XXXX-XXXX-XXXX.",
            }
        self.config.licence_key = state.key
        self.config.licence_owner = owner
        save_config(self.config)
        return {"ok": True, **self.licence()}

    def about(self) -> dict[str, Any]:
        """Всё для экрана «О программе»: версия, история и документы."""
        from .changelog import as_dicts

        return {
            "version": __version__,
            "build": latest_release().date,
            "platform": "Windows",
            "copyright": f"© 2026 Кирк. Все права защищены. rbmate {__version__}",
            "releases": as_dicts(),
            "documents": [
                {"name": "privacy", "title": "Политика конфиденциальности"},
                {"name": "terms", "title": "Авторское право и условия использования"},
            ],
        }

    def document(self, name: str) -> dict[str, Any]:
        """Текст юридического документа по имени."""
        if name == "terms":
            return {"title": "Авторское право и условия использования",
                    "text": read_document("АВТОРСКОЕ ПРАВО.md")}
        return {"title": "Политика конфиденциальности", "text": read_privacy()}

    def updates(self, force: bool = False) -> dict[str, Any]:
        """Состояние проверки обновлений; сама проверка — только по кнопке."""
        from .updates import DEFAULT_MANIFEST, UpdateInfo
        from .updates import check as check_updates

        if not force:
            return {
                "enabled": self.config.check_updates,
                "url": self.config.update_url or DEFAULT_MANIFEST,
                **UpdateInfo().as_dict(),
            }
        if not self.config.check_updates:
            return {
                "enabled": False,
                "url": self.config.update_url or DEFAULT_MANIFEST,
                **UpdateInfo(error="проверка обновлений выключена").as_dict(),
            }
        info = check_updates(self.config.update_url or DEFAULT_MANIFEST)
        return {
            "enabled": True,
            "url": self.config.update_url or DEFAULT_MANIFEST,
            **info.as_dict(),
        }

    def set_updates(self, enabled: bool) -> dict[str, Any]:
        from .config import save_config

        self.config.check_updates = enabled
        save_config(self.config)
        return self.updates()

    # --- служебная панель ------------------------------------------------

    def service(self) -> dict[str, Any]:
        """Всё про состояние программы: что стоит, что посчитано, сколько весит.

        Это и есть «админ-панель» настольной программы. Сервера нет, учётных
        записей нет, администрировать некого — но посмотреть, всё ли на месте, и
        починить, если нет, надо уметь не выходя из окна.
        """
        checks = [self._check_deps(), self._check_rekordbox()]
        with self._cache() as cache:
            counts = cache.counts()
            analysis = cache.analysis_counts()
            sessions = len(cache.sessions())

        return {
            "version": __version__,
            "checks": checks,
            "counts": counts,
            "analysis": analysis,
            "sessions": sessions,
            "storage": self._storage(),
            "paths": {
                "config": str(config_module.config_path()),
                "cache": str(self.config.cache_path),
                "index": str(self.config.index_path),
            },
        }

    def _check_deps(self) -> dict[str, Any]:
        missing = []
        for module, why in (
            ("sqlcipher3", "чтение базы rekordbox"),
            ("numpy", "разбор звука"),
            ("sounddevice", "прослушивание входа"),
        ):
            if importlib.util.find_spec(module) is None:
                missing.append(f"{module} — {why}")
        return {
            "name": "Библиотеки",
            "ok": not missing,
            "text": "всё на месте" if not missing else "не хватает: " + ", ".join(missing),
        }

    def _check_rekordbox(self) -> dict[str, Any]:
        from .cli import rekordbox_processes

        running = rekordbox_processes()
        if self.config.music_folder:
            return {
                "name": "rekordbox",
                "ok": True,
                "text": "не нужен: музыка читается из папки",
            }
        return {
            "name": "rekordbox",
            "ok": not running,
            "text": (
                "закрыт, коллекцию читать можно"
                if not running
                else "запущен: " + ", ".join(running) + ". Закрой его перед чтением."
            ),
        }

    def _storage(self) -> list[dict[str, Any]]:
        items = [
            ("Настройки", config_module.config_path()),
            ("Кэш коллекции", self.config.cache_path),
            ("Отпечатки", self.config.index_path),
        ]
        out = []
        for title, path in items:
            size = path.stat().st_size if path.is_file() else 0
            out.append(
                {
                    "title": title,
                    "path": str(path),
                    "bytes": size,
                    "size": human_size(size),
                    "exists": path.is_file(),
                }
            )
        return out

    def forget_everything(self, confirm: str = "") -> dict[str, Any]:
        """Стирает всё, что программа о себе оставила на диске.

        Требует подтверждения словом: кнопка рядом с настройками, на которую можно
        нажать случайно, стирала бы часы разбора коллекции.
        """
        if confirm.strip().lower() != "удалить":
            return {"ok": False, "error": "нужно подтверждение словом «удалить»"}

        removed, failed = [], []
        for path in (
            self.config.cache_path,
            self.config.index_path,
            # Через модуль, а не по имени: имя, связанное при импорте,
            # переживает любую подмену, и тест стирает настоящие настройки.
            config_module.config_path(),
        ):
            if not path.exists():
                continue
            try:
                path.unlink()
                removed.append(str(path))
            except OSError as exc:
                failed.append(f"{path}: {exc}")
        logger.info("Данные удалены по запросу: %s", removed)
        return {"ok": not failed, "removed": removed, "failed": failed}

    # --- библиотека -----------------------------------------------------

    def library(
        self,
        query: str = "",
        playlist: str = "",
        bpm_min: float | None = None,
        bpm_max: float | None = None,
        camelot: str = "",
        limit: int = PAGE_SIZE,
        offset: int = 0,
    ) -> dict[str, Any]:
        with self._cache() as cache:
            tracks = cache.query(
                search=query or None,
                playlist=playlist or None,
                bpm_min=bpm_min,
                bpm_max=bpm_max,
            )
            if camelot:
                tracks = [t for t in tracks if str(t.camelot or "") == camelot]
            total = len(tracks)
            page = tracks[offset : offset + limit]
            ids = [t.track_id for t in page]
            names = cache.playlists_of(ids)
            art = cache.art_of(ids)
            return {
                "total": total,
                "offset": offset,
                "limit": limit,
                "tracks": [
                    track_summary(t, names.get(t.track_id), t.track_id in art) for t in page
                ],
            }

    def facets(self) -> dict[str, Any]:
        """Из чего вообще можно выбирать: плейлисты, тональности, диапазон темпа."""
        with self._cache() as cache:
            tracks = cache.query()
            counts = cache.counts()
            keys: dict[str, int] = {}
            bpms = []
            for track in tracks:
                if track.camelot:
                    name = str(track.camelot)
                    keys[name] = keys.get(name, 0) + 1
                if track.bpm:
                    bpms.append(track.bpm)
            return {
                "playlists": [
                    {"name": name, "count": count}
                    for _, name, count in cache.playlists()
                    if count
                ],
                "camelot": sorted(
                    ({"name": k, "count": v} for k, v in keys.items()),
                    key=lambda item: (int(item["name"][:-1]), item["name"][-1]),
                ),
                "bpm_min": round(min(bpms)) if bpms else 0,
                "bpm_max": round(max(bpms)) if bpms else 0,
                "counts": counts,
            }

    # --- папки, обложки, волна ------------------------------------------

    def folders(self) -> dict[str, Any]:
        """Папки коллекции и какие из них выбраны для подбора."""
        chosen = list(self.config.mix_folders)
        with self._cache() as cache:
            found = cache.folders()
        return {
            "chosen": chosen,
            "folders": [
                {"name": name, "count": count, "on": (not chosen) or name in chosen}
                for name, count in found
            ],
            # Пустой выбор означает «из всех папок», а не «ни из одной»: так проще
            # объяснить и невозможно случайно остаться без единого кандидата.
            "all": not chosen,
        }

    def set_folders(self, names: list[str]) -> dict[str, Any]:
        from .config import save_config

        with self._cache() as cache:
            known = {name for name, _ in cache.folders()}
        self.config.mix_folders = [name for name in names if name in known]
        save_config(self.config)
        return self.folders()

    def art(self, track_id: str) -> bytes | None:
        """Обложка трека. Читается с диска rekordbox, к нам не копируется."""
        with self._cache() as cache:
            paths = cache.art_of([track_id])
        relative = paths.get(track_id)
        if not relative:
            return None
        try:
            share = self.config.resolved_share_dir()
        except Exception:
            return None

        path = (share / relative.strip().lstrip("/\\")).resolve()
        # Путь приходит из базы, но проверить всё равно надо: отдавать наружу файлы
        # откуда угодно с диска сервер не должен ни при каких данных.
        try:
            path.relative_to(share.resolve())
        except ValueError:
            logger.warning("Обложка вне каталога share, не отдаю: %s", path)
            return None
        if not path.is_file() or path.stat().st_size > MAX_ART_BYTES:
            return None
        return path.read_bytes()

    def wave(self, track_id: str) -> bytes | None:
        """Упакованная волна трека. Отдаётся как есть, разбирает её страница."""
        with self._cache() as cache:
            return cache.load_wave(track_id)

    # --- карточка трека -------------------------------------------------

    def track(self, track_id: str, limit: int = 8, energy: bool = False) -> dict[str, Any]:
        with self._cache() as cache:
            track = cache.get(track_id)
            if track is None:
                return {"error": "Трек не найден"}

            analysis = cache.load_analysis(track_id)
            pool = cache.query()
            ranked = rank_candidates(track, pool, energy_boost=energy, limit=limit)
            ids = [track_id] + [c.track_id for c, _ in ranked]
            names = cache.playlists_of(ids)
            art = cache.art_of(ids)

            candidates = []
            for candidate, result in ranked:
                other = cache.load_analysis(candidate.track_id)
                plan = plan_mix(analysis, other) if analysis and other else None
                timing = plan_timing(plan)
                if timing is not None and plan is not None:
                    timing["steps"] = plan.steps
                candidates.append(
                    {
                        **track_summary(
                            candidate,
                            names.get(candidate.track_id),
                            candidate.track_id in art,
                        ),
                        "score": round(result.score, 2),
                        "delta": (
                            round(result.bpm_delta_percent, 1)
                            if result.bpm_delta_percent is not None
                            else None
                        ),
                        "why": result.explanation,
                        "hint": result.mix_hint,
                        "reasons": [
                            {"name": c.name, "value": round(c.value, 2), "text": c.reason}
                            for c in result.components
                        ],
                        "plan": timing,
                    }
                )

            return {
                "track": track_summary(track, names.get(track_id), track_id in art),
                "analysis": analysis_summary(analysis),
                "tips": mixing_tips(track, analysis),
                "candidates": candidates,
            }

    # --- сессии ---------------------------------------------------------

    def sessions(self) -> list[dict[str, Any]]:
        with self._cache() as cache:
            rows = cache.sessions()
        return [
            {
                "id": row["id"],
                "started": str(row["started_at"])[:16].replace("T", " "),
                "length": format_clock(float(row.get("length_sec") or 0)),
                "tracks": row.get("tracks") or 0,
                "source": row.get("source") or "",
            }
            for row in rows
        ]

    def locked_answer(self, feature: str) -> dict[str, Any] | None:
        """Ответ вместо данных, если возможность платная и ключа нет.

        Отказ обязан объяснять, что именно закрыто и почему, а не показывать
        пустой экран: пустой экран человек читает как поломку.
        """
        state = current_licence(self.config)
        if state.allows(feature):
            return None
        found = next((f for f in FEATURES if f.name == feature), None)
        return {
            "locked": True,
            "feature": feature,
            "title": found.title if found else feature,
            "why": found.why if found else "",
            "error": "Это платная часть. Введи ключ в служебной панели.",
        }

    def session(self, session_id: int) -> dict[str, Any]:
        locked = self.locked_answer("sessions")
        if locked is not None:
            return locked
        with self._cache() as cache:
            events = cache.session_events(session_id)
            if not events:
                return {"error": f"У сессии №{session_id} нет записей"}
            tracks = {t.track_id: t for t in cache.query(include_hidden=True)}
            analyses = cache.load_all_analyses()

        report = analyse_session(session_id, events, tracks, analyses)

        def deck_card(track_id: str) -> dict[str, Any]:
            """Трек перехода с приборами: по ним видно, что именно разъехалось."""
            found = tracks.get(track_id)
            if found is None:
                return {"label": track_id, "bpm": None, "camelot": None}
            return {
                "label": found.label,
                "bpm": round(found.bpm, 1) if found.bpm else None,
                "camelot": str(found.camelot) if found.camelot else None,
                "folder": found.folder,
            }

        counts = report.issues_by_kind()
        return {
            "id": report.session_id,
            "length": format_clock(report.length_sec),
            "score": round(report.score, 2),
            "notes": report.notes,
            "played": [deck_card(deck.track_id)["label"] for deck in report.decks],
            "transitions": [
                {
                    "at": format_clock(transition.at_sec),
                    "from": deck_card(transition.from_deck.track_id)["label"],
                    "to": deck_card(transition.to_deck.track_id)["label"],
                    "deck_a": deck_card(transition.from_deck.track_id),
                    "deck_b": deck_card(transition.to_deck.track_id),
                    "score": round(transition.score, 2),
                    "severity": transition.severity,
                    "overlap": round(transition.overlap_sec),
                    "issues": [
                        {"kind": i.kind, "severity": i.severity,
                         "text": i.text, "advice": i.advice}
                        for i in transition.issues
                    ],
                    # Что здесь получилось хорошо: разбор, где одни замечания,
                    # быстро надоедает и перестаёт читаться.
                    "good": [i.text for i in transition.issues if i.severity == "ok"],
                }
                for transition in report.transitions
            ],
            "summary": counts,
            # Ошибки от частой к редкой, и к каждой — что с ней делать.
            "drills": [
                drill_for(kind, times)
                for kind, times in sorted(counts.items(), key=lambda kv: -kv[1])
            ],
            "verdict": session_verdict(report.score, counts, len(report.transitions)),
        }

    # --- настройки ------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        with self._cache() as cache:
            counts = cache.counts()
            analysis = cache.analysis_counts()
            skipped = cache.skip_reasons()
        return {
            "music_folder": str(self.config.music_folder) if self.config.music_folder else "",
            "db_path": str(self.config.db_path) if self.config.db_path else "",
            "input_device": self.config.input_device or "",
            "language": self.config.language,
            "cache_path": str(self.config.cache_path),
            "weights": self.config.weights,
            "counts": counts,
            "analysis": analysis,
            "skipped": [{"reason": r, "count": c} for r, c in skipped],
            "index": self.config.index_path.exists(),
        }

    def wizard(self) -> dict[str, Any]:
        """Три шага первого запуска и то, какие из них уже пройдены.

        Раньше это было раскидано по двум экранам: источник музыки на «Данных»,
        вход звука в «Настройках». Человек, запустивший программу впервые, не
        знает ни что такое «Данные», ни зачем ему звуковой вход, и пройти путь
        целиком у него не получалось.

        Шаги считаются по фактам, а не по тому, нажимал ли человек кнопки:
        источник выбран всегда (rekordbox по умолчанию — тоже выбор), коллекция
        готова, если есть треки для подбора, вход выбран, если он записан в
        настройках. Значит, мастер можно открыть повторно, и он покажет правду.
        """
        with self._cache() as cache:
            counts = cache.counts()
        playable = int(counts.get("playable", 0))
        devices = self.devices()
        chosen = next((d for d in devices if d["chosen"]), None)
        suggested = next((d for d in devices if d["suggested"]), None)

        return {
            "done": self.config.wizard_done,
            "source": {
                "folder": str(self.config.music_folder) if self.config.music_folder else "",
                "kind": "folder" if self.config.music_folder else "rekordbox",
            },
            "collection": {
                "playable": playable,
                "with_key": int(counts.get("with_key", 0)),
                "index": self.config.index_path.exists(),
                "ready": playable > 0,
            },
            "listening": {
                "chosen": chosen["name"] if chosen else "",
                "suggested": suggested["name"] if suggested else "",
                "ready": bool(chosen),
                "available": bool(devices),
            },
            "devices": devices,
        }

    def set_language(self, language: str) -> dict[str, Any]:
        """Запоминает язык интерфейса. Незнакомый — оставляем как было."""
        from . import i18n
        from .config import save_config

        if language not in i18n.LANGUAGES:
            return {"ok": False, "error": f"нет такого языка: {language}"}
        self.config.language = language
        save_config(self.config)
        return {"ok": True, "language": language}

    def finish_wizard(self, done: bool = True) -> dict[str, Any]:
        """Запоминает, что мастер пройден, и больше сам не показывается."""
        from .config import save_config

        self.config.wizard_done = bool(done)
        save_config(self.config)
        return {"ok": True, "done": self.config.wizard_done}

    def devices(self) -> list[dict[str, Any]]:
        try:
            import sounddevice as sd
        except ImportError:
            return []
        result = []
        current = self.config.input_device
        for i, device in enumerate(sd.query_devices()):
            if device["max_input_channels"] <= 0:
                continue
            name = str(device["name"])
            lowered = name.lower()
            result.append(
                {
                    "id": i,
                    "name": name,
                    "channels": device["max_input_channels"],
                    "chosen": current is not None and current == str(i),
                    "suggested": any(
                        key in lowered
                        for key in ("микшер", "mix", "loopback", "ddj", "flx", "pioneer")
                    ),
                }
            )
        return result
