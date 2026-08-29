/**
 * Sentry в браузере: ловит ошибки страницы.
 *
 * Без ключа не включается вовсе. Это важно: иначе запуск из исходников слал бы
 * ошибки в чужой проект или ругался в консоль на каждой загрузке.
 */

import * as Sentry from "@sentry/nextjs";

import { env } from "@/lib/env";

if (env.sentryDsn) {
  Sentry.init({
    dsn: env.sentryDsn,
    // Бесплатный тариф Sentry — 5000 ошибок в месяц. Скорость запросов писать
    // не будем: она съест этот запас быстрее, чем принесёт пользу.
    tracesSampleRate: 0,
    // Записи экрана выключены: человек не подписывался на то, чтобы за ним
    // смотрели, даже ради отладки.
    replaysOnErrorSampleRate: 0,
    replaysSessionSampleRate: 0,
    sendDefaultPii: false,
  });
}

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
