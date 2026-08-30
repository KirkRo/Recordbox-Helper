"""Веб-интерфейс на localhost.

Сервер из стандартной библиотеки, без веб-фреймворков и без async — задача
синхронная и небольшая. Страница одна, внутри пять экранов и переходы по якорю в
адресе. Никаких внешних скриптов и шрифтов: за пультом интернета может не быть.

Слушаем localhost. Наружу отдавать нечего, а открывать порт в сеть без нужды не
стоит — для телефона это включается отдельно флагом.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.parse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .assistant import Advice, Assistant, format_clock
from .listen import ListenerState
from .webapi import Backend, plan_timing

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
# Слушать всеми адресами, чтобы страницу было видно с телефона или планшета.
ANY_HOST = "0.0.0.0"  # noqa: S104 — включается только по явному выбору
DEFAULT_PORT = 8733


def local_addresses() -> list[str]:
    """Адреса этого компьютера в домашней сети — то, что набирают на планшете.

    В сеть при этом не ходим. `connect` у датаграммного сокета ничего не посылает,
    он только спрашивает у системы, через какой адрес пошёл бы пакет — так
    находится тот единственный адрес, который нужен. Если маршрута нет, спрашиваем
    у системы список её адресов и отсеиваем то, что снаружи не откроется.
    """
    found: list[str] = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # адрес из диапазона для примеров, RFC 5737
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()

    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass

    good: list[str] = []
    for address in found:
        # 127.* — только этот компьютер, 169.254.* — сеть не поднялась.
        if address.startswith(("127.", "169.254.")) or address in good:
            continue
        good.append(address)
    return good


@dataclass
class SharedState:
    """Состояние живого режима: цикл распознавания кладёт, сервер читает."""

    advice: Advice | None = None
    listener: ListenerState | None = None
    error: str = ""
    # Ассистент, который считает советы. Нужен, чтобы сменить папки подбора прямо
    # посреди сета: иначе выбор применился бы только после перезапуска.
    assistant: Assistant | None = None

    def __post_init__(self) -> None:
        self._lock = threading.Lock()

    def update(self, advice: Advice, listener: ListenerState) -> None:
        with self._lock:
            self.advice = advice
            self.listener = listener

    def snapshot(self) -> dict[str, Any]:
        """Состояние на сейчас, а не на момент последнего опознания.

        Опознание идёт раз в несколько секунд, и если отдавать сохранённый совет
        как есть, обратный отсчёт замирает, а потом прыгает через несколько секунд
        разом. Досчитываем его до текущего момента.
        """
        with self._lock:
            advice = self.advice
            listener = self.listener
            error = self.error
        if advice is not None:
            advice = advice.at_time(time.monotonic())
        return build_payload(advice, listener, error)


def build_payload(
    advice: Advice | None, listener: ListenerState | None, error: str = ""
) -> dict[str, Any]:
    """Собирает то, что уходит на экран живого режима. Чистая функция."""
    payload: dict[str, Any] = {
        "listening": listener is not None,
        "source": listener.source_name if listener else "",
        "attempts": listener.attempts if listener else 0,
        "recognized": listener.recognized if listener else 0,
        "error": error,
        "playing": None,
        "candidates": [],
    }
    if advice is None or advice.playing is None:
        payload["notes"] = advice.notes if advice else ["ещё ничего не узнал"]
        return payload

    payload["playing"] = {
        "id": advice.playing.track_id,
        "label": advice.playing.label,
        "bpm": round(advice.deck_bpm, 1) if advice.deck_bpm else None,
        "original_bpm": advice.playing.bpm,
        "camelot": str(advice.playing.camelot) if advice.playing.camelot else None,
        "position": format_clock(advice.position_sec),
        "position_sec": round(advice.position_sec, 2),
        "remaining": format_clock(advice.remaining_sec),
        "remaining_sec": advice.remaining_sec,
        "tempo_shift": round(advice.tempo_shift, 1),
        "playlists": advice.playlists,
        "folder": advice.playing.folder,
        "rate": round(advice.playback_rate, 4),
        "bar_sec": round(advice.bar_sec, 4) if advice.bar_sec else None,
        "first_downbeat": round(advice.first_downbeat_sec, 3),
        "duration_sec": advice.playing.duration_sec,
    }
    payload["also_playing"] = advice.also_playing.label if advice.also_playing else None
    payload["mix"] = {
        "at": format_clock(advice.mix_at_sec),
        "at_sec": advice.mix_at_sec,
        "end": format_clock(advice.mix_end_sec),
        "end_sec": advice.mix_end_sec,
        "in": format_clock(advice.seconds_to_mix),
        "in_sec": advice.seconds_to_mix,
        "urgency": advice.urgency,
    }
    payload["paused"] = advice.paused
    payload["pause_note"] = advice.pause_note
    payload["notes"] = advice.notes
    payload["candidates"] = [
        {
            "id": c.track.track_id,
            "label": c.track.label,
            "score": round(c.result.score, 2),
            "bpm": c.track.bpm,
            "camelot": str(c.track.camelot) if c.track.camelot else None,
            "why": c.result.explanation,
            "hint": c.result.mix_hint,
            "playlists": c.playlists,
            "folder": c.track.folder,
            "duration_sec": c.track.duration_sec,
            "overlap_bars": c.plan.overlap_bars if c.plan else None,
            "steps": c.plan.steps if c.plan else [],
            "timing": plan_timing(c.plan),
        }
        for c in advice.candidates
    ]
    return payload


PLANS_ROUTE = "plans:viewPlans, "

PLANS_BUTTON = """    <button data-go="plans"><svg viewBox="0 0 24 24">
      <rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/>
      <path d="M6 9.5v5M18 9.5v5"/></svg><span class="txt">Подписка</span></button>
