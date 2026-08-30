"use client";

/**
 * Живая панель двух дек с обратным отсчётом. Главный элемент страницы.
 *
 * Почему она стоит вместо привычного заголовка с картинкой. Вся ценность
 * программы — одно число: сколько секунд осталось до момента, когда пора
 * начинать переход. Рассказать про это словами можно, но показать честнее, и
 * человек за пять секунд понимает, что он покупает вниманием.
 *
 * Что здесь настоящее, а что нарисовано. Разметка повторяет живой экран
 * программы: те же деки A и B, те же показания ключа, темпа и времени, тот же
 * отсчёт. Названия треков вымышленные, волна нарисована по постоянному набору
 * чисел. Постоянному намеренно: случайная волна на сервере и в браузере вышла
 * бы разной, и React справедливо пожаловался бы на расхождение.
 *
 * Движется ровно одно: отсчёт и указатель на волне. Всё остальное стоит.
 */

import { useEffect, useState } from "react";

/** Волна деки A: сорок восемь столбиков, нарисованных руками, а не случайно. */
const WAVE_A = [
  12, 18, 26, 34, 30, 22, 16, 20, 28, 38, 46, 52, 48, 40, 33, 27, 31, 39, 50, 61,
  70, 66, 58, 49, 42, 47, 55, 64, 74, 82, 78, 69, 60, 54, 58, 66, 75, 84, 90, 86,
  76, 65, 55, 46, 38, 30, 22, 15,
];

/** Волна деки B: интро, поэтому тише и ровнее. */
const WAVE_B = [
  8, 10, 13, 16, 14, 11, 9, 12, 16, 20, 24, 22, 18, 15, 17, 21, 26, 31, 29, 24,
  20, 23, 28, 34, 40, 37, 31, 26, 22, 25, 30, 36, 43, 50, 47, 40, 34, 29, 33, 39,
  46, 54, 62, 58, 49, 41, 33, 26,
];

const START = 22;

function clock(seconds: number): string {
  const whole = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

type Strings = {
  nowPlaying: string;
  masterTempo: string;
  key: string;
  tempo: string;
  time: string;
  untilMix: string;
  now: string;
  caption: string;
};

export function DeckRack({ strings }: { strings: Strings }) {
  const [left, setLeft] = useState(START);

  useEffect(() => {
    const quiet = window.matchMedia("(prefers-reduced-motion: reduce)");
    // Кому движение мешает, тот видит панель застывшей на осмысленном
    // показании, а не пустой. Это то же самое, что увидел бы человек за пультом.
    if (quiet.matches) return;

    const tick = setInterval(() => {
      // Досчитав до нуля, держим «ПОРА» пару секунд и начинаем заново: панель
      // должна показать и обычное состояние, и момент, ради которого всё.
      setLeft((value) => (value <= -2 ? START : value - 1));
    }, 1000);
    return () => clearInterval(tick);
  }, []);

  const ready = left <= 0;
  // Указатель ползёт по волне деки A вместе с отсчётом.
  const played = Math.min(100, Math.max(0, ((START - left) / START) * 100));

  return (
    <div className="panel overflow-hidden">
      <div className="panel-bar">
        <span className="live-dot" aria-hidden />
        <span className="tag">{strings.nowPlaying}</span>
        <span className="ml-auto flex items-baseline gap-2">
          <span className="tag">{strings.masterTempo}</span>
          <span className="readout text-lg">124.0</span>
        </span>
      </div>

      <div className="space-y-3 p-4">
        <Deck
          mark="A"
          title="Neon Protocol"
          artist="Cybertech"
          wave={WAVE_A}
          playhead={played}
          values={["8A", "124.0", "2:14"]}
          strings={strings}
          active
        />
        <Deck
          mark="B"
          title="Subsonic Pressure"
          artist="K-Tech"
          wave={WAVE_B}
          playhead={0}
          values={["8A", "123.5", "0:00"]}
          strings={strings}
        />

        <div
          className="flex flex-wrap items-center justify-between gap-4 rounded border px-4 py-4"
          style={{
            borderColor: ready ? "var(--color-mint)" : "var(--color-line-soft)",
            background: "var(--color-well)",
          }}
        >
          <div>
            <div className="tag">{ready ? strings.now : strings.untilMix}</div>
            <div
              className="readout mt-1 text-5xl leading-none font-medium tabular-nums"
              style={{ color: ready ? "var(--color-mint)" : "var(--color-ink)" }}
              aria-live="off"
            >
              {ready ? strings.now : clock(left)}
            </div>
          </div>
          <p className="max-w-sm text-sm text-ink-dim">{strings.caption}</p>
        </div>
      </div>
    </div>
  );
}

function Deck({
  mark,
  title,
  artist,
  wave,
  playhead,
  values,
  strings,
  active = false,
}: {
  mark: string;
  title: string;
  artist: string;
  wave: number[];
  playhead: number;
  values: [string, string, string] | string[];
  strings: Strings;
  active?: boolean;
}) {
  const labels = [strings.key, strings.tempo, strings.time];

  return (
    <div
      className="rounded border p-3"
      style={{
        borderColor: active ? "var(--color-teal-deep)" : "var(--color-line-soft)",
        background: "var(--color-panel-high)",
      }}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="deck-mark text-sm">{mark}</span>
        <span className="min-w-0">
          <span className="block truncate font-semibold">{title}</span>
          <span className="block truncate text-sm text-ink-faint">{artist}</span>
        </span>
        <span className="ml-auto flex gap-2">
          {values.map((value, index) => (
            <span key={labels[index]} className="chip">
              <span className="tag">{labels[index]}</span>
              <span className="readout text-sm">{value}</span>
            </span>
          ))}
        </span>
      </div>

      <div className="well relative mt-3 flex h-20 items-center gap-[2px] overflow-hidden px-2">
        {wave.map((height, index) => (
          <span
            key={index}
            className="flex-1 rounded-[1px]"
            style={{
              height: `${height}%`,
              background: active ? "var(--color-teal)" : "var(--color-raised)",
              opacity: active ? 0.55 + (height / 100) * 0.45 : 0.8,
            }}
          />
        ))}
        {active && (
          <span
            className="pointer-events-none absolute inset-y-0 w-px"
            style={{
              left: `${playhead}%`,
              background: "var(--color-mint)",
              boxShadow: "0 0 8px var(--color-mint)",
            }}
          />
        )}
      </div>
    </div>
  );
}
