/**
 * Sentry на сервере: ловит ошибки обработчиков и серверных страниц.
 *
 * Сюда попадают падения приёма уведомлений Stripe — то место, где ошибка тише
 * всего и дороже всего: человек заплатил, а подписка не записалась.
 */

import * as Sentry from "@sentry/nextjs";

import { env } from "@/lib/env";

export async function register() {
  if (!env.sentryDsn) return;
  Sentry.init({
    dsn: env.sentryDsn,
    tracesSampleRate: 0,
    sendDefaultPii: false,
  });
}

export const onRequestError = Sentry.captureRequestError;
