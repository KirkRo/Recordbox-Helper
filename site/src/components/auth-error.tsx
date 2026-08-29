"use client";

/**
 * Показывает ошибку входа, если Supabase вернул человека с ней в адресе.
 *
 * Зачем это нужно. Когда со ссылкой из письма что-то не так, Supabase не ведёт
 * человека на наш обработчик, а возвращает его на главную и вешает причину в
 * адрес — часть в запрос, часть после решётки. Человек видит обычную страницу,
 * ничего не понимает, а в адресной строке висит `error_code=otp_expired`.
 *
 * Читать это может только браузер: то, что после решётки, на сервер вообще не
 * отправляется.
 *
 * Почему `useSyncExternalStore`, а не привычные состояние с эффектом. Значение
 * берётся из адреса, которого на сервере не существует: там надо отдать пустоту,
 * в браузере — разобранную ошибку, и сделать это без расхождения между тем, что
 * отрисовал сервер, и тем, что увидел браузер. Ровно для такого случая этот
 * хук и есть. Заодно линтер не даёт вызывать установку состояния из эффекта —
 * и правильно делает.
 */

import Link from "next/link";
import { useEffect, useSyncExternalStore } from "react";

/** Человеческие объяснения вместо кодов. */
const REASONS: Record<string, string> = {
  otp_expired:
    "Ссылка из письма больше не действует. Она живёт час и срабатывает один раз — "
    + "а ещё её иногда «нажимает» за вас почтовый сервис, проверяя письма на вирусы. "
    + "Запросите новую и откройте её сразу.",
  access_denied:
    "Supabase не принял ссылку. Обычно это значит, что она уже использована или "
    + "просрочена.",
  server_error: "Supabase ответил ошибкой. Попробуйте ещё раз через минуту.",
};

// Разбираем адрес один раз за загрузку страницы. Значение обязано быть
// неизменным: хук сравнивает его на каждой отрисовке и зациклится, если оно
// будет каждый раз новым.
let parsed: string | null = null;

function readFromAddress(): string {
  if (parsed !== null) return parsed;

  const url = new URL(window.location.href);
  // Supabase кладёт ошибку и в запрос, и после решётки. Смотрим оба места:
  // какое именно заполнено, зависит от того, на каком шаге всё сорвалось.
  const hash = new URLSearchParams(url.hash.replace(/^#/, ""));
  const code = url.searchParams.get("error_code") || hash.get("error_code") || "";
  const kind = url.searchParams.get("error") || hash.get("error") || "";

  if (!code && !kind) {
    parsed = "";
    return parsed;
  }

  const raw =
    url.searchParams.get("error_description") || hash.get("error_description") || "";
  const text = decodeURIComponent(raw.replace(/\+/g, " "));
  parsed = REASONS[code] || REASONS[kind] || text || "Войти по ссылке не получилось.";
  return parsed;
}

function subscribe(): () => void {
  // Адрес после загрузки не меняется сам по себе — подписываться не на что.
  return () => {};
}

export function AuthError() {
  const message = useSyncExternalStore(subscribe, readFromAddress, () => "");

  useEffect(() => {
    if (!message) return;
    // Чистим адрес, чтобы ошибка не всплывала при каждом обновлении страницы.
    // Значение уже разобрано и запомнено, поэтому терять нечего.
    window.history.replaceState({}, "", window.location.pathname);
  }, [message]);

  if (!message) return null;

  return (
    <div className="border-b border-line bg-surface-card">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-3 px-4 py-4 sm:px-8">
        <p className="flex-1 text-sm text-ink">{message}</p>
        <Link
          href="/vhod"
          className="rounded bg-mint px-4 py-2 text-sm font-semibold text-on-mint hover:bg-mint-deep"
        >
          Прислать новую ссылку
        </Link>
      </div>
    </div>
  );
}
