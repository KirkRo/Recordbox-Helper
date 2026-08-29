"""Превращение сырых данных анализа rekordbox в признаки, полезные для сведения.

Чистый модуль: на вход разобранный `AnlzData`, на выход числа и точки во времени.
Ни базы, ни файлов, ни аудио.

Основная мысль. Сырые данные говорят «на бите 129 начинается припев». Диджею нужно
другое: «начинай выводить на 3 минуте 12 секундах, у тебя 32 такта запаса, низ
придётся убрать». Здесь происходит этот перевод.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .anlz import CHORUS, INTRO, OUTRO, AnlzData, Phrase
from .scoring import VOCAL_CLASH

BEATS_PER_BAR = 4
# Классическая длина сведения в танцевальной музыке: фраза из 32 тактов.
STANDARD_MIX_BARS = 32
# Если разметки фраз нет, считаем интро и аутро по умолчанию такими.
FALLBACK_INTRO_BARS = 8
FALLBACK_OUTRO_BARS = 16
# Ближе к нулю ставить иглу некуда: это и есть «с самого начала».
CUE_AT_START_SEC = 1.0

# Сколько отсчётов волны в секунде мы храним для рисования. У rekordbox их 150 —
# для экрана это избыток: даже в самом крупном масштабе на секунду приходится
# десяток-другой пикселей. Двадцать хватает с запасом, а места занимает в семь раз
# меньше: 80 байт на секунду, около 16 КБ на трек.
WAVE_RATE_HZ = 20
# Четыре байта на отсчёт: общая высота и три полосы — низ, середина, верх.
WAVE_STRIDE = 4


def pack_wave(
    heights: list[float],
    bands: list[tuple[float, float, float]],
    rate_hz: float,
) -> bytes:
    """Пакует цветную волну в компактный блоб на `WAVE_RATE_HZ` отсчётов в секунду.

    Внутри окна берётся максимум, а не среднее: усреднение съедает пики, и волна
    превращается в ровную колбасу, по которой ничего не видно. Глазу нужен именно
    контур громкости.
    """
    if not heights or rate_hz <= 0:
        return b""

    step = rate_hz / WAVE_RATE_HZ
    if step < 1:
        step = 1.0
    total = int(len(heights) / step)
    out = bytearray(total * WAVE_STRIDE)

    for i in range(total):
        lo = int(i * step)
        hi = max(lo + 1, int((i + 1) * step))
        window = heights[lo:hi]
        if not window:
            continue
        peak = max(window)
        chunk = bands[lo:hi] if lo < len(bands) else []
        if chunk:
            low = max(b[0] for b in chunk)
            mid = max(b[1] for b in chunk)
            high = max(b[2] for b in chunk)
        else:
            low = mid = high = 0.0
        at = i * WAVE_STRIDE
        out[at] = _byte(peak)
        out[at + 1] = _byte(low)
        out[at + 2] = _byte(mid)
        out[at + 3] = _byte(high)
    return bytes(out)


def _byte(value: float) -> int:
    return max(0, min(255, int(round(value * 255))))


def unpack_wave(blob: bytes | None) -> list[tuple[int, int, int, int]]:
    """Разворачивает блоб обратно: (высота, низ, середина, верх), каждое 0..255."""
    if not blob:
        return []
    return [
        (blob[i], blob[i + 1], blob[i + 2], blob[i + 3])
        for i in range(0, len(blob) - WAVE_STRIDE + 1, WAVE_STRIDE)
    ]


def clock(seconds: float | None) -> str:
    """Время на экране деки: м:сс. Один формат на всю программу."""
    if seconds is None:
        return "—"
    seconds = max(0.0, seconds)
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


@dataclass(frozen=True)
class Section:
    """Отрезок трека во времени, посчитанный по сетке битов."""

    start_sec: float
    end_sec: float
    start_beat: int
    bars: int
    kind: str

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass
class TrackAnalysis:
    """Всё, что rbmate знает о структуре одного трека."""

    grid_bpm: float = 0.0
    bar_sec: float = 0.0
    first_downbeat_sec: float = 0.0
    total_bars: int = 0
    duration_sec: float = 0.0

    intro: Section | None = None
    outro: Section | None = None
    sections: list[Section] = field(default_factory=list)

    # Кривые по тактам: общая громкость и три полосы (низ, середина, верх).
    energy_curve: list[float] = field(default_factory=list)
    band_curve: list[tuple[float, float, float]] = field(default_factory=list)
    # Присутствие вокала по тактам. Заполняется отдельным проходом через стемы.
    vocal_curve: list[float] = field(default_factory=list)
    # Цветная волна для рисования, упакованная `pack_wave`. Пустая, если источник
    # её не дал: экран тогда рисует по кривой энергии, только грубее.
    wave: bytes = b""

    mood: int = 0

    @property
    def has_structure(self) -> bool:
        return bool(self.sections) and self.bar_sec > 0

    @property
    def mix_out_sec(self) -> float | None:
        """Где начинать выводить этот трек, если он играет сейчас."""
        if self.outro is not None:
            return self.outro.start_sec
        if self.total_bars and self.bar_sec:
            return max(0.0, self.bar_end_sec(self.total_bars - FALLBACK_OUTRO_BARS))
        return None

    @property
    def mix_in_sec(self) -> float | None:
        """Где у этого трека кончается разгон и начинается основная часть."""
        if self.intro is not None:
            return self.intro.end_sec
        if self.bar_sec:
            return self.bar_end_sec(FALLBACK_INTRO_BARS)
        return None

    @property
    def intro_bars(self) -> int:
        return self.intro.bars if self.intro else FALLBACK_INTRO_BARS

    @property
    def outro_bars(self) -> int:
        return self.outro.bars if self.outro else FALLBACK_OUTRO_BARS

    def blend_start(self, overlap_bars: int) -> float | None:
        """Где начинать наложение, чтобы после него осталось `overlap_bars` тактов.

        Размеченное аутро часто короткое, тактов шесть: rekordbox отмечает им самый
        хвост, где уже нет бочки. Сводить с такого куска новичку нечем. Поэтому
        отступаем от конца на нужное число тактов и садимся на ближайшую границу
        фразы перед этой точкой — так наложение всё равно начнётся музыкально ровно.
        """
        if self.bar_sec <= 0 or self.total_bars <= 0:
            return None

        limit_bar = self.total_bars - overlap_bars
        if limit_bar <= 0:
            return self.first_downbeat_sec

        candidate: float | None = None
        for section in self.sections:
            if self.sec_to_bar(section.start_sec) <= limit_bar:
                candidate = section.start_sec
        return candidate if candidate is not None else self.bar_end_sec(limit_bar)

    def bars_left_after(self, start_sec: float) -> int:
        return max(0, self.total_bars - self.sec_to_bar(start_sec))

    def bar_end_sec(self, bar_index: int) -> float:
        """Время начала такта с номером `bar_index`, считая от нуля."""
        return self.first_downbeat_sec + max(0, bar_index) * self.bar_sec

    def window(self, curve: list[float], start_bar: int, bars: int) -> float:
        """Среднее значение кривой на отрезке из `bars` тактов."""
        if not curve or bars <= 0:
            return 0.0
        lo = max(0, min(start_bar, len(curve) - 1))
        hi = max(lo + 1, min(lo + bars, len(curve)))
        chunk = curve[lo:hi]
        return sum(chunk) / len(chunk) if chunk else 0.0

    def band_window(self, start_bar: int, bars: int, band: int) -> float:
        if not self.band_curve:
            return 0.0
        return self.window([b[band] for b in self.band_curve], start_bar, bars)

    def sec_to_bar(self, seconds: float) -> int:
        if self.bar_sec <= 0:
            return 0
        return max(0, int((seconds - self.first_downbeat_sec) / self.bar_sec))

    # --- усреднения по зонам сведения ---------------------------------
    #
    # «Аутро» здесь это хвост трека, а не фраза с меткой outro. Разметка отмечает
    # аутро самым концом, тактов шесть, а наложение всегда начинается раньше —
    # значит и усреднять надо по тому куску, поверх которого реально будут сводить.

    def tail(self, curve: list[float], bars: int = STANDARD_MIX_BARS) -> float:
        if not curve:
            return 0.0
        return self.window(curve, max(0, len(curve) - bars), bars)

    def outro_energy(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.tail(self.energy_curve, bars)

    def intro_energy(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.window(self.energy_curve, 0, bars)

    def outro_bass(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.tail([b[0] for b in self.band_curve], bars)

    def intro_bass(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.band_window(0, bars, 0)

    def outro_vocal(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.tail(self.vocal_curve, bars)

    def intro_vocal(self, bars: int = STANDARD_MIX_BARS) -> float:
        return self.window(self.vocal_curve, 0, bars)


def downbeat_times(data: AnlzData) -> list[float]:
    """Время каждого такта: биты с номером 1 это сильные доли."""
    return [b.time_sec for b in data.beats if b.number == 1]


def average_bar_seconds(downbeats: list[float]) -> float:
    if len(downbeats) < 2:
        return 0.0
    return (downbeats[-1] - downbeats[0]) / (len(downbeats) - 1)


def phrase_sections(data: AnlzData, duration_sec: float) -> list[Section]:
    """Переводит фразы из битов в секунды и считает длину каждой в тактах."""
    if not data.phrases or not data.beats:
        return []

    last_beat = data.end_beat or len(data.beats)
    sections: list[Section] = []
    phrases: list[Phrase] = list(data.phrases)

    for i, phrase in enumerate(phrases):
        next_beat = phrases[i + 1].start_beat if i + 1 < len(phrases) else last_beat
        start = data.beat_time(phrase.start_beat)
        end = data.beat_time(next_beat)
        if start is None:
            continue
        if end is None:
            end = duration_sec or data.beats[-1].time_sec
        bars = max(1, round((next_beat - phrase.start_beat) / BEATS_PER_BAR))
        sections.append(
            Section(
                start_sec=start,
                end_sec=end,
                start_beat=phrase.start_beat,
                bars=bars,
                kind=phrase.kind,
            )
        )
    return sections


def resample_to_bars(
    values: list[float], rate_hz: float, downbeats: list[float]
) -> list[float]:
    """Сжимает кривую с частотой `rate_hz` до одного значения на такт.

    Кривая энергии из rekordbox идёт со скоростью 150 отсчётов в секунду. Для
    подсказок по сведению такая детализация не нужна и только мешает: диджей думает
    тактами, а не миллисекундами.
    """
    if not values or not downbeats or rate_hz <= 0:
        return []

    bar_sec = average_bar_seconds(downbeats)
    result: list[float] = []
    for i, start in enumerate(downbeats):
        end = downbeats[i + 1] if i + 1 < len(downbeats) else start + bar_sec
        lo = max(0, int(start * rate_hz))
        hi = max(lo + 1, int(end * rate_hz))
        chunk = values[lo : min(hi, len(values))]
        result.append(sum(chunk) / len(chunk) if chunk else 0.0)
    return result


def resample_bands_to_bars(
    bands: list[tuple[float, float, float]], rate_hz: float, downbeats: list[float]
) -> list[tuple[float, float, float]]:
    if not bands:
        return []
    per_band = [
        resample_to_bars([b[i] for b in bands], rate_hz, downbeats) for i in range(3)
    ]
    return list(zip(per_band[0], per_band[1], per_band[2], strict=False))


def _pick_intro(sections: list[Section]) -> Section | None:
    """Интро это разгон в начале трека, а не любая фраза с такой меткой."""
    for section in sections[:3]:
        if section.kind == INTRO:
            return section
    return None


def _pick_outro(sections: list[Section]) -> Section | None:
    for section in reversed(sections[-3:]):
        if section.kind == OUTRO:
            return section
    return None


def build_analysis(data: AnlzData, duration_sec: float = 0.0) -> TrackAnalysis:
    """Собирает полный разбор трека из сырых данных анализа rekordbox."""
    result = TrackAnalysis(mood=data.mood, duration_sec=duration_sec)
    if not data.has_beats:
        return result

    downbeats = downbeat_times(data)
    result.first_downbeat_sec = downbeats[0] if downbeats else data.beats[0].time_sec
    result.bar_sec = average_bar_seconds(downbeats)
    result.total_bars = len(downbeats)
    result.grid_bpm = (
        BEATS_PER_BAR * 60.0 / result.bar_sec if result.bar_sec > 0 else 0.0
    )
    if not result.duration_sec:
        result.duration_sec = data.beats[-1].time_sec

    result.sections = phrase_sections(data, result.duration_sec)
    result.intro = _pick_intro(result.sections)
    result.outro = _pick_outro(result.sections)

    if data.has_energy:
        result.energy_curve = resample_to_bars(data.energy, data.energy_rate_hz, downbeats)
        result.band_curve = resample_bands_to_bars(
            data.bands, data.energy_rate_hz, downbeats
        )
        # Та же кривая, но не свёрнутая по тактам: по ней рисуется волна на экране.
        result.wave = pack_wave(data.energy, data.bands, data.energy_rate_hz)

    return result


# --- план сведения ------------------------------------------------------


@dataclass
class MixPlan:
    """Готовая инструкция: когда начинать и что делать руками.

    Времена здесь от двух разных дек, и путать их нельзя. `start_sec` и `end_sec`
    отсчитываются по уходящему треку — это то, что видно на его экране сейчас.
    `cue_sec` и `next_mix_out_sec` живут внутри входящего: где его запускать и где
    у него самого начнётся следующий переход.
    """

    start_sec: float
    overlap_bars: int
    # Сколько длится наложение. Считается по тактам уходящего трека: сводят под
    # его сетку, входящий подгоняют питчем.
    overlap_sec: float = 0.0
    # Откуда запускать входящий трек. Обычно ноль, но если файл начинается с
    # тишины или лишнего вступления, первая доля сдвинута.
    cue_sec: float = 0.0
    # Где у входящего трека начнётся его собственный вывод — следующее сведение.
    next_mix_out_sec: float | None = None
    bass_conflict: bool = False
    vocal_conflict: bool = False
    steps: list[str] = field(default_factory=list)

    @property
    def end_sec(self) -> float:
        """Время уходящего трека, к которому переход закончен и он уже не слышен."""
        return self.start_sec + self.overlap_sec

    @property
    def cue_end_sec(self) -> float:
        """То же событие, но по экрану входящего трека."""
        return self.cue_sec + self.overlap_sec

    @property
    def cue_from_start(self) -> bool:
        return self.cue_sec < CUE_AT_START_SEC

    @property
    def start_label(self) -> str:
        return clock(self.start_sec)

    @property
    def end_label(self) -> str:
        return clock(self.end_sec)

    @property
    def cue_label(self) -> str:
        return clock(self.cue_sec)

    @property
    def cue_end_label(self) -> str:
        return clock(self.cue_end_sec)

    @property
    def next_mix_out_label(self) -> str:
        return clock(self.next_mix_out_sec)

    # Три строки ниже — единственное место, где времена превращаются в слова.
    # Каждая начинается с того, по какой деке смотреть время: перепутать их —
    # самая обидная ошибка, а цифры сами по себе не подписаны.

    @property
    def outgoing_line(self) -> str:
        return (
            f"по уходящему треку: включай новый на {self.start_label}, "
            f"к {self.end_label} уходящего уже не слышно"
        )

    @property
    def incoming_line(self) -> str:
        start = "с начала" if self.cue_from_start else f"с {self.cue_label}"
        return f"по новому треку: ставь {start}, к {self.cue_end_label} он остаётся один"

    @property
    def next_line(self) -> str | None:
        if self.next_mix_out_sec is None:
            return None
        return f"следующее сведение — уже с нового, с {self.next_mix_out_label}"


# Музыкальные длины наложения. Диджей считает фразами, и «накладывай 15 тактов»
# для новичка бесполезно: он всё равно будет искать ближайшую границу фразы.
PHRASE_LENGTHS = (32, 16, 8, 4)


def snap_to_phrase(bars: int) -> int:
    """Округляет длину наложения вниз до музыкальной: 32, 16, 8 или 4 такта.

    Ниже четырёх не опускаемся. Совет «накладывай один такт» бесполезен: за один
    такт фейдер не увести, и это уже не сведение, а переключение.
    """
    for length in PHRASE_LENGTHS:
        if bars >= length:
            return length
    return PHRASE_LENGTHS[-1]


def bars_ru(count: int) -> str:
    """Склонение слова «такт» по числу: 1 такт, 4 такта, 16 тактов."""
    if 11 <= count % 100 <= 14:
        return f"{count} тактов"
    last = count % 10
    if last == 1:
        return f"{count} такт"
    if 2 <= last <= 4:
        return f"{count} такта"
    return f"{count} тактов"


def plan_mix(
    current: TrackAnalysis,
    candidate: TrackAnalysis,
    bass_threshold: float = 0.45,
    vocal_threshold: float = VOCAL_CLASH,
) -> MixPlan | None:
    """Строит план перехода из играющего трека в кандидата.

    Длину наложения ограничивает интро следующего трека: сводить дольше, чем длится
    разгон у входящего, значит наложить его куплет на текущий припев.
    """
    if not current.has_structure:
        return None

    # Наложение не должно быть длиннее разгона у входящего трека. Если интро короткое,
    # честнее сказать про короткое сведение, чем залезть новым вокалом на текущий припев.
    overlap = snap_to_phrase(min(candidate.intro_bars, STANDARD_MIX_BARS))
    start = current.blend_start(overlap)
    if start is None:
        return None
    # Ближе к концу трека может не остаться места на всё задуманное наложение.
    overlap = snap_to_phrase(min(overlap, current.bars_left_after(start)))

    overlap_sec = overlap * current.bar_sec
    cue = candidate.first_downbeat_sec if candidate.first_downbeat_sec > 0 else 0.0

    start_bar = current.sec_to_bar(start)
    bass_conflict = (
        current.window([b[0] for b in current.band_curve], start_bar, overlap)
        >= bass_threshold
        and candidate.intro_bass(overlap) >= bass_threshold
    )
    vocal_conflict = bool(
        current.vocal_curve
        and candidate.vocal_curve
        and current.window(current.vocal_curve, start_bar, overlap) >= vocal_threshold
        and candidate.intro_vocal(overlap) >= vocal_threshold
    )

    # Шаги — это действия руками. Часы живут в полях плана и печатаются отдельно:
    # иначе одни и те же цифры повторяются дважды в каждом совете.
    steps = [f"накладывай {bars_ru(overlap)}, это около {round(overlap_sec)} с"]
    if candidate.intro_bars < 4:
        steps.append(
            f"у следующего трека интро всего {bars_ru(candidate.intro_bars)} — "
            "плавно не войти, вводи через эффект или с паузы"
        )
    elif candidate.intro_bars < 8:
        steps.append(
            f"у следующего трека интро всего {bars_ru(candidate.intro_bars)}, "
            "разгона мало — вводи его быстро и не тяни"
        )
    if bass_conflict:
        steps.append("оба трека держат низ: как вступит бочка нового, убери низ на уходящей деке")
    else:
        steps.append("низы не конфликтуют, хватит одного фейдера")
    if vocal_conflict:
        steps.append("вокал ляжет на вокал, сократи наложение или уходи раньше")
    if current.outro is not None and start < current.outro.start_sec:
        steps.append(
            f"размеченное аутро начинается только на {clock(current.outro.start_sec)}, "
            "заходим раньше, чтобы хватило места"
        )

    return MixPlan(
        start_sec=start,
        overlap_bars=overlap,
        overlap_sec=overlap_sec,
        cue_sec=cue,
        next_mix_out_sec=candidate.mix_out_sec,
        bass_conflict=bass_conflict,
        vocal_conflict=vocal_conflict,
        steps=steps,
    )


def structure_summary(analysis: TrackAnalysis) -> str:
    """Короткое описание структуры трека для вывода в консоль."""
    if not analysis.sections:
        return "структура неизвестна"
    parts = [f"{s.kind[:4]} {s.bars}т" for s in analysis.sections[:8]]
    return " → ".join(parts)


def has_chorus(analysis: TrackAnalysis) -> bool:
    return any(s.kind == CHORUS for s in analysis.sections)
