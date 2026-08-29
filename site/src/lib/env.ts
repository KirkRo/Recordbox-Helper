/**
 * Переменные окружения — в одном месте и с честным ответом «не настроено».
 *
 * Правило, ради которого этот файл существует: **сайт обязан собираться и
 * открываться без единого ключа**. Ни Supabase, ни Stripe, ни Sentry, ни PostHog
 * не должны быть обязательными. Иначе сборка на GitHub падает, локальный запуск
 * требует настоящих ключей, а первый же человек, который скачает исходники,
 * упрётся в стену.
 *
 * Поэтому здесь ничего не бросает исключений. Не настроено — значит не настроено,
 * страница про это скажет словами.
 *
 * **Каждая переменная читается по имени напрямую, и иначе нельзя.** В браузере
 * никакого `process.env` не существует: Next.js во время сборки находит в коде
 * буквальные `process.env.NEXT_PUBLIC_ЧТО_ТО` и подставляет вместо них значения.
 * Обращение через переменную (`process.env[name]`) он не находит и не заменяет —
 * в браузере оно молча даёт пустоту.
 *
 * Стоило это ровно одного вечера: на сервере всё работало, кабинет пускал внутрь,
 * а страница входа при этом писала «не заданы ключи Supabase» — потому что она
 * рисуется в браузере, а там ключей и правда не оказалось.
 */

function clean(value: string | undefined): string {
  return typeof value === "string" ? value.trim() : "";
}

export const env = {
  siteUrl: clean(process.env.NEXT_PUBLIC_SITE_URL) || "http://localhost:3000",

  supabaseUrl: clean(process.env.NEXT_PUBLIC_SUPABASE_URL),
  supabaseAnonKey: clean(process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY),
  // Без префикса NEXT_PUBLIC_ намеренно: такие переменные Next.js в код страницы
  // не подставляет, и служебный ключ в браузер не уедет.
  supabaseServiceKey: clean(process.env.SUPABASE_SERVICE_ROLE_KEY),

  stripeSecretKey: clean(process.env.STRIPE_SECRET_KEY),
  stripeWebhookSecret: clean(process.env.STRIPE_WEBHOOK_SECRET),
  stripePriceLite: clean(process.env.STRIPE_PRICE_LITE),
  stripePricePro: clean(process.env.STRIPE_PRICE_PRO),

  sentryDsn: clean(process.env.NEXT_PUBLIC_SENTRY_DSN),
  posthogKey: clean(process.env.NEXT_PUBLIC_POSTHOG_KEY),
  posthogHost:
    clean(process.env.NEXT_PUBLIC_POSTHOG_HOST) || "https://eu.i.posthog.com",
};

/** Вход и база настроены — можно заводить учётные записи. */
export const authReady = Boolean(env.supabaseUrl && env.supabaseAnonKey);

/** Приём оплаты настроен. Без этого кнопки оплаты не показываем вовсе. */
export const paymentsReady = Boolean(env.stripeSecretKey);

/** Ключ для тарифа есть — значит, за него можно заплатить. */
export function priceFor(tier: "lite" | "pro"): string {
  return tier === "pro" ? env.stripePricePro : env.stripePriceLite;
}