"""

PAGE = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>rbmate</title>
<style>
/* Оформление по макету Stitch, перенесённое на свои стили. Tailwind с чужого
   сервера и шрифты Google из макета выброшены: за пультом может не быть
   интернета, и страница обязана открыться сама по себе. Шрифты подобраны из
   системных так, чтобы рисунок остался прежним — гротеск для заголовков,
   моноширинный для всех чисел. */
:root{
  /* Ярусы одного тона, а не разные серые. Основа угольно-бирюзовая, каждый
     следующий ярус — та же краска, только светлее. Серый рядом с бирюзовым
     читается как грязь, поэтому его здесь нет вовсе. */
  --well:#090f0f;
  --ground:#0e1414; --surface:#171d1d; --raised:#1b2121; --high:#252b2b;
  --line:#3d4947; --line-soft:#252b2b;
  --ink:#dee4e3; --muted:#bcc9c6; --dim:#879390;

  /* Бирюзовый — цвет самой программы: им отмечено то, что делаешь дальше. */
  --brand:#69d9ca; --brand-deep:#049487; --on-brand:#003732;
  /* Зелёный — оценки и тональности. Жёлтый — времена. Красный — «пора». */
  --go:#6bdc9b; --warn:#eac24b; --stop:#ffb4ab; --cool:#a2c9ff;

  --pad:16px; --nav:240px;
  /* Углы почти прямые: в макете 2 пикселя, и это заметно меняет характер. */
  --r:3px; --r-lg:6px;

  --font:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  /* Гротеск для крупного текста: чуть у́же и жёстче обычного. */
  --font-head:"Segoe UI Variable Display","Segoe UI Semibold",system-ui,sans-serif;
  /* Моноширинный несёт весь смысл чисел: колонки цифр не должны плясать. */
  --mono:"Cascadia Mono",Consolas,"DejaVu Sans Mono","Courier New",monospace;
  color-scheme:dark;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{
  background:var(--ground); color:var(--ink);
  font:15px/1.5 var(--font);
  -webkit-font-smoothing:antialiased;
}
button{font:inherit;color:inherit;background:none;border:none;cursor:pointer}
input,select{font:inherit;color:inherit}
a{color:var(--brand)}
svg{display:block;width:20px;height:20px;fill:none;stroke:currentColor;
    stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}

/* --- каркас --- */
.shell{display:flex;min-height:100%}
nav{
  width:var(--nav);flex:0 0 var(--nav);background:var(--surface);
  border-right:1px solid var(--line);padding:24px 0;
  display:flex;flex-direction:column;gap:6px;position:sticky;top:0;height:100vh;
}
.brand{padding:0 24px 28px}
.brand .name{
  font:700 24px/1.1 var(--font-head);color:var(--brand);
  letter-spacing:-.02em;display:flex;align-items:center;gap:9px;
}
.brand .sub{
  color:var(--dim);font-size:11px;letter-spacing:.14em;text-transform:uppercase;
  margin-top:5px;
}
.brand .dot{width:8px;height:8px;border-radius:50%;background:var(--line);flex:0 0 8px}
.brand .dot.on{background:var(--brand);box-shadow:0 0 0 4px rgba(78,205,196,.16)}
nav button{
  text-align:left;padding:12px 16px;margin:0 12px;border-radius:var(--r-lg);
  color:var(--muted);display:flex;align-items:center;gap:14px;
  transition:background .15s,color .15s;
}
nav button:hover{background:var(--raised);color:var(--ink)}
nav button.active{background:var(--brand-deep);color:#eafffb;font-weight:600}
nav button.active svg{stroke:#eafffb}
nav .spacer{flex:1}
nav .foot{padding:12px 24px;color:var(--dim);font-size:12px;line-height:1.4}

main{flex:1;min-width:0;max-width:1320px}
.bar{
  height:64px;border-bottom:1px solid var(--line);display:flex;
  align-items:center;justify-content:space-between;padding:0 var(--pad);
  position:sticky;top:0;background:var(--ground);z-index:5;
}
.bar .where{
  font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--dim);
}
.offline{
  display:flex;align-items:center;gap:8px;color:var(--stop);font-size:13px;
}
.offline svg{width:17px;height:17px}
/* Пока связи нет, цифры приглушены: они устарели и верить им нельзя. */
body.stale .count,body.stale .readout,body.stale /* Сетка отсчётов в окне волны. Единственное, что можно назвать украшением, и
   единственное, что связывает экран с миллиметровкой прибора. */
.decks{
  background-image:
    linear-gradient(to right,rgba(4,148,135,.08) 1px,transparent 1px),
    linear-gradient(to bottom,rgba(4,148,135,.05) 1px,transparent 1px);
  background-size:32px 100%,100% 28px;
}
.decks{opacity:.45}
.page{padding:20px var(--pad) 40px}
h1{font:600 24px/1.3 var(--font-head);margin:0 0 2px;letter-spacing:-.01em}
.sub{color:var(--muted);font-size:13px;margin:0 0 18px}

/* --- карточки: острые углы, тонкая рамка --- */
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:16px}
.card+.card{margin-top:16px}
.card.accent{position:relative;overflow:hidden;padding-left:20px}
.card.accent::before{
  content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--brand-deep);
}
/* Подпись прибора: моноширинная, капсом, с широким трекингом. Так подписывают
   гнёзда и ручки на железе, и так же читается подпись над блоком здесь. */
.label{
  font-family:var(--mono);
  font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);
  margin-bottom:10px;
}
.muted{color:var(--muted)}
.dimmed{color:var(--dim)}
.num{font-family:var(--mono);font-variant-numeric:tabular-nums}

/* --- живой экран --- */
.live{display:grid;grid-template-columns:7fr 5fr;gap:16px;align-items:start}
.live>section{min-width:0}
.now-title{font:600 30px/1.15 var(--font-head);letter-spacing:-.02em;margin-top:6px}
/* Строка приборов под названием: подпись тусклая, значение яркое. */
.readout{
  display:flex;flex-wrap:wrap;gap:6px 26px;margin-top:14px;padding-top:14px;
  border-top:1px solid var(--line-soft);
  font-family:var(--mono);font-size:14px;letter-spacing:.05em;
}
.readout i{color:var(--dim);font-style:normal;margin-right:7px}
.readout .t{color:var(--warn)} .readout .k{color:var(--go)}

.count{
  font:800 72px/1 var(--font-head);letter-spacing:-.04em;
  font-variant-numeric:tabular-nums;text-align:center;
}
.count.calm{color:var(--brand)} .count.soon{color:var(--warn)} .count.now{color:var(--stop)}
/* Пауза: цифры не тикают, и это должно быть видно, а не догадываться. */
.count.paused{color:var(--dim);font-size:44px;letter-spacing:.06em}
body.paused .decks,body.paused .readout{opacity:.5}
.count-wrap{padding:26px 16px;text-align:center}
.count-wrap .label{margin:10px 0 0}
.meta{color:var(--muted);font-size:13px;margin-top:6px}

/* Две карточки перехода: у уходящей серая полоса сверху, у новой бирюзовая. */
.decks-say{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:16px}
.decks-say .card{position:relative;padding-top:18px;margin:0}
.decks-say .card::before{content:"";position:absolute;left:0;right:0;top:0;height:3px;background:var(--line)}
.decks-say .card.next::before{background:var(--brand-deep)}
.decks-say .card.next .label{color:var(--brand)}

/* --- список треков --- */
.rows{display:flex;flex-direction:column}
.row{
  display:grid;grid-template-columns:1fr 66px 46px 58px;gap:12px;align-items:center;
  padding:12px;border-top:1px solid var(--line-soft);text-align:left;width:100%;
  transition:background .12s;
}
.row:first-child{border-top:none}
.row:hover{background:var(--raised)}
.row.lead{background:var(--high)}
.row .name{min-width:0}
.row .t{font:600 16px/1.3 var(--font-head);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row .a{color:var(--muted);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pill{
  display:inline-block;padding:3px 8px;border-radius:var(--r);font-size:12px;
  border:1px solid var(--line);color:var(--muted);font-family:var(--mono);
}
.pill.key{border-color:rgba(107,220,155,.35);color:var(--go)}
.score{
  font-family:var(--mono);font-weight:500;font-variant-numeric:tabular-nums;
  text-align:right;padding:3px 6px;border-radius:var(--r);
}
.score.hi{color:var(--go);background:rgba(107,220,155,.1)}
.score.mid{color:var(--warn);background:rgba(234,194,75,.1)}
.score.lo{color:var(--dim)}

/* --- библиотека: таблица --- */
.lib-top{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:12px}
.lib-top .search{flex:1 1 280px;margin:0;max-width:420px}
.lib-top .chips{margin:0}
.row.lib{grid-template-columns:34px 1fr 200px 62px 46px 52px}
.row.lib .idx{text-align:right;font-size:13px}
.row.lib.head{
  border:none;background:var(--raised);color:var(--dim);font-size:11px;
  letter-spacing:.12em;text-transform:uppercase;padding:10px 12px;cursor:default;
}
.row.lib.head:hover{background:var(--raised)}
.where-col{min-width:0}
.where-col .plist{margin:0}

/* --- откуда трек: папка и плейлисты --- */
/* Папка одна и говорит, из какой стопки трек, — поэтому у неё цвет программы
   и рамка. Плейлистов бывает три, они серые и тише. */
.plist{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0;min-width:0;align-items:center}
.tag{
  display:inline-block;padding:2px 8px;border-radius:20px;font-size:11px;
  background:rgba(255,255,255,.04);border:1px solid var(--line-soft);color:var(--muted);
  max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  text-transform:uppercase;letter-spacing:.06em;
}
.tag.folder{
  border-radius:var(--r);border-color:rgba(4,148,135,.45);color:var(--brand);
  background:rgba(4,148,135,.08);font-weight:600;text-transform:none;letter-spacing:0;
  display:inline-flex;align-items:center;gap:5px;
}
.tag.folder svg{width:13px;height:13px;stroke-width:2}

/* --- обложка --- */
.art{
  width:64px;height:64px;border-radius:var(--r);object-fit:cover;flex:0 0 64px;
  border:1px solid var(--line);background:var(--raised);
}
.art.big{width:96px;height:96px;flex-basis:96px}
.art.small{width:38px;height:38px;flex-basis:38px}
/* Заглушка вместо дырки: у части треков обложки нет, и список не должен
   выглядеть рваным. Концентрические круги — намёк на пластинку. */
.art.none{
  background:
    radial-gradient(circle at 50% 50%,transparent 14%,rgba(255,255,255,.05) 15%,transparent 16%),
    radial-gradient(circle at 50% 50%,transparent 28%,rgba(255,255,255,.05) 29%,transparent 30%),
    radial-gradient(circle at 50% 50%,transparent 42%,rgba(255,255,255,.05) 43%,transparent 44%),
    var(--raised);
}
.with-art{display:flex;gap:14px;align-items:flex-start}
.with-art .body{min-width:0;flex:1}

/* --- две деки: волна как в rekordbox --- */
.decks{
  position:relative;background:#080b0a;border:1px solid var(--line);
  border-radius:var(--r);overflow:hidden;
}
.decks canvas{display:block;width:100%;height:196px}
/* Красная линия «сейчас» стоит на месте, волна едет под ней. */
.decks .playhead{
  position:absolute;top:0;bottom:0;left:50%;width:2px;background:var(--stop);
  pointer-events:none;box-shadow:0 0 8px rgba(255,180,171,.6);
}
.decks .bars{
  position:absolute;left:calc(50% + 12px);font-family:var(--mono);font-size:13px;
  font-variant-numeric:tabular-nums;padding:2px 7px;border-radius:var(--r);
  background:rgba(8,11,10,.82);pointer-events:none;transform:translateY(-50%);
}
.decks .bars.top{top:25%;color:var(--brand);border:1px solid rgba(78,205,196,.25)}
.decks .bars.bottom{top:75%;color:var(--warn);border:1px solid rgba(234,194,75,.25)}
.decks .tag-deck{
  position:absolute;left:8px;font-size:11px;color:var(--muted);letter-spacing:.1em;
  text-transform:uppercase;background:rgba(8,11,10,.8);padding:2px 7px;
  border-radius:var(--r);pointer-events:none;max-width:46%;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap;
}
.decks .tag-deck.top{top:8px} .decks .tag-deck.bottom{bottom:8px}

/* --- поиск и фильтры --- */
.search{
  width:100%;background:var(--surface);border:1px solid var(--line);
  border-radius:var(--r-lg);padding:12px 14px;margin-bottom:12px;
}
.search:focus{outline:2px solid var(--brand-deep);outline-offset:1px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
.chip{
  padding:7px 13px;border-radius:var(--r-lg);border:1px solid var(--line);
  background:var(--surface);color:var(--muted);font-size:13px;transition:all .12s;
}
.chip:hover{border-color:var(--dim);color:var(--ink)}
.chip.on{
  background:rgba(4,148,135,.12);border-color:var(--brand-deep);
  color:var(--brand);font-weight:600;
}
.chip.key{font-family:var(--mono);padding:6px 10px;min-width:44px;text-align:center}

/* --- карточка трека --- */
.two{display:grid;grid-template-columns:1fr 1.6fr;gap:16px;align-items:start}
.two .card{margin:0}
.cue-row{
  display:flex;align-items:center;gap:10px;padding:9px 0;font-size:14px;
  border-top:1px solid var(--line-soft);
}
.cue-row:first-of-type{border-top:none}
.cue-dot{width:7px;height:7px;border-radius:50%;flex:0 0 7px}
/* Советы по треку: две колонки карточками, как в макете. */
.tips{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}
.tip{
  display:flex;gap:12px;align-items:flex-start;background:var(--raised);
  border:1px solid var(--line-soft);border-radius:var(--r);padding:12px 14px;
  font-size:14px;line-height:1.45;color:var(--muted);
}
.tip .n{
  flex:0 0 22px;width:22px;height:22px;border-radius:var(--r);background:var(--high);
  color:var(--brand);font-family:var(--mono);font-size:12px;text-align:center;
  line-height:22px;font-weight:600;
}

/* --- подписка --- */
.plans{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;margin:16px 0}
.plan{margin:0;position:relative;display:flex;flex-direction:column}
.plan.current{border-color:var(--brand-deep);box-shadow:0 0 0 1px rgba(4,148,135,.35)}
.plan-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.plan-title{font:600 20px/1.2 var(--font-head)}
.plan-price{
  font:800 26px/1 var(--font-head);color:var(--brand);font-variant-numeric:tabular-nums;
  white-space:nowrap;
}
.plan-price span{font:400 12px/1 var(--font);color:var(--dim);margin-left:3px}
.plan-adds{margin-top:12px;border-top:1px solid var(--line-soft);padding-top:4px}
.plan-mark{
  margin-top:auto;padding-top:12px;font-size:11px;letter-spacing:.12em;
  text-transform:uppercase;color:var(--brand);
}

/* --- о программе --- */
.about{display:grid;grid-template-columns:300px 1fr;gap:16px;align-items:start}
.about .card{margin:0}
.about .card+.card{margin-top:16px}
.about-card{display:flex;flex-direction:column;align-items:center;gap:6px;padding:26px 18px}
.about-icon{width:96px;height:96px;border-radius:var(--r-lg);margin-bottom:10px}
.about-name{font:600 22px/1.2 var(--font-head)}
.about-card .cue-row{width:100%}
.release{border-left:2px solid var(--line);padding:0 0 14px 14px;margin-left:2px}
.release.latest{border-color:var(--brand)}
.release-head{display:flex;align-items:center;gap:8px;font-size:13px}
.release-head .num{color:var(--brand)}
.release-notes{margin:6px 0 0;padding-left:16px;color:var(--muted);font-size:13px}
.release-notes li{margin:3px 0}
.docs{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}
.doc-link{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:14px;border:1px solid var(--line);border-radius:var(--r);
  background:var(--raised);text-align:left;transition:border-color .12s;
}
.doc-link:hover{border-color:var(--brand-deep);color:var(--brand)}
.doc-link svg{width:16px;height:16px;flex:none}

/* --- полоска энергии --- */
.energy{display:flex;align-items:flex-end;gap:2px;height:96px;margin:12px 0 4px}
.energy i{flex:1;min-width:1px;border-radius:1px 1px 0 0}
.marks{display:flex;gap:2px}
.marks i{flex:1;min-width:1px;height:4px;border-radius:2px;background:var(--line-soft)}
.marks i.intro{background:var(--cool)} .marks i.outro{background:var(--warn)}
.marks i.chorus{background:var(--go)} .marks i.build{background:#b98ae0}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--dim);margin-top:10px}
.legend b{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px}

/* --- шаги плана --- */
.steps{margin:8px 0 0;padding:0;list-style:none;color:var(--muted);font-size:13px}
.steps li{margin:5px 0;padding-left:26px;position:relative}
.steps li::before{
  content:counter(step);counter-increment:step;position:absolute;left:0;top:1px;
  width:18px;height:18px;border-radius:var(--r);background:var(--high);
  color:var(--dim);font-family:var(--mono);font-size:11px;text-align:center;
  line-height:18px;
}
.steps{counter-reset:step}

/* --- разбор сессии --- */
.tr{border:1px solid var(--line);border-radius:var(--r);margin:12px 0;overflow:hidden}
.tr .head{
  display:flex;align-items:center;justify-content:space-between;gap:12px;
  padding:10px 14px;background:var(--raised);border-bottom:1px solid var(--line-soft);
}
.tr .body{padding:12px 14px}
.tr.ok{border-color:rgba(107,220,155,.35)}
.tr.warn{border-color:rgba(234,194,75,.35)}
.tr.bad{border-color:rgba(255,180,171,.4)}
.badge{
  font-size:11px;letter-spacing:.1em;text-transform:uppercase;padding:3px 9px;
  border-radius:var(--r);font-weight:600;
}
.badge.ok{background:rgba(107,220,155,.14);color:var(--go)}
.badge.warn{background:rgba(234,194,75,.14);color:var(--warn)}
.badge.bad{background:rgba(255,180,171,.14);color:var(--stop)}
.sess-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.sess{text-align:left;transition:border-color .12s}
.sess:hover{border-color:var(--brand-deep)}
.sess .top{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.sess .t{font:600 18px/1.2 var(--font-head);color:var(--brand)}
.sess-head{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
.score-box{text-align:right;padding:12px 18px;flex:none}
.score-box .v{font:800 34px/1.1 var(--font-head);font-family:var(--mono);margin-top:4px}
.score-box .v.hi{color:var(--go)} .score-box .v.mid{color:var(--warn)}
.score-box .v.lo{color:var(--dim)}
/* Два трека перехода рядом, стрелка между: видно, что во что уходит. */
.swap{display:grid;grid-template-columns:1fr auto 1fr;gap:14px;align-items:center}
.swap .t{font:600 15px/1.3 var(--font-head)}
/* Разбор ошибки: название с числом повторов и что с этим делать. */
.drill{border-top:1px solid var(--line-soft);padding:12px 0}
.drill:first-of-type{border-top:none;padding-top:0}
.drill-head{display:flex;align-items:center;gap:10px;margin-bottom:5px}
.drill-head .t{font:600 15px/1.3 var(--font-head);color:var(--ink)}
.issue{font-size:13px;margin-top:8px}
.issue.warn{color:var(--warn)} .issue.bad{color:var(--stop)} .issue.ok{color:var(--dim)}
.issue .adv{color:var(--muted);font-size:12px;margin-top:2px}

.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}
.stat{background:var(--raised);border:1px solid var(--line-soft);border-radius:var(--r);padding:12px 14px}
.stat .v{font:600 24px/1.2 var(--font-head);font-family:var(--mono);font-variant-numeric:tabular-nums}
.stat .k{color:var(--dim);font-size:11px;margin-top:4px;letter-spacing:.1em;text-transform:uppercase}

/* --- подготовка: шаги и ход работы --- */
.steps-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.step{
  display:flex;gap:12px;align-items:center;background:var(--raised);
  border:1px solid var(--line-soft);border-radius:var(--r);padding:12px 14px;
}
.step .body{flex:1;min-width:0}
.step .t{font:600 15px/1.3 var(--font-head)}
.step .a{color:var(--muted);font-size:13px}
.step .chip{flex:none}
.job{margin-top:14px;border:1px solid var(--line);border-radius:var(--r);padding:12px 14px}
.job.busy{border-color:var(--brand-deep)}
.job.bad{border-color:rgba(255,180,171,.5)}
.bar-track{height:6px;background:var(--high);border-radius:3px;overflow:hidden;margin:8px 0 4px}
.bar-track i{display:block;height:100%;background:var(--brand);transition:width .3s}
/* Пока не знаем, сколько всего — полоска просто бежит: замерший ноль выглядит
   как зависание, а это не оно. */
.bar-track.indefinite i{width:35%;animation:runner 1.1s ease-in-out infinite}
@keyframes runner{0%{margin-left:-35%}100%{margin-left:100%}}

/* --- документ: политика --- */
.doc{max-width:760px}
.doc h1{font:700 26px/1.25 var(--font-head);margin:0 0 14px}
.doc h2{font:600 18px/1.3 var(--font-head);margin:26px 0 8px;color:var(--brand)}
.doc p{margin:0 0 12px;color:var(--muted);line-height:1.6}
.doc ul{margin:0 0 12px;padding-left:20px;color:var(--muted);line-height:1.6}
.doc li{margin:4px 0}
.doc b{color:var(--ink)}
.doc code{font-family:var(--mono);font-size:13px;color:var(--brand);word-break:break-all}
.doc table{border-collapse:collapse;width:100%;margin:0 0 14px;font-size:13px}
.doc th,.doc td{border:1px solid var(--line);padding:8px 10px;text-align:left;color:var(--muted)}
.doc th{background:var(--raised);color:var(--dim);font-size:11px;
        letter-spacing:.1em;text-transform:uppercase}

.empty{color:var(--muted);text-align:center;padding:48px 12px}
.back{
  color:var(--muted);font-size:13px;margin-bottom:14px;display:flex;
  align-items:center;gap:7px;padding:0;
}
.back:hover{color:var(--ink)}

@media (max-width:1080px){
  .live{grid-template-columns:1fr}
  .two{grid-template-columns:1fr}
  .about{grid-template-columns:1fr}
  .row.lib{grid-template-columns:34px 1fr 62px 46px 52px}
  .row.lib .where-col{display:none}
}
/* На планшете боковое меню съедало треть ширины, а волне нужна ширина: чем
   у́же экран, тем меньше секунд помещается и тем ближе деления тактов. Поэтому
   от иконок с подписями остаются одни иконки. */
@media (min-width:761px) and (max-width:1000px){
  nav{width:72px;flex:0 0 72px}
  nav button{justify-content:center;padding:12px 0;margin:0 8px}
  nav button span.txt{display:none}
  .brand{padding:0 0 24px;text-align:center}
  .brand .name{justify-content:center;font-size:0;gap:0}
  .brand .name .dot{font-size:0}
  .brand .sub{display:none}
}
@media (max-width:760px){
  .shell{flex-direction:column}
  nav{
    width:auto;flex:none;height:auto;position:fixed;bottom:0;left:0;right:0;top:auto;
    flex-direction:row;border-right:none;border-top:1px solid var(--line);
    padding:6px;gap:0;z-index:10;padding-bottom:max(6px,env(safe-area-inset-bottom));
  }
  .brand,nav .spacer,nav .foot{display:none}
  nav button{flex:1;flex-direction:column;gap:4px;font-size:11px;padding:8px 2px;
             margin:0;text-align:center}
  main{padding-bottom:0}
  .page{padding:14px 12px 90px}
  .bar{padding:0 12px}
  .row{grid-template-columns:1fr 58px 46px}
  .row .bpm-col{display:none}
  .row.lib{grid-template-columns:1fr 46px 52px}
  .row.lib .idx,.row.lib .where-col{display:none}
  .row.lib.head{display:none}
  .count{font-size:56px}
  .now-title{font-size:24px}
  .decks canvas{height:150px}
  .decks-say{grid-template-columns:1fr}
}
</style>
</head>
<body>
<div class="shell">
  <nav>
    <div class="brand">
      <div class="name"><span class="dot" id="live-dot"></span> rbmate</div>
      <div class="sub">помощник диджея</div>
    </div>
    <button data-go="live"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/>
      <path d="M10 8.5l6 3.5-6 3.5z" fill="currentColor" stroke="none"/></svg><span class="txt">Сейчас</span></button>
    <button data-go="library"><svg viewBox="0 0 24 24"><path d="M4 6h10M4 12h10M4 18h7"/>
      <circle cx="17.5" cy="17" r="2.5"/><path d="M20 17V9l-3 1"/></svg><span class="txt">Библиотека</span></button>
    <button data-go="sessions"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/>
      <path d="M12 7v5l3.5 2"/></svg><span class="txt">Сессии</span></button>
    <button data-go="data"><svg viewBox="0 0 24 24"><ellipse cx="12" cy="6" rx="8" ry="3"/>
      <path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>
      </svg><span class="txt">Данные</span></button>
    <button data-go="settings"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/>
      <path d="M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6l1.4 1.4m10 10l1.4 1.4m0-12.8l-1.4 1.4m-10 10L5.6 18.4"/>
      </svg><span class="txt">Настройки</span></button>
    <button data-go="plans"><svg viewBox="0 0 24 24">
      <rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/>
      <path d="M6 9.5v5M18 9.5v5"/></svg><span class="txt">Подписка</span></button>
    <div class="spacer"></div>
    <button data-go="about"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/>
      <path d="M12 11v5m0-8.5v.5"/></svg><span class="txt">О программе</span></button>
    <div class="foot" id="foot"></div>
  </nav>
  <main>
    <div class="bar">
      <span class="where" id="where">Сейчас играет</span>
      <span class="offline" id="offline" style="display:none">
        <svg viewBox="0 0 24 24"><path d="M12 20h.01M4.5 9a12 12 0 0115 0M8 12.5a7 7 0 018 0"/>
        <path d="M3 3l18 18"/></svg>
        нет связи с программой</span>
    </div>
    <div class="page" id="view"><div class="empty">загружаю…</div></div>
  </main>
</div>

<script>
const $ = (s,r=document)=>r.querySelector(s);
const esc = s => String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const api = async (p)=>{ const r = await fetch(p,{cache:'no-store'}); return r.json(); };

/* Связь с программой рвётся: планшет уходит в сон, Wi-Fi моргает, программу
   перезапустили. Без этого экран просто замирал на последних цифрах, и понять,
   что они устарели, было невозможно — а у пульта это хуже, чем пустой экран. */
function setOffline(on){
  const bar = $('#offline');
  if(bar) bar.style.display = on ? 'flex' : 'none';
  document.body.classList.toggle('stale', on);
}
const scoreClass = v => v>=0.85?'hi':(v>=0.65?'mid':'lo');
const KIND = {intro:'интро',verse:'куплет',build:'подъём',breakdown:'спад',
              chorus:'припев',bridge:'бридж',outro:'аутро'};

let timer = null;
let ticker = null;
let frames = null;
let liveData = null;
const stop = ()=>{
  if(timer){clearInterval(timer); timer=null;}
  if(ticker){clearInterval(ticker); ticker=null;}
  if(frames){cancelAnimationFrame(frames); frames=null;}
  liveData = null;
};
const plList = names => (names&&names.length)
  ? `<div class="plist">${names.map(n=>`<span class="tag">${esc(n)}</span>`).join('')}</div>` : '';

/* Откуда трек: папка на диске жирнее, плейлисты рядом. Папка — то, как диджей
   разложил музыку сам, и она отвечает на «из какой стопки я это беру». */
/* Иконка папки нарисована прямо здесь. Шрифт иконок пришлось бы качать со
   стороны, а эмодзи в разных системах выглядит по-разному и лезет цветом. */
const FOLDER_ICON = '<svg viewBox="0 0 24 24">'
  + '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>';

const whereFrom = t => {
  const parts = [];
  const folder = (t.folder||'').trim();
  if(folder) parts.push(`<span class="tag folder">${FOLDER_ICON}${esc(folder)}</span>`);
  /* Плейлист, названный как папка, не добавляет ничего: у многих так и заведено —
     папка «AfroHouse» и плейлист «AfroHouse». Показывать оба значит удваивать
     строку ради нуля смысла. */
  (t.playlists||[])
    .filter(n => n.trim().toLowerCase() !== folder.toLowerCase())
    .forEach(n => parts.push(`<span class="tag">${esc(n)}</span>`));
  return parts.length ? `<div class="plist">${parts.join('')}</div>` : '';
};

const artTag = (t, size='') => t && t.art
  ? `<img class="art ${size}" alt="" loading="lazy" src="/api/art?id=${encodeURIComponent(t.id)}">`
  : `<div class="art none ${size}"></div>`;

/* Подпись в верхней полосе: она же говорит, где ты находишься. */
const WHERE = {live:'Сейчас играет', library:'Библиотека', track:'Карточка трека',
               sessions:'История сессий', session:'Разбор сессии', settings:'Настройки',
               data:'Данные и подготовка', privacy:'Конфиденциальность',
               service:'Служебная панель', plans:'Подписка', about:'О программе',
               wizard:'Первый запуск',
               doc:'Документ'};

function route(){
  stop();
  const hash = location.hash.slice(1) || 'live';
  const [name, arg] = hash.split('/');
  document.querySelectorAll('nav button').forEach(b=>
    b.classList.toggle('active', b.dataset.go===name));
  $('#where').textContent = WHERE[name] || WHERE.live;
  ({live:viewLive, library:viewLibrary, track:viewTrack,
    sessions:viewSessions, session:viewSession, settings:viewSettings,
    data:viewData, privacy:viewPrivacy, service:viewService,
    plans:viewPlans, about:viewAbout, doc:viewDocument,
    wizard:viewWizard}[name]||viewLive)(arg);
}

/* ---------- Сейчас ---------- */

/* Часы м:сс из секунд. Ровно то же, что делает Python на своей стороне. */
const mmss = s => { s = Math.max(0, Math.floor(s));
  return Math.floor(s/60)+':'+String(s%60).padStart(2,'0'); };

/* Склонение слова «такт» по числу — то же, что bars_ru в analysis.py.
   «4 тактов наложения» на экране у пульта читается как опечатка. */
/* «3 раза» против «1 раз»: цифра со словом читается, цифра без — нет. */
const timesRu = n => {
  if(n % 100 >= 11 && n % 100 <= 14) return n+' раз';
  return (n % 10 === 1) ? n+' раз' : (n % 10 >= 2 && n % 10 <= 4) ? n+' раза' : n+' раз';
};

/* Приборы деки в разборе: по ним и видно, что именно разъехалось. */
const deckMeta = d => !d ? '' :
  [d.bpm ? d.bpm.toFixed(1)+' BPM' : null, d.camelot].filter(Boolean).join(' · ');

const barsRu = n => {
  if(n % 100 >= 11 && n % 100 <= 14) return n+' тактов';
  const last = n % 10;
  if(last === 1) return n+' такт';
  if(last >= 2 && last <= 4) return n+' такта';
  return n+' тактов';
};

/* Времена перехода: две по уходящей деке, две по входящей. Формулировки те же,
   что печатает консоль — MixPlan.outgoing_line и дальше. */
const timingLines = tm => !tm ? [] : [
  `по уходящему: включай новый на ${tm.start}, к ${tm.end} уходящего уже не слышно`,
  `по новому: ставь ${tm.cue_from_start?'с начала':'с '+tm.cue}, к ${tm.cue_end} он остаётся один`,
].concat(tm.next_out?[`следующее сведение — уже с нового, с ${tm.next_out}`]:[]);
const timingBlock = tm => timingLines(tm)
  .map(s=>`<div class="when">${esc(s)}</div>`).join('');

/* ---------- волна двух дек ----------

   Данные те же, по которым rekordbox рисует свою цветную волну: на каждый
   отсчёт высота и три полосы — низ, середина, верх. Отсюда и цвет: оранжевый
   там, где плотный низ, синий — где верх.

   Верхняя половина — то, что играет. Нижняя — то, куда сводим, и она стоит не с
   нуля, а так, чтобы её первая доля пришлась ровно на момент входа. Значит,
   когда начало нижней волны доедет до красной линии, — пора сводить. Ровно это
   и надо увидеть глазом, не считая секунды.                                    */

const WAVE_HZ = 20;              /* столько отсчётов в секунде лежит в блобе */
const waveCache = new Map();     /* id -> Uint8Array, за сет трек не меняется */

/* Сколько секунд видно поперёк экрана. Окно должно быть шире, чем кажется нужным:
   входящий трек стоит правее красной черты и попадает в кадр ровно за половину
   окна до сведения. При сорока секундах он выныривал за двадцать — слишком поздно,
   чтобы успеть приготовиться. Шестьдесят четыре это примерно фраза в каждую
   сторону, то есть как раз тот запас, которым диджей и считает. На узком экране
   окно сжимаем: иначе деления тактов сливаются в кашу. */
const waveWindow = w => w > 700 ? 64 : 32;

async function loadWave(id){
  if(!id) return null;
  if(waveCache.has(id)) return waveCache.get(id);
  waveCache.set(id, null);                       /* чтобы не тянуть дважды */
  try{
    const r = await fetch('/api/wave?id='+encodeURIComponent(id));
    const data = r.ok ? new Uint8Array(await r.arrayBuffer()) : null;
    waveCache.set(id, data);
    return data;
  }catch(e){ return null; }
}

/* Один ряд волны. `atSec` — время трека под красной линией. */
function drawWave(ctx, wave, atSec, top, height, w, dim){
  const mid = top + height/2;
  const perPx = waveWindow(w) / w;              /* секунд в пикселе */
  /* Тонкая линия по центру всегда: полоса без неё выглядит сломанной, а не
     пустой — а пустой она бывает честно, пока входящий трек не подъехал. */
  ctx.fillStyle = '#20242d';
  ctx.fillRect(0, mid-1, w, 2);
  if(!wave || !wave.length) return;
  for(let x=0; x<w; x++){
    const t = atSec + (x - w/2)*perPx;
    if(t < 0) continue;
    const i = Math.floor(t*WAVE_HZ);
    const at = i*4;
    if(at < 0 || at+3 >= wave.length) continue;
    const h = wave[at]/255, low = wave[at+1]/255, high = wave[at+3]/255;
    /* Тот же приём, что у rekordbox: низ красит в тёплый, верх — в холодный. */
    const hue = 210 - low*185 + high*10;
    const light = 42 + h*22;
    ctx.fillStyle = `hsl(${hue} ${dim?45:80}% ${dim?light*0.72:light}%)`;
    const half = Math.max(1, h*height/2);
    ctx.fillRect(x, mid-half, 1, half*2);
  }
}

/* Деления тактов. Каждый восьмой — ярче: диджей считает восьмёрками. */
function drawBars(ctx, atSec, barSec, firstDownbeat, top, height, w){
  if(!barSec || barSec <= 0) return;
  const perPx = waveWindow(w) / w;
  const from = atSec - (w/2)*perPx;
  let n = Math.ceil((from - firstDownbeat)/barSec);
  for(;;n++){
    const t = firstDownbeat + n*barSec;
    const x = Math.round(w/2 + (t - atSec)/perPx);
    if(x > w) break;
    if(x >= 0 && n >= 0){
      const strong = n % 8 === 0;
      ctx.fillStyle = strong ? 'rgba(255,255,255,.55)' : 'rgba(255,255,255,.16)';
      ctx.fillRect(x, top + (strong?0:height*0.30), 1, strong?height:height*0.40);
    }
  }
}

function drawDecks(canvas, d){
  const p = d.playing, m = d.mix||{}, best=(d.candidates||[])[0];
  if(!p) return;
  const ratio = window.devicePixelRatio || 1;
  const w = Math.max(240, canvas.clientWidth), h = canvas.clientHeight;
  if(canvas.width !== w*ratio || canvas.height !== h*ratio){
    canvas.width = w*ratio; canvas.height = h*ratio;
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(ratio,0,0,ratio,0,0);
  ctx.clearRect(0,0,w,h);

  const half = h/2, pos = livePosition(d);
  drawWave(ctx, waveCache.get(p.id), pos, 0, half-6, w, false);
  drawBars(ctx, pos, p.bar_sec, p.first_downbeat||0, 0, half-6, w);

  /* Нижняя дека сдвинута так, чтобы её точка входа села на момент сведения. */
  const tm = best && best.timing;
  if(tm){
    const intoNew = pos - tm.start_sec + tm.cue_sec;
    drawWave(ctx, waveCache.get(best.id), intoNew, half+6, half-6, w, intoNew < tm.cue_sec);
    drawBars(ctx, intoNew, p.bar_sec, tm.cue_sec, half+6, half-6, w);
  }else{
    drawWave(ctx, null, 0, half+6, half-6, w, true);
  }
  ctx.fillStyle = '#0b0d11';
  ctx.fillRect(0, half-6, w, 12);
}

/* ---------- выбор папок ----------
   Диджей играет сет из одной-двух стопок. Галочки переключаются прямо посреди
   сета и применяются сразу: подбор пересобирается со следующего опознания. */

async function drawFolders(){
  const box = $('#folders');
  if(!box) return;
  const d = await api('/api/folders');
  const chosen = new Set(d.chosen);
  /* По номеру, а не по имени: в названии папки может быть что угодно, включая
     кавычки, и подставлять его в обработчик значило бы городить экранирование. */
  box.innerHTML = d.folders.map((f,i)=>`
    <button class="chip ${chosen.size===0||chosen.has(f.name)?'on':''}"
            onclick="toggleFolderAt(${i})">
      ${esc(f.name)} <span class="dimmed">${f.count}</span></button>`).join('')
    + (chosen.size ? `<button class="chip" onclick="pickFolders([])">все папки</button>` : '');
  const note = $('#folders-note');
  if(note) note.textContent = chosen.size
    ? `Кандидаты только из выбранного: ${d.chosen.join(', ')}.`
    : 'Сейчас подбор идёт по всей коллекции. Нажми папку, чтобы сузить.';
  window.__folders = d;
}

async function pickFolders(names){
  await fetch('/api/folders?names=' + encodeURIComponent(names.join('\n')), {method:'POST'});
  drawFolders();
}

function toggleFolderAt(index){
  const d = window.__folders || {chosen:[], folders:[]};
  const entry = d.folders[index];
  if(!entry) return;
  const name = entry.name;
  let chosen = new Set(d.chosen);
  if(chosen.size === 0){
    /* Из «все папки» первый щелчок оставляет одну — ту, по которой щёлкнули. */
    chosen = new Set([name]);
  }else if(chosen.has(name)){
    chosen.delete(name);
  }else{
    chosen.add(name);
  }
  pickFolders([...chosen]);
}

/* Позиция в играющем треке на «прямо сейчас», досчитанная браузером. */
function livePosition(d){
  if(!d || !d.playing) return 0;
  const since = countRef ? (performance.now() - countRef.at)/1000 : 0;
  return d.playing.position_sec + since*(d.playing.rate||1);
}

/* Опорная точка обратного отсчёта: сколько оставалось и когда это было.
   Между опросами сервера секунды считает браузер — иначе цифра замирает
   на всё время между опознаниями и потом прыгает через несколько секунд. */
let countRef = null;
let paused = false;

function tickCount(){
  const el = $('#count');
  if(!el || !countRef || paused) return;
  const left = countRef.sec - (performance.now() - countRef.at)/1000;
  el.textContent = left<=0 ? 'ПОРА' : mmss(left);
  el.className = 'count num ' + (left<=0?'now':(left<=30?'soon':'calm'));
}

async function viewLive(){
  let shellFor = null;      /* для какого трека нарисован каркас */

  const shell = (d)=>{
    const p = d.playing;
    $('#view').innerHTML = `<div class="live">
      <section>
        <div class="card accent">
          <div class="with-art">
            ${artTag(p, 'big')}
            <div class="body">
              ${whereFrom(p)}
              <div class="now-title">${esc(p.label)}</div>
            </div>
          </div>
          <div class="readout" id="now-meta"></div>
          <div class="meta" id="now-second"></div>
        </div>

        <div class="card" style="padding:0;overflow:hidden">
          <div class="decks">
            <canvas id="decks"></canvas>
            <div class="playhead"></div>
            <div class="tag-deck top">играет</div>
            <div class="tag-deck bottom" id="deck-next">следующий</div>
            <div class="bars top" id="bars-top"></div>
            <div class="bars bottom" id="bars-bottom"></div>
          </div>
        </div>
        <div class="meta" style="margin-top:8px">Нижняя волна стоит там, где новый трек
          должен зазвучать. Как её начало дойдёт до красной черты — запускай.</div>

        <div class="card count-wrap">
          <div class="count num calm" id="count">—</div>
          <div class="label">до сведения</div>
          <div class="meta" id="pause-note" style="color:var(--warn)"></div>
        </div>

        <div class="decks-say">
          <div class="card">
            <div class="label">уходящая дека</div>
            <div id="mix-when"></div>
          </div>
          <div class="card next">
            <div class="label">новая дека</div>
            <div id="mix-next"></div>
          </div>
        </div>
      </section>

      <section>
        <div class="label">подбор из папок</div>
        <div class="chips" id="folders"></div>
        <div class="meta" id="folders-note" style="margin:0 0 20px"></div>
        <div class="label" style="border-bottom:1px solid var(--line);padding-bottom:10px">
          куда сводить</div>
        <div class="card" style="padding:0;margin-top:12px">
          <div class="rows" id="cands"></div>
        </div>
      </section>
    </div>`;
    drawFolders();
  };

  const draw = async ()=>{
    let d;
    try{
      d = await api('/api/state');
    }catch(e){
      /* Связь пропала. Ничего не перерисовываем: пусть на экране останется
         последнее, что мы знали, но приглушённым и с честной пометкой. */
      setOffline(true);
      return;
    }
    setOffline(false);
    $('#live-dot').classList.toggle('on', !!d.playing);
    $('#foot').textContent = d.source ? ('слушаю: '+d.source) : '';

    if(!d.playing){
      countRef = null; shellFor = null;
      $('#view').innerHTML = `<h1>Сейчас</h1>
        <p class="sub">${esc((d.notes||['слушаю…']).join('. '))}</p>
        <div class="card"><div class="label">источник</div>
          <div>${esc(d.source||'не запущено')}</div>
          <div class="meta">опознано кусков: ${d.recognized} из ${d.attempts}</div>
          <div class="meta">Если ничего не узнаётся — проверь на экране «Настройки»,
            какой вход слушается, и включи музыку погромче.</div></div>`;
      return;
    }

    const p=d.playing, m=d.mix||{}, best=(d.candidates||[])[0];
    /* Каркас перерисовываем только на смене трека: иначе он моргает каждую
       секунду и сбрасывает то, что дорисовал местный отсчёт. */
    if(shellFor !== p.id || !$('#count')){ shell(d); shellFor = p.id; }

    /* Приборная строка: подпись тусклая, значение яркое, всё моноширинным —
       так цифры не пляшут при каждом обновлении. */
    $('#now-meta').innerHTML =
      `<span><i>время:</i>${esc(p.position)} <span class="dimmed">/</span>
        <span class="t">−${esc(p.remaining)}</span></span>`
      + (p.bpm?`<span><i>bpm:</i>${p.bpm}</span>`:'')
      + (p.camelot?`<span><i>ключ:</i><span class="k">${esc(p.camelot)}</span></span>`:'')
      + (p.tempo_shift?`<span><i>питч:</i>${p.tempo_shift>0?'+':''}${p.tempo_shift}%</span>`:'');
    $('#now-second').textContent = d.also_playing ? ('вторым слышу: '+d.also_playing) : '';

    /* На паузе отсчёт замирает: считать нечего, трек стоит. Раньше он тикал
       дальше и доходил до «ПОРА», пока дека молчала. */
    paused = !!d.paused;
    countRef = (m.in_sec===null||m.in_sec===undefined||paused)
      ? null : {sec:m.in_sec, at:performance.now()};
    if(paused){
      $('#count').textContent = 'ПАУЗА';
      $('#count').className = 'count num paused';
    }else if(!countRef){
      $('#count').textContent='—'; $('#count').className='count num calm';
    }
    document.body.classList.toggle('paused', paused);
    $('#pause-note').textContent = d.pause_note || '';
    tickCount();

    /* Времена подсвечены жёлтым, потому что смотрят именно на них. */
    const clk = t => `<span class="num t" style="color:var(--warn)">${esc(t)}</span>`;
    $('#mix-when').innerHTML = m.at
      ? `Начинай на ${clk(m.at)}${m.end?`, к ${clk(m.end)} уходящий уже убран.`:'.'}` : '—';
    const tm = best && best.timing;
    $('#mix-next').innerHTML = tm
      ? (tm.cue_from_start
          ? `Новый ставь с начала — к ${clk(tm.cue_end)} по его экрану он остаётся один.`
          : `Новый ставь с ${clk(tm.cue)}, к ${clk(tm.cue_end)} по его экрану он остаётся один.`)
      : '—';

    /* Первый кандидат развёрнут, остальные строкой: шесть подробных карточек
       подряд превращались в стену текста, из которой ничего не выбрать. */
    $('#cands').innerHTML = d.candidates.map((c,i)=> i===0 ? `
      <button class="row lead" style="display:block"
              onclick="location.hash='track/${encodeURIComponent(c.id)}'">
        <div class="with-art">
          ${artTag(c, 'small')}
          <div class="body">
            <div style="display:flex;justify-content:space-between;gap:10px;align-items:start">
              <div class="t">${esc(c.label)}</div>
              <div class="score num ${scoreClass(c.score)}">${c.score.toFixed(2)}</div>
            </div>
            ${whereFrom(c)}
          </div>
        </div>
        <div class="a" style="white-space:normal;margin-top:8px">${esc(c.why)}</div>
        ${timingBlock(c.timing)}
      </button>` : `
      <button class="row" onclick="location.hash='track/${encodeURIComponent(c.id)}'">
        <div class="name with-art">
          ${artTag(c, 'small')}
          <div class="body">
            <div class="t">${esc(c.label)}</div>
            ${whereFrom(c)}
          </div></div>
        <div class="bpm-col num muted">${c.bpm?c.bpm.toFixed(1):'—'}</div>
        <div><span class="pill key">${esc(c.camelot||'—')}</span></div>
        <div class="score num ${scoreClass(c.score)}">${c.score.toFixed(2)}</div>
      </button>`).join('');

    /* Волны обеих дек. Тянем один раз на трек и держим в памяти. */
    const wanted = [p.id, best && best.id].filter(Boolean);
    for(const id of wanted){
      if(!waveCache.has(id)) loadWave(id);
    }
    if(best) $('#deck-next').textContent = 'следующий: ' + best.label;
    liveData = d;
  };

  await draw();
  timer = setInterval(draw, 1000);
  ticker = setInterval(tickCount, 200);
  frames = requestAnimationFrame(paintDecks);
}

/* Волна перерисовывается на каждом кадре: она должна ехать плавно, а не
   дёргаться раз в секунду вместе с ответом сервера. */
function paintDecks(){
  const canvas = $('#decks');
  if(canvas && liveData){
    drawDecks(canvas, liveData);
    const p = liveData.playing, m = liveData.mix||{}, best=(liveData.candidates||[])[0];
    if(p && p.bar_sec){
      const left = countRef ? countRef.sec - (performance.now()-countRef.at)/1000 : null;
      const bars = left===null ? null : left/(p.bar_sec/(p.rate||1));
      $('#bars-top').textContent = bars===null ? ''
        : (bars<=0 ? 'ПОРА' : bars.toFixed(1)+' такта');
      $('#bars-bottom').textContent = best&&best.timing
        ? barsRu(best.timing.bars)+' наложения' : '';
    }
  }
  frames = requestAnimationFrame(paintDecks);
}

/* ---------- Библиотека ---------- */
let libState = {q:'', camelot:'', playlist:'', offset:0};

async function viewLibrary(){
  const f = await api('/api/facets');
  const render = async ()=>{
    const p = new URLSearchParams({q:libState.q, camelot:libState.camelot,
      playlist:libState.playlist, offset:libState.offset});
    const d = await api('/api/tracks?'+p);
    $('#list').innerHTML = d.tracks.length ? d.tracks.map((t,i)=>`
      <button class="row lib" onclick="location.hash='track/${encodeURIComponent(t.id)}'">
        <div class="num dimmed idx">${libState.offset+i+1}</div>
        <div class="name with-art">
          ${artTag(t, 'small')}
          <div class="body">
            <div class="t">${esc(t.title)}</div>
            ${t.artist?`<div class="a">${esc(t.artist)}</div>`:''}
          </div></div>
        <div class="where-col">${whereFrom(t)}</div>
        <div class="bpm-col num muted">${t.bpm?t.bpm.toFixed(1):'—'}</div>
        <div><span class="pill key">${esc(t.camelot||'—')}</span></div>
        <div class="num dimmed">${esc(t.duration)}</div>
      </button>`).join('') : '<div class="empty">Ничего не нашлось</div>';
    $('#count').textContent = `${d.total} треков`;
    $('#pager').innerHTML = d.total>d.limit ? `
      <button class="chip" ${libState.offset<=0?'disabled':''} onclick="libPage(-1)">назад</button>
      <span class="dimmed" style="align-self:center">${libState.offset+1}–${Math.min(libState.offset+d.limit,d.total)}</span>
      <button class="chip" ${libState.offset+d.limit>=d.total?'disabled':''} onclick="libPage(1)">дальше</button>`:'';
  };
  window.libPage = n => { libState.offset = Math.max(0, libState.offset + n*60); render(); };
  window.libKey = k => { libState.camelot = libState.camelot===k?'':k; libState.offset=0;
    document.querySelectorAll('[data-key]').forEach(e=>e.classList.toggle('on',e.dataset.key===libState.camelot)); render(); };
  window.libList = k => { libState.playlist = libState.playlist===k?'':k; libState.offset=0;
    document.querySelectorAll('[data-pl]').forEach(e=>e.classList.toggle('on',e.dataset.pl===libState.playlist)); render(); };

  $('#view').innerHTML = `
    <div class="lib-top">
      <input class="search" id="q" placeholder="Поиск треков, исполнителей…"
             value="${esc(libState.q)}">
      ${f.playlists.length?`<div class="chips">${f.playlists.map(p=>
        `<button class="chip" data-pl="${esc(p.name)}" onclick="libList('${esc(p.name)}')">${esc(p.name)} <span class="dimmed">· ${p.count}</span></button>`).join('')}</div>`:''}
    </div>
    <div class="chips">${f.camelot.map(k=>
      `<button class="chip key" data-key="${esc(k.name)}" onclick="libKey('${esc(k.name)}')">${esc(k.name)}</button>`).join('')}</div>
    <div class="card" style="padding:0">
      <div class="row lib head">
        <div class="idx">#</div><div>Название</div><div class="where-col">Откуда</div>
        <div class="bpm-col">BPM</div><div>Ключ</div><div>Длина</div>
      </div>
      <div class="rows" id="list"></div>
    </div>
    <div class="chips" id="pager" style="margin-top:14px"></div>
    <p class="sub dimmed" id="count" style="margin:10px 0 0"></p>`;

  let debounce;
  $('#q').addEventListener('input', e=>{
    clearTimeout(debounce);
    debounce = setTimeout(()=>{ libState.q = e.target.value; libState.offset=0; render(); }, 220);
  });
  render();
}

/* ---------- Карточка трека ---------- */
function energyStrip(a){
  if(!a || !a.energy.length) return '';
  const max = Math.max(...a.energy, 0.001);
  const bars = a.energy.map((v,i)=>{
    const bass = a.bass[i]||0;
    const hue = 210 - bass*160;                 /* низ тянет цвет к тёплому */
    return `<i style="height:${Math.max(3,v/max*100)}%;background:hsl(${hue} 60% 58%)"></i>`;
  }).join('');
  const kinds = new Array(a.energy.length).fill('');
  a.sections.forEach(s=>{
    const from = Math.round(s.start_sec/a.bar_sec), to = Math.round(s.end_sec/a.bar_sec);
    for(let i=Math.max(0,from);i<Math.min(kinds.length,to);i++) kinds[i]=s.kind;
  });
  return `<div class="energy">${bars}</div>
    <div class="marks">${kinds.map(k=>`<i class="${k}"></i>`).join('')}</div>
    <div class="legend">
      <span><b style="background:var(--cool)"></b>интро</span>
      <span><b style="background:#b98ae0"></b>подъём</span>
      <span><b style="background:var(--go)"></b>припев</span>
      <span><b style="background:var(--warn)"></b>аутро</span>
      <span class="dimmed">высота — громкость, тепло цвета — низ</span>
    </div>`;
}

async function viewTrack(id){
  $('#view').innerHTML = '<div class="empty">открываю…</div>';
  let d;
  try{
    d = await api('/api/track?id='+encodeURIComponent(id||''));
  }catch(e){
    setOffline(true);
    $('#view').innerHTML = '<div class="empty">Нет связи с программой.</div>';
    return;
  }
  setOffline(false);
  if(d.error){
    /* Голая строка «Трек не найден» не говорит, что делать. Обычно это ссылка
       на трек, который убрали из коллекции после последнего чтения. */
    $('#view').innerHTML = `<div class="empty">
      <p style="font-size:17px;color:var(--ink)">${esc(d.error)}</p>
      <p>Похоже, этот трек убрали из коллекции после последнего чтения —
         или ссылка осталась от старой версии.</p>
      <p><button class="chip on" onclick="location.hash='library'">
        Открыть библиотеку</button></p></div>`;
    return;
  }
  const t=d.track, a=d.analysis;
  /* Ключевые времена отдельным списком: это то, ради чего карточку открывают. */
  const cue = a ? [
    ['Запускать отсюда', a.cue, 'var(--brand)'],
    ['Разгон кончается', a.mix_in, '#b98ae0'],
    ['Отсюда выводить', a.mix_out, 'var(--warn)'],
  ] : [];

  $('#view').innerHTML = `
    <button class="back" onclick="history.back()">
      <svg viewBox="0 0 24 24" style="width:16px;height:16px"><path d="M14 6l-6 6 6 6"/></svg>
      назад</button>
    <div class="with-art" style="margin-bottom:18px">
      ${artTag(t, 'big')}
      <div class="body">
        ${whereFrom(t)}
        <h1 style="font-size:28px">${esc(t.title)}</h1>
        <p class="sub" style="color:var(--brand);margin-bottom:10px">${esc(t.artist||'')}</p>
        <div class="chips" style="margin:0">
          <span class="chip key" style="cursor:default">${t.bpm??'—'} BPM</span>
          <span class="chip key" style="cursor:default">${esc(t.camelot||'—')}${t.key?' · '+esc(t.key):''}</span>
          <span class="chip key" style="cursor:default">${esc(t.duration)}</span>
        </div>
      </div>
    </div>

    <div class="two">
      <div class="card">
        <div class="label">ключевые времена</div>
        ${cue.length ? cue.map(([name,value,colour])=>`
          <div class="cue-row">
            <span class="cue-dot" style="background:${colour}"></span>
            <span>${name}</span>
            <span class="num" style="margin-left:auto;color:${colour}">${esc(value)}</span>
          </div>`).join('') : '<p class="muted">Структура не разобрана</p>'}
      </div>
      <div class="card">
        <div class="label">карта энергии и структура</div>
        ${a?energyStrip(a):'<p class="muted">Структура не разобрана</p>'}
        ${a?`<div class="meta">${a.total_bars} тактов · интро ${a.intro_bars} · аутро ${a.outro_bars}</div>`:''}
      </div>
    </div>

    ${(d.tips||[]).length?`<div class="card" style="margin-top:16px">
      <div class="label">советы по сведению этого трека</div>
      <div class="tips">${d.tips.map((t,i)=>`
        <div class="tip"><span class="n">${i+1}</span><span>${esc(t)}</span></div>`).join('')}</div>
    </div>`:''}

    <div class="card" style="padding:0;margin-top:16px">
      <div class="label" style="padding:16px 16px 0">куда сводить дальше</div>
      <div class="rows">
    ${d.candidates.map((c,i)=>`
      <button class="row" style="display:block"
              onclick="location.hash='track/${encodeURIComponent(c.id)}'">
        <div class="with-art">
          ${artTag(c, 'small')}
          <div class="body">
            <div style="display:flex;justify-content:space-between;gap:10px;align-items:start">
              <div class="t">${esc(c.label)}</div>
              <div style="display:flex;gap:8px;align-items:center;flex:none">
                <span class="num dimmed">${c.bpm?c.bpm.toFixed(1):'—'}${c.delta!==null?` (${c.delta>0?'+':''}${c.delta}%)`:''}</span>
                <span class="pill key">${esc(c.camelot||'—')}</span>
                <span class="score num ${scoreClass(c.score)}">${c.score.toFixed(2)}</span>
              </div>
            </div>
            ${whereFrom(c)}
          </div>
        </div>
        <div class="a" style="white-space:normal;margin-top:8px">${esc(c.why)}</div>
        ${timingBlock(c.plan)}
        ${c.plan?`<ul class="steps">${c.plan.steps.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>`:''}
      </button>`).join('')}</div></div>`;
}

/* ---------- Сессии ---------- */
async function viewSessions(){
  const rows = await api('/api/sessions');
  $('#view').innerHTML = `<h1>История сессий</h1>
    <p class="sub">Записи твоих сетов и разбор ошибок</p>
    ${rows.length?`<div class="sess-list">${rows.map(s=>`
      <button class="card sess" onclick="location.hash='session/${s.id}'">
        <div class="top">
          <span class="t">Сессия №${s.id}</span>
          <span class="num dimmed">${esc(s.started)}</span>
        </div>
        <div class="meta num">${esc(s.length)} · ${s.tracks} тр.
          ${s.source?`<span class="dimmed">· ${esc(s.source)}</span>`:''}</div>
      </button>`).join('')}</div>`
    :`<div class="empty">Записей пока нет.<br><br>
       Запусти помощника — он пишет каждую сессию сам.</div>`}`;
}

async function viewSession(id){
  const d = await api('/api/session?id='+encodeURIComponent(id));
  if(d.error){ $('#view').innerHTML=`<div class="empty">${esc(d.error)}</div>`; return; }
  /* Названия ошибок приходят с сервера вместе с советом: держать их в двух
     местах значило бы однажды разойтись. */
  const WORD = {ok:'отлично', warn:'внимание', bad:'разъехалось'};
  $('#view').innerHTML = `
    <div class="sess-head">
      <div>
        <button class="back" onclick="location.hash='sessions'">
          <svg viewBox="0 0 24 24" style="width:16px;height:16px"><path d="M14 6l-6 6 6 6"/></svg>
          к списку</button>
        <h1 style="font-size:28px">Сессия №${d.id}</h1>
        <p class="sub">${esc(d.length)} · переходов ${d.transitions.length} ·
          треков ${d.played.length}</p>
      </div>
      <div class="card score-box">
        <div class="label" style="margin:0">общая оценка</div>
        <div class="v num ${scoreClass(d.score)}">${d.score.toFixed(2)}</div>
      </div>
    </div>

    <div class="card">
      <div class="label">что это был за сет</div>
      <p style="margin:0">${esc(d.verdict||'')}</p>
      ${(d.notes||[]).map(n=>`<div class="meta">${esc(n)}</div>`).join('')}
    </div>

    ${(d.drills||[]).length?`<div class="card">
      <div class="label">над чем поработать</div>
      ${d.drills.map(x=>`
        <div class="drill">
          <div class="drill-head">
            <span class="t">${esc(x.title)}</span>
            <span class="badge warn">${esc(timesRu(x.times))}</span>
          </div>
          <div class="a" style="white-space:normal">${esc(x.advice)}</div>
        </div>`).join('')}
      </div>`
      :'<div class="card"><p class="muted" style="margin:0">Замечаний нет — чисто.</p></div>'}

    <div class="label" style="margin:22px 0 0">детализация переходов</div>
    ${d.transitions.map(t=>`<div class="tr ${t.severity}">
      <div class="head">
        <span class="num" style="color:var(--brand)">${esc(t.at)}</span>
        <span class="badge ${t.severity}">${WORD[t.severity]||t.severity}</span>
      </div>
      <div class="body">
        <div class="swap">
          <div>
            <div class="label" style="margin:0 0 4px">трек А — выход</div>
            <div class="t">${esc(t.from)}</div>
            <div class="a num">${deckMeta(t.deck_a)}</div>
          </div>
          <svg viewBox="0 0 24 24" class="dimmed" style="flex:none"><path d="M5 12h14M13 6l6 6-6 6"/></svg>
          <div>
            <div class="label" style="margin:0 0 4px">трек Б — вход</div>
            <div class="t">${esc(t.to)}</div>
            <div class="a num">${deckMeta(t.deck_b)}</div>
          </div>
        </div>
        <div class="meta">наложение ${t.overlap} с · оценка
          <span class="num ${scoreClass(t.score)}">${t.score.toFixed(2)}</span></div>
        ${t.issues.filter(x=>x.severity!=='ok').map(x=>
          `<div class="issue ${x.severity}">${esc(x.text)}
            ${x.advice?`<div class="adv">${esc(x.advice)}</div>`:''}</div>`).join('')}
        ${(t.good||[]).length?`<div class="issue ok">получилось: ${esc(t.good.join(', '))}</div>`:''}
      </div>
    </div>`).join('')}`;
}

/* ---------- Данные и подготовка ----------
   Три шага, которые раньше жили только в консольном меню. Порядок важен и он
   всегда один: прочитать коллекцию, разобрать структуру, посчитать отпечатки. */

const STEPS = [
  {name:'scan', title:'Прочитать коллекцию',
   why:'Забирает список треков: названия, темп, тональность, плейлисты.'},
  {name:'analyze', title:'Разобрать структуру',
   why:'Фразы, интро, аутро и карта энергии. Идёт за секунды.'},
  {name:'index', title:'Собрать отпечатки',
   why:'По ним программа узнаёт трек на слух. Пара минут на сотни треков.'},
];

async function viewData(){
  const draw = async ()=>{
    const [s, job] = await Promise.all([api('/api/settings'), api('/api/job')]);
    const busy = job.running;

    $('#view').innerHTML = `<h1>Данные и подготовка</h1>
      <p class="sub">Всё, что программа знает о твоей музыке, и кнопки, чтобы это обновить</p>

      <div class="card">
        <div class="label">откуда брать музыку</div>
        <div class="with-art" style="align-items:center;gap:12px">
          <div class="body">
            <div class="t">${s.music_folder ? esc(s.music_folder) : 'Из rekordbox'}</div>
            <div class="a" style="white-space:normal">${s.music_folder
              ? 'Программа разбирает файлы сама: темп, тональность, энергия.'
              : 'rekordbox уже всё посчитал — его данные точнее. rekordbox должен быть закрыт.'}</div>
          </div>
        </div>
        <div class="chips" style="margin:12px 0 0">
          <input class="search" id="folder-path" style="flex:1 1 320px;margin:0"
                 placeholder="D:\\Музыка" value="${esc(s.music_folder||'')}">
          <button class="chip" onclick="pickFolder()">Выбрать папку…</button>
          <button class="chip on" onclick="useFolder()">Запомнить</button>
          ${s.music_folder?`<button class="chip" onclick="useRekordbox()">Вернуть rekordbox</button>`:''}
        </div>
        <div class="meta" id="folder-note"></div>
      </div>

      <div class="card">
        <div class="label">подготовка</div>
        <div class="steps-grid">
          ${STEPS.map(step=>`
            <div class="step">
              <div class="body">
                <div class="t">${step.title}</div>
                <div class="a" style="white-space:normal">${step.why}</div>
              </div>
              <button class="chip ${busy?'':'on'}" ${busy?'disabled':''}
                      onclick="startJob('${step.name}')">Запустить</button>
            </div>`).join('')}
        </div>
        <div class="chips" style="margin:14px 0 0">
          <button class="chip ${busy?'':'on'}" ${busy?'disabled':''}
                  onclick="startJob('setup')">Сделать всё сразу</button>
          <button class="chip" ${busy?'disabled':''}
                  onclick="startJob('analyze', true)">Разобрать заново</button>
        </div>
        <div id="job"></div>
      </div>

      <div class="card"><div class="label">что уже посчитано</div>
        <div class="grid2">
          <div class="stat"><div class="v">${s.counts.playable}</div><div class="k">треков в подборе</div></div>
          <div class="stat"><div class="v">${s.counts.with_key}</div><div class="k">с тональностью</div></div>
          <div class="stat"><div class="v">${s.analysis.total}</div><div class="k">со структурой</div></div>
          <div class="stat"><div class="v">${s.index?'есть':'нет'}</div><div class="k">отпечатки</div></div>
        </div>
        ${s.skipped.length?`<div style="margin-top:14px">
          ${s.skipped.map(x=>`<div class="cue-row"><span>${esc(x.reason)}</span>
            <span class="num dimmed" style="margin-left:auto">${x.count}</span></div>`).join('')}
        </div>`:''}
      </div>`;
    drawJob(job);
  };

  window.startJob = async (name, force)=>{
    const folder = name==='scan' && $('#folder-path') ? $('#folder-path').value.trim() : '';
    const p = new URLSearchParams({name});
    if(force) p.set('force','1');
    if(folder) p.set('folder', folder);
    await fetch('/api/job?'+p, {method:'POST'});
    await draw();
    watchJob();
  };
  window.useFolder = async ()=>{
    const path = $('#folder-path').value.trim();
    const r = await (await fetch('/api/music-folder?path='+encodeURIComponent(path),
                                 {method:'POST'})).json();
    $('#folder-note').textContent = r.ok
      ? 'Запомнил. Теперь нажми «Прочитать коллекцию».' : r.error;
    if(r.ok) setTimeout(draw, 900);
  };
  window.useRekordbox = async ()=>{
    await fetch('/api/music-folder?path=', {method:'POST'});
    draw();
  };
  /* Родное окно выбора папки есть только внутри приложения. В браузере путь
     вписывают руками — поле для этого никуда не делось. */
  window.pickFolder = async ()=>{
    const bridge = window.pywebview && window.pywebview.api;
    if(!bridge || !bridge.pick_folder){
      $('#folder-note').textContent =
        'Выбор папки окном работает в приложении. Здесь впиши путь в поле слева.';
      return;
    }
    const chosen = await bridge.pick_folder();
    if(chosen){ $('#folder-path').value = chosen; useFolder(); }
  };

  await draw();
  if((await api('/api/job')).running) watchJob();
}

function drawJob(job){
  const box = $('#job');
  if(!box) return;
  if(!job.name){ box.innerHTML = ''; return; }
  const bar = job.total > 0
    ? `<div class="bar-track"><i style="width:${job.percent}%"></i></div>
       <div class="meta num">${job.done} из ${job.total} · ${job.percent}%</div>`
    : (job.running ? '<div class="bar-track indefinite"><i></i></div>' : '');
  box.innerHTML = `
    <div class="job ${job.error?'bad':(job.running?'busy':'done')}">
      <div class="drill-head">
        <span class="t">${esc(job.title)}</span>
        <span class="badge ${job.error?'bad':(job.running?'warn':'ok')}">
          ${job.error?'ошибка':(job.running?'идёт':'готово')}</span>
        <span class="num dimmed" style="margin-left:auto">${job.elapsed} с</span>
      </div>
      ${job.running?`<div class="meta">${esc(job.text)}</div>`:''}
      ${bar}
      ${job.error?`<div class="issue bad">${esc(job.error)}
        ${job.hint?`<div class="adv">${esc(job.hint)}</div>`:''}</div>`:''}
      ${(job.lines||[]).map(l=>`<div class="meta">${esc(l)}</div>`).join('')}
      ${(job.warnings||[]).map(w=>`<div class="issue warn">${esc(w)}</div>`).join('')}
    </div>`;
}

/* Пока работа идёт, спрашиваем ход раз в секунду. Как закончилась — обновляем
   цифры на экране: они только что изменились. */
function watchJob(){
  if(timer) clearInterval(timer);
  timer = setInterval(async ()=>{
    let job;
    try{ job = await api('/api/job'); }catch(e){ return; }
    drawJob(job);
    if(!job.running){
      clearInterval(timer); timer = null;
      const screen = location.hash.slice(1).split('/')[0];
      if(screen === 'data') viewData();
      if(screen === 'wizard') viewWizard();
    }
  }, 1000);
}

/* ---------- Подписка ---------- */

async function viewPlans(){
  const draw = async ()=>{
    const l = await api('/api/licence');
    const money = p => p.price ? `$${p.price.toFixed(0)}` : 'бесплатно';

    $('#view').innerHTML = `<h1>Подписка</h1>
      <p class="sub">Текущий тариф и что входит в каждый</p>

      <div class="card accent">
        <div class="tag folder" style="margin-bottom:8px">активный тариф</div>
        <div class="now-title">${esc(l.plan.title)}</div>
        <div class="meta">${esc(l.plan.tagline)}</div>
        <div class="readout" style="margin-top:14px">
          <span><i>стоимость:</i>${money(l.plan)}${l.plan.price?' / мес':''}</span>
          ${l.key?`<span><i>ключ:</i>${esc(l.key)}</span>`:''}
          <span><i>открыто:</i>${l.features.filter(f=>f.open).length} из ${l.features.length}</span>
        </div>
      </div>

      <div class="plans">
        ${l.plans.map(p=>`
          <div class="card plan ${p.current?'current':''}">
            <div class="plan-head">
              <div>
                <div class="plan-title">${esc(p.title)}</div>
                <div class="meta" style="margin:2px 0 0">${esc(p.tagline)}</div>
              </div>
              <div class="plan-price">${money(p)}${p.price?`<span>/мес</span>`:''}</div>
            </div>
            ${p.adds.length?`<div class="plan-adds">
              ${p.adds.map(a=>`
                <div class="cue-row">
                  <span class="cue-dot" style="background:${a.open?'var(--go)':'var(--line)'}"></span>
                  <span>${esc(a.title)}
                    <div class="a dimmed" style="white-space:normal;font-size:11px">${esc(a.why)}</div>
                  </span>
                </div>`).join('')}
            </div>`:''}
            ${p.current?`<div class="plan-mark">это твой тариф</div>`:''}
          </div>`).join('')}
      </div>

      <div class="card">
        <div class="label">ключ</div>
        <div class="chips" style="margin:0 0 4px">
          <input class="search" id="plan-key" style="flex:1 1 260px;margin:0"
                 placeholder="RBM-XXXX-XXXX-XXXX" value="${esc(l.key||'')}">
          <button class="chip on" onclick="applyPlanKey()">Применить</button>
          ${l.key?`<button class="chip" onclick="dropPlanKey()">Убрать</button>`:''}
        </div>
        <div class="meta" id="plan-note"></div>
        <div class="meta">Оплата и выдача ключей происходят вне программы:
          встроенного приёма платежей нет, платёжные данные она не отправляет,
          не принимает и не хранит.</div>
      </div>

      <div class="card">
        <div class="label">честно про защиту</div>
        <p style="margin:0">Её нет. Программа стоит на твоём компьютере, проверка ключа
          идёт там же, и обойти её может любой, кто откроет исходники. Ключ подтверждает
          оплату, а не запирает дверь.</p>
        <div class="meta">Всё, что работало бесплатно, бесплатным и остаётся:
          переносить в платное то, чем ты уже пользовался, никто не будет.</div>
      </div>`;
  };

  window.applyPlanKey = async ()=>{
    const key = $('#plan-key').value.trim();
    const r = await (await fetch('/api/licence?key='+encodeURIComponent(key),
                                 {method:'POST'})).json();
    $('#plan-note').textContent = r.ok ? 'Готово.' : r.error;
    if(r.ok) setTimeout(draw, 700);
  };
  window.dropPlanKey = async ()=>{
    await fetch('/api/licence?key=', {method:'POST'});
    draw();
  };
  await draw();
}

/* ---------- О программе ---------- */

async function viewAbout(){
  const [a, upd] = await Promise.all([api('/api/about'), api('/api/updates')]);

  $('#view').innerHTML = `<h1>О программе</h1>
    <p class="sub">Версия, история обновлений и юридические документы</p>

    <div class="about">
      <div class="card about-card">
        <img class="about-icon" alt="" src="/api/icon">
        <div class="about-name">rbmate</div>
        <div class="num" style="color:var(--brand)">v${esc(a.version)}</div>
        <div class="cue-row"><span>Сборка</span>
          <span class="num" style="margin-left:auto">${esc(a.build)}</span></div>
        <div class="cue-row"><span>Платформа</span>
          <span class="num" style="margin-left:auto">${esc(a.platform)}</span></div>
        <div class="meta" style="text-align:center">${esc(a.copyright)}</div>
      </div>

      <div>
        <div class="card">
          <div class="label">обновления приложения</div>
          <div class="chips" style="margin:0 0 12px">
            <button class="chip ${upd.enabled?'on':''}" onclick="toggleUpd(${upd.enabled?0:1})">
              проверка ${upd.enabled?'включена':'выключена'}</button>
            ${upd.enabled?`<button class="chip" onclick="askUpd()">Проверить сейчас</button>`:''}
          </div>
          <div class="meta" id="about-upd" style="margin:0 0 14px"></div>
          <!-- Адрес виден всегда. Без него «не удалось связаться с сервером
               обновлений» не говорит ничего: непонятно, сеть виновата или
               адрес. Он же подсказывает, что проверять в настройках. -->
          <div class="meta dimmed" style="margin:0 0 14px;word-break:break-all">
            проверяем по адресу: ${esc(upd.url||'')}</div>
          ${a.releases.map((r,i)=>`
            <div class="release ${i===0?'latest':''}">
              <div class="release-head">
                <span class="num">v${esc(r.version)}</span>
                ${i===0?'<span class="tag folder">последнее</span>':''}
                <span class="dimmed num" style="margin-left:auto">${esc(r.date)}</span>
              </div>
              <ul class="release-notes">
                ${r.notes.map(n=>`<li>${esc(n)}</li>`).join('')}
              </ul>
            </div>`).join('')}
        </div>

        <div class="card">
          <div class="label">юридическая информация</div>
          <div class="docs">
            ${a.documents.map(d=>`
              <button class="doc-link" onclick="location.hash='doc/${d.name}'">
                <span>${esc(d.title)}</span>
                <svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>
              </button>`).join('')}
          </div>
        </div>
      </div>
    </div>`;

  window.toggleUpd = async on=>{ await fetch('/api/updates?on='+on,{method:'POST'}); viewAbout(); };
  window.askUpd = async ()=>{
    $('#about-upd').textContent = 'спрашиваю…';
    const r = await api('/api/updates?check=1');
    $('#about-upd').textContent = r.error ? r.error
      : (r.newer ? `Есть новая версия: ${r.latest} (у тебя ${r.current})`
                 : `У тебя последняя версия, ${r.current}`);
  };
}

/* Документ целиком: политика или условия. */
async function viewDocument(name){
  const d = await api('/api/document?name='+encodeURIComponent(name||'privacy'));
  $('#view').innerHTML = `
    <button class="back" onclick="location.hash='about'">
      <svg viewBox="0 0 24 24" style="width:16px;height:16px"><path d="M14 6l-6 6 6 6"/></svg>
      к сведениям о программе</button>
    <div class="card doc">${markdown(d.text)}</div>`;
}

/* ---------- Служебная панель ----------
   Она же «админка». Сервера нет, учётных записей нет, администрировать некого —
   зато надо уметь посмотреть, всё ли на месте, и починить не выходя из окна. */

async function viewService(){
  const draw = async ()=>{
    const [s, lic, upd] = await Promise.all([
      api('/api/service'), api('/api/licence'), api('/api/updates')]);

    $('#view').innerHTML = `<h1>Служебная панель</h1>
      <p class="sub">Состояние программы, лицензия, обновления и данные на диске</p>

      <div class="card">
        <div class="label">проверки</div>
        ${s.checks.map(c=>`
          <div class="cue-row">
            <span class="cue-dot" style="background:${c.ok?'var(--go)':'var(--warn)'}"></span>
            <span>${esc(c.name)}</span>
            <span class="dimmed" style="margin-left:auto;text-align:right">${esc(c.text)}</span>
          </div>`).join('')}
        <div class="meta">Версия ${esc(s.version)}</div>
      </div>

      <div class="two">
        <div class="card">
          <div class="label">что посчитано</div>
          <div class="cue-row"><span>Треков в подборе</span>
            <span class="num" style="margin-left:auto">${s.counts.playable}</span></div>
          <div class="cue-row"><span>Со структурой</span>
            <span class="num" style="margin-left:auto">${s.analysis.total}</span></div>
          <div class="cue-row"><span>С разметкой голоса</span>
            <span class="num" style="margin-left:auto">${s.analysis.with_vocals}</span></div>
          <div class="cue-row"><span>Записанных сессий</span>
            <span class="num" style="margin-left:auto">${s.sessions}</span></div>
        </div>
        <div class="card">
          <div class="label">на диске</div>
          ${s.storage.map(x=>`
            <div class="cue-row">
              <span>${esc(x.title)}<div class="a dimmed" style="white-space:normal;font-size:11px">${esc(x.path)}</div></span>
              <span class="num" style="margin-left:auto">${esc(x.size)}</span>
            </div>`).join('')}
        </div>
      </div>

      <div class="card">
        <div class="label">лицензия</div>
        <div class="cue-row">
          <span class="cue-dot" style="background:${lic.paid?'var(--go)':'var(--dim)'}"></span>
          <span>${lic.paid?'Платная версия':'Бесплатная версия'}</span>
          ${lic.key?`<span class="num dimmed" style="margin-left:auto">${esc(lic.key)}</span>`:''}
        </div>
        <div class="chips" style="margin:12px 0 4px">
          <input class="search" id="lic-key" style="flex:1 1 260px;margin:0"
                 placeholder="RBM-XXXX-XXXX-XXXX" value="${esc(lic.key||'')}">
          <button class="chip on" onclick="saveLicence()">Применить</button>
          ${lic.key?`<button class="chip" onclick="clearLicence()">Убрать ключ</button>`:''}
        </div>
        <div class="meta" id="lic-note"></div>
        <div class="tips" style="margin-top:14px">
          ${lic.features.map(f=>`
            <div class="tip">
              <span class="n" style="${f.open?'':'color:var(--dim)'}">${f.open?'✓':'•'}</span>
              <span><b style="color:var(--ink)">${esc(f.title)}</b>
                <span class="tag" style="margin-left:6px">${f.free?'бесплатно':'платно'}</span>
                <div style="margin-top:3px">${esc(f.why)}</div></span>
            </div>`).join('')}
        </div>
        <div class="meta">Ключ подтверждает покупку, а не запирает дверь: программа
          стоит на твоём компьютере, и проверка идёт там же. Делать вид, что это
          защита, было бы враньём.</div>
      </div>

      <div class="card">
        <div class="label">обновления</div>
        <div class="cue-row">
          <span>Проверять новую версию</span>
          <button class="chip ${upd.enabled?'on':''}" style="margin-left:auto"
                  onclick="toggleUpdates(${upd.enabled?0:1})">
            ${upd.enabled?'включено':'выключено'}</button>
        </div>
        ${upd.enabled?`<div class="chips" style="margin:10px 0 0">
          <button class="chip" onclick="checkUpdates()">Проверить сейчас</button>
        </div>`:''}
        <div class="meta" id="upd-note">${upd.error?esc(upd.error):(
          upd.checked ? (upd.newer
            ? `Есть новая версия: ${esc(upd.latest)} (у тебя ${esc(upd.current)})`
            : `У тебя последняя версия, ${esc(upd.current)}`) : '')}</div>
        <div class="meta">Это единственное место, где программа выходит в интернет.
          Запрашивается только номер версии. Ничего о тебе, твоей коллекции и твоих
          сетах не отправляется, и сама себя программа не подменяет.</div>
      </div>

      <div class="card">
        <div class="label">удалить мои данные</div>
        <div class="meta" style="margin-top:0">Сотрёт настройки, кэш коллекции и
          отпечатки. Коллекция rekordbox не пострадает: программа открывала её
          только на чтение. Отменить нельзя — разбор коллекции придётся повторить.</div>
        <div class="chips" style="margin:12px 0 0">
          <input class="search" id="forget-word" style="flex:1 1 200px;margin:0"
                 placeholder="впиши слово: удалить">
          <button class="chip" style="border-color:var(--stop);color:var(--stop)"
                  onclick="forgetAll()">Удалить</button>
        </div>
        <div class="meta" id="forget-note"></div>
      </div>`;
  };

  window.saveLicence = async ()=>{
    const key = $('#lic-key').value.trim();
    const r = await (await fetch('/api/licence?key='+encodeURIComponent(key),
                                 {method:'POST'})).json();
    $('#lic-note').textContent = r.ok ? 'Готово.' : r.error;
    if(r.ok) setTimeout(draw, 700);
  };
  window.clearLicence = async ()=>{
    await fetch('/api/licence?key=', {method:'POST'});
    draw();
  };
  window.toggleUpdates = async on=>{
    await fetch('/api/updates?on='+on, {method:'POST'});
    draw();
  };
  window.checkUpdates = async ()=>{
    $('#upd-note').textContent = 'спрашиваю…';
    const r = await api('/api/updates?check=1');
    $('#upd-note').textContent = r.error ? r.error
      : (r.newer ? `Есть новая версия: ${r.latest} (у тебя ${r.current})`
                 : `У тебя последняя версия, ${r.current}`);
  };
  window.forgetAll = async ()=>{
    const word = $('#forget-word').value;
    const r = await (await fetch('/api/forget?confirm='+encodeURIComponent(word),
                                 {method:'POST'})).json();
    $('#forget-note').textContent = r.ok
      ? `Удалено файлов: ${r.removed.length}. Закрой и открой программу заново.`
      : (r.error || ('не удалось: ' + (r.failed||[]).join('; ')));
  };

  await draw();
}

/* ---------- Конфиденциальность ---------- */
async function viewPrivacy(){
  $('#view').innerHTML = '<div class="empty">открываю…</div>';
  const d = await api('/api/privacy');
  $('#view').innerHTML = `<div class="doc">${markdown(d.text||'')}</div>`;
}

/* Крошечный разбор разметки: политике хватает заголовков, списков и таблицы.
   Тащить библиотеку ради одного документа не стоит. */
function markdown(text){
  const rows = [];
  let out = '', inList = false, inTable = false;
  for(const raw of text.split('\n')){
    const line = raw.trimEnd();
    const close = ()=>{ if(inList){ out+='</ul>'; inList=false; }
                        if(inTable){ out+='</tbody></table>'; inTable=false; } };
    if(!line){ close(); continue; }
    if(line.startsWith('# ')){ close(); out+=`<h1>${esc(line.slice(2))}</h1>`; continue; }
    if(line.startsWith('## ')){ close(); out+=`<h2>${esc(line.slice(3))}</h2>`; continue; }
    if(line.startsWith('|')){
      const cells = line.split('|').slice(1,-1).map(c=>c.trim());
      if(cells.every(c=>/^-+$/.test(c))) continue;
      if(!inTable){ out+=`<table><thead><tr>${cells.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>`;
                    inTable=true; continue; }
      out+=`<tr>${cells.map(c=>`<td>${inline(c)}</td>`).join('')}</tr>`;
      continue;
    }
    if(line.startsWith('- ') || /^\d+\. /.test(line)){
      if(!inList){ out+='<ul>'; inList=true; }
      out+=`<li>${inline(line.replace(/^(- |\d+\. )/,''))}</li>`;
      continue;
    }
    close();
    out+=`<p>${inline(line)}</p>`;
  }
  if(inList) out+='</ul>';
  if(inTable) out+='</tbody></table>';
  return out;
}
const inline = s => esc(s)
  .replace(/`([^`]+)`/g, '<code>$1</code>')
  .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');

/* ---------- Первый запуск ----------

   Один экран вместо путешествия по двум. Раньше источник музыки жил на «Данных»,
   а выбор звукового входа — в «Настройках», и человек, открывший программу
   впервые, не знал ни про то, ни про другое.

   Шаги показывают правду, а не «нажимал ли ты кнопку»: источник выбран всегда,
   коллекция готова, если есть треки для подбора, вход выбран, если он записан.
   Поэтому мастер можно открыть второй раз, и он не соврёт. */

async function viewWizard(){
  const draw = async ()=>{
    const [w, job] = await Promise.all([api('/api/wizard'), api('/api/job')]);
    const busy = job.running;
    const mark = ok => ok
      ? '<span class="badge ok">готово</span>'
      : '<span class="badge warn">нужно сделать</span>';

    const done = [w.source.kind!==null, w.collection.ready, w.listening.ready]
      .filter(Boolean).length;

    $('#view').innerHTML = `<h1>Первый запуск</h1>
      <p class="sub">Три шага. Делаются один раз, дальше программа просто работает.</p>

      <div class="card">
        <div class="drill-head">
          <span class="t">Шаг 1. Откуда брать музыку</span>
          <span style="margin-left:auto">${mark(true)}</span>
        </div>
        <div class="meta">Сейчас: <b>${w.source.folder ? esc(w.source.folder) : 'из rekordbox'}</b></div>
        <div class="meta" style="margin-top:6px">${w.source.folder
          ? 'Программа разберёт файлы сама: темп, тональность, энергия.'
          : 'rekordbox уже всё посчитал, его данные точнее. Перед чтением его надо закрыть.'}</div>
        <div class="chips" style="margin:12px 0 0">
          <input class="search" id="wz-path" style="flex:1 1 300px;margin:0"
                 placeholder="D:\\Музыка" value="${esc(w.source.folder||'')}">
          <button class="chip" onclick="wzPick()">Выбрать папку…</button>
          <button class="chip on" onclick="wzUseFolder()">Взять из папки</button>
          ${w.source.folder?'<button class="chip" onclick="wzUseRekordbox()">Вернуть rekordbox</button>':''}
        </div>
        <div class="meta" id="wz-note"></div>
      </div>

      <div class="card">
        <div class="drill-head">
          <span class="t">Шаг 2. Подготовить коллекцию</span>
          <span style="margin-left:auto">${mark(w.collection.ready)}</span>
        </div>
        <div class="meta">Прочитать треки, разобрать структуру и собрать отпечатки,
          по которым программа узнаёт музыку на слух. Несколько минут на сотни треков.</div>
        <div class="grid2" style="margin-top:12px">
          <div class="stat"><div class="v">${w.collection.playable}</div><div class="k">треков в подборе</div></div>
          <div class="stat"><div class="v">${w.collection.index?'есть':'нет'}</div><div class="k">отпечатки</div></div>
        </div>
        <div class="chips" style="margin:12px 0 0">
          <button class="chip ${busy?'':'on'}" ${busy?'disabled':''}
                  onclick="wzPrepare()">${w.collection.ready?'Обновить':'Подготовить'}</button>
        </div>
        <div id="job"></div>
      </div>

      <div class="card">
        <div class="drill-head">
          <span class="t">Шаг 3. Что слушать</span>
          <span style="margin-left:auto">${mark(w.listening.ready)}</span>
        </div>
        <div class="meta">Программа слушает то, что звучит на компьютере, и узнаёт трек.
          Нужен вход-петля: обычно он называется «Стерео микшер».</div>
        ${w.devices.length?`<div class="chips" style="margin:12px 0 0">${w.devices.map(dv=>
          `<button class="chip ${dv.chosen?'on':''}" onclick="wzDevice(${dv.id})">
            ${dv.suggested&&!dv.chosen?'★ ':''}${esc(dv.name)}</button>`).join('')}</div>
          <div class="meta">Звёздочкой отмечено то, что похоже на петлю звука.</div>`
        :'<div class="muted" style="margin-top:12px">Список входов недоступен: '
         +'не установлена библиотека звука.</div>'}
      </div>

      <div class="card">
        <div class="drill-head">
          <span class="t">${done>=3?'Всё готово':'Пройдено шагов: '+done+' из 3'}</span>
        </div>
        <div class="meta">${done>=3
          ? 'Можно включать музыку и открывать «Сейчас».'
          : 'Незаконченные шаги можно доделать позже — мастер откроется из «Настроек».'}</div>
        <div class="chips" style="margin:12px 0 0">
          <button class="chip on" onclick="wzFinish()">Начать работу</button>
          <button class="chip" onclick="wzFinish(true)">Больше не показывать</button>
        </div>
      </div>`;
    drawJob(job);
  };

  window.wzUseFolder = async ()=>{
    const path = $('#wz-path').value.trim();
    const r = await (await fetch('/api/music-folder?path='+encodeURIComponent(path),
                                 {method:'POST'})).json();
    $('#wz-note').textContent = r.ok ? 'Запомнил. Теперь шаг 2.' : r.error;
    if(r.ok) setTimeout(draw, 700);
  };
  window.wzUseRekordbox = async ()=>{
    await fetch('/api/music-folder?path=', {method:'POST'});
    draw();
  };
  window.wzPick = async ()=>{
    const bridge = window.pywebview && window.pywebview.api;
    if(!bridge || !bridge.pick_folder){
      $('#wz-note').textContent =
        'Выбор папки окном работает в приложении. Здесь впиши путь в поле слева.';
      return;
    }
    const chosen = await bridge.pick_folder();
    if(chosen){ $('#wz-path').value = chosen; wzUseFolder(); }
  };
  window.wzPrepare = async ()=>{
    const folder = $('#wz-path') ? $('#wz-path').value.trim() : '';
    const p = new URLSearchParams({name:'setup'});
    if(folder) p.set('folder', folder);
    await fetch('/api/job?'+p, {method:'POST'});
    await draw();
    watchJob();
  };
  window.wzDevice = async id=>{
    await fetch('/api/device?id='+id, {method:'POST'});
    draw();
  };
  window.wzFinish = async ()=>{
    await fetch('/api/wizard?done=1', {method:'POST'});
    location.hash = 'live';
  };

  await draw();
  if((await api('/api/job')).running) watchJob();
}

/* ---------- Настройки ---------- */
async function viewSettings(){
  const s = await api('/api/settings');
  const devices = await api('/api/devices');
  window.pickLang = async value=>{
    await fetch('/api/language?value='+value, {method:'POST'});
    // Перезагрузка целиком: перевод подставляется в страницу на сервере, и
    // перерисовать один экран недостаточно — надписи живут по всей разметке.
    location.reload();
  };
  window.pickDevice = async id=>{
    await fetch('/api/device?id='+id,{method:'POST'});
    viewSettings();
  };
  $('#view').innerHTML = `<h1>Настройки</h1>
    <p class="sub">Что программа знает о твоей музыке</p>
    <div class="grid2">
      <div class="stat"><div class="v">${s.counts.playable}</div><div class="k">треков в подборе</div></div>
      <div class="stat"><div class="v">${s.counts.with_key}</div><div class="k">с тональностью</div></div>
      <div class="stat"><div class="v">${s.analysis.total}</div><div class="k">со структурой</div></div>
      <div class="stat"><div class="v">${s.analysis.with_vocals}</div><div class="k">с разметкой голоса</div></div>
    </div>
    ${s.skipped.length?`<div class="card" style="margin-top:16px">
      <div class="label">скрыто из подбора</div>
      ${s.skipped.map(x=>`<div class="cue-row"><span>${esc(x.reason)}</span>
        <span class="num dimmed" style="margin-left:auto">${x.count}</span></div>`).join('')}
      </div>`:''}
    <div class="two" style="margin-top:16px">
      <div class="card">
        <div class="label">откуда музыка</div>
        <div>${s.music_folder?esc(s.music_folder):'из rekordbox'}</div>
        <div class="meta">Сменить источник можно в меню программы,
          пункт «Прочитать мою коллекцию».</div>
      </div>
      <div class="card">
        <div class="label">из каких папок подбирать</div>
        <div class="chips" id="folders"></div>
        <div class="meta" id="folders-note"></div>
      </div>
    </div>
    <div class="card">
      <div class="label">что слушать</div>
      ${devices.length?`<div class="chips">${devices.map(dv=>
        `<button class="chip ${dv.chosen?'on':''}" onclick="pickDevice(${dv.id})">
          ${dv.suggested&&!dv.chosen?'★ ':''}${esc(dv.name)}</button>`).join('')}</div>
        <div class="meta">Звёздочкой отмечено то, что похоже на петлю звука —
          обычно нужно именно оно.</div>`
      :'<div class="muted">Список входов недоступен</div>'}
    </div>
    <div class="card">
      <div class="label">язык интерфейса</div>
      <div class="chips">
        <button class="chip ${s.language!=='en'?'on':''}" onclick="pickLang('ru')">Русский</button>
        <button class="chip ${s.language==='en'?'on':''}" onclick="pickLang('en')">English</button>
      </div>
      <div class="meta">Язык запоминается в настройках, а не в браузере: окно
        программы и планшет показывают одно и то же.</div>
    </div>
    <div class="card">
      <div class="label">веса подбора</div>
      ${Object.entries(s.weights).map(([k,v])=>`<div class="cue-row"><span>${esc(k)}</span>
        <span class="num" style="margin-left:auto;color:var(--brand)">${v}</span></div>`).join('')}
      <div class="meta">Правятся в файле настроек. Признаки, под которые нет данных,
        отключаются сами, а их вес уходит остальным.</div>
    </div>
    <div class="card">
      <div class="label">о программе</div>
      <div class="cue-row"><span>Мастер первого запуска: источник, коллекция, звук</span>
        <button class="chip" style="margin-left:auto"
                onclick="location.hash='wizard'">Открыть</button></div>
      <div class="cue-row"><span>Данные и подготовка коллекции</span>
        <button class="chip" style="margin-left:auto"
                onclick="location.hash='data'">Открыть</button></div>
      <div class="cue-row"><span>Политика конфиденциальности</span>
        <button class="chip" style="margin-left:auto"
                onclick="location.hash='privacy'">Прочитать</button></div>
      <div class="cue-row"><span>Служебная панель: лицензия, обновления, данные</span>
        <button class="chip" style="margin-left:auto"
                onclick="location.hash='service'">Открыть</button></div>
      <div class="meta">Программа работает на твоём компьютере и никуда ничего не
        отправляет. Подробности — в политике.</div>
    </div>`;
  drawFolders();
}

document.querySelectorAll('nav button').forEach(b=>
  b.onclick = ()=>{ location.hash = b.dataset.go; });
window.addEventListener('hashchange', route);

/* Первый запуск начинается с мастера, а не с пустого экрана «Сейчас».
   Условие «нет адреса» важно: если человек пришёл по ссылке на конкретный
   экран, уводить его оттуда нельзя. Ошибку проверки глотаем — не открыть
   программу вовсе было бы хуже, чем не показать мастер. */
(async ()=>{
  if(!location.hash){
    try{
      const w = await api('/api/wizard');
      if(!w.done){ location.hash = 'wizard'; return; }
    }catch(e){}
  }
  route();
})();
</script>
</body>
</html>
"""


def page_html(language: str = "ru") -> str:
    """Страница в том виде, в каком её отдают браузеру.

    Пока программа бесплатна целиком (`licence.EVERYTHING_FREE`), пункт
    «Подписка» из бокового меню убирается: экран, который предлагает купить то,
    что и так открыто, только сбивает с толку. Сам экран никуда не делся и
    вернётся вместе с флагом.

    Считается один раз при первом обращении, а не на каждый запрос: страница
    весит больше сотни килобайт, и резать её заново по десять раз в секунду
    незачем.
    """
    from . import i18n, licence

    page = PAGE
    if licence.EVERYTHING_FREE:
        # Убираем и кнопку, и сам маршрут: иначе экран с тарифами открывался бы
        # по адресу, набранному руками, и обещал бы купить то, что уже отдано.
        page = page.replace(PLANS_BUTTON, "").replace(PLANS_ROUTE, "")
    return i18n.translate(page, language)


class Handler(BaseHTTPRequestHandler):
    """Маршруты: страница и данные для неё."""

    state: SharedState
    backend: Backend
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802 — имя задано базовым классом
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        def arg(name: str, default: str = "") -> str:
            return query.get(name, [default])[0]

        def number(name: str) -> float | None:
            raw = arg(name)
            try:
                return float(raw) if raw else None
            except ValueError:
                return None

        routes = {
            "/api/state": lambda: self.state.snapshot(),
            "/api/tracks": lambda: self.backend.library(
                query=arg("q"), playlist=arg("playlist"), camelot=arg("camelot"),
                bpm_min=number("bpm_min"), bpm_max=number("bpm_max"),
                offset=int(arg("offset", "0") or 0),
            ),
            "/api/facets": lambda: self.backend.facets(),
            "/api/track": lambda: self.backend.track(arg("id")),
            "/api/sessions": lambda: self.backend.sessions(),
            "/api/session": lambda: self.backend.session(int(arg("id", "0") or 0)),
            "/api/settings": lambda: self.backend.settings(),
            "/api/devices": lambda: self.backend.devices(),
            "/api/wizard": lambda: self.backend.wizard(),
            "/api/folders": lambda: self.backend.folders(),
            "/api/job": lambda: self.backend.job_status(),
            "/api/privacy": lambda: self.backend.privacy(),
            "/api/service": lambda: self.backend.service(),
            "/api/licence": lambda: self.backend.licence(),
            "/api/updates": lambda: self.backend.updates(arg("check") == "1"),
            "/api/about": lambda: self.backend.about(),
            "/api/document": lambda: self.backend.document(arg("name")),
        }

        # Двоичное отдаём мимо JSON: обложка это jpeg, а волна — упакованные байты,
        # и заворачивать их в текст значило бы раздуть каждый вчетверо.
        if parsed.path == "/api/icon":
            # Иконка приложения для экрана «О программе». Лежит внутри пакета,
            # поэтому одинаково находится и в исходниках, и в собранном виде.
            from .app import icon_path

            path = icon_path()
            if path is None:
                self.send_error(404)
            else:
                self._send(path.read_bytes(), "image/x-icon", cache_seconds=3600)
            return
        if parsed.path == "/api/art":
            art = self.backend.art(arg("id"))
            if art is None:
                self.send_error(404)
            else:
                self._send(art, "image/jpeg", cache_seconds=3600)
            return
        if parsed.path == "/api/wave":
            wave = self.backend.wave(arg("id"))
            if wave is None:
                self.send_error(404)
            else:
                self._send(wave, "application/octet-stream", cache_seconds=3600)
            return

        if parsed.path in routes:
            try:
                from . import i18n

                answer = i18n.translate_payload(
                    routes[parsed.path](), self.backend.config.language
                )
                body = json.dumps(answer, ensure_ascii=False)
            except Exception as exc:  # интерфейс не должен падать белым экраном
                logger.exception("ошибка в %s", parsed.path)
                body = json.dumps({"error": str(exc)}, ensure_ascii=False)
            self._send(body.encode("utf-8"), "application/json; charset=utf-8")
        elif parsed.path in ("/", "/index.html"):
            language = self.backend.config.language
            self._send(
                page_html(language).encode("utf-8"), "text/html; charset=utf-8"
            )
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/api/device":
            value = query.get("id", [""])[0]
            from .config import save_config

            self.backend.config.input_device = value or None
            save_config(self.backend.config)
            self._send(b'{"ok":true}', "application/json; charset=utf-8")
        elif parsed.path == "/api/job":
            result = self.backend.start_job(
                query.get("name", [""])[0],
                folder=query.get("folder", [""])[0],
                force=query.get("force", [""])[0] == "1",
            )
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/licence":
            result = self.backend.set_licence(
                query.get("key", [""])[0], query.get("owner", [""])[0]
            )
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/updates":
            result = self.backend.set_updates(query.get("on", [""])[0] == "1")
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/forget":
            result = self.backend.forget_everything(query.get("confirm", [""])[0])
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/language":
            result = self.backend.set_language(query.get("value", [""])[0])
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/wizard":
            result = self.backend.finish_wizard(query.get("done", ["1"])[0] != "0")
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/music-folder":
            result = self.backend.set_music_folder(query.get("path", [""])[0])
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        elif parsed.path == "/api/folders":
            raw = query.get("names", [""])[0]
            names = [name for name in raw.split("\n") if name.strip()]
            result = self.backend.set_folders(names)
            if self.state.assistant is not None:
                self.state.assistant.set_folders(self.backend.config.mix_folders)
            self._send(
                json.dumps(result, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )
        else:
            self.send_error(404)

    def _send(self, body: bytes, content_type: str, cache_seconds: int = 0) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # Обложки и волны за сет не меняются, а весят килобайты: пусть браузер
        # держит их у себя, а не тянет заново на каждой смене трека.
        self.send_header(
            "Cache-Control",
            f"max-age={cache_seconds}" if cache_seconds else "no-store",
        )
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        # Страница опрашивает сервер раз в секунду и залила бы консоль.
        logger.debug(fmt, *args)


def make_server(
    state: SharedState, backend: Backend, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT
) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"state": state, "backend": backend})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def serve_in_background(
    state: SharedState, backend: Backend, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    server = make_server(state, backend, host, port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def updater(state: SharedState, assistant: Assistant):  # type: ignore[no-untyped-def]
    """Обработчик, который слушатель вызывает после каждого опознания."""

    def on_update(listener_state: ListenerState) -> None:
        advice = assistant.advise(
            listener_state.playing,
            listener_state.also_playing,
            level=listener_state.level,
        )
        state.update(advice, listener_state)

    return on_update
