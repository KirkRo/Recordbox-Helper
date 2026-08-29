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
 */

function read(name: string): string {
  const value = process.env[name];
  return typeof value === "string" ? value.trim() : "";
}

export const env = {
  siteUrl: read("NEXT_PUBLIC_SITE_URL") || "http://localhost:3000",

  supabaseUrl: read("NEXT_PUBLIC_SUPABASE_URL"),
  supabaseAnonKey: read("NEXT_PUBLIC_SUPABASE_ANON_KEY"),
  supabaseServiceKey: read("SUPABASE_SERVICE_ROLE_KEY"),

  stripeSecretKey: read("STRIPE_SECRET_KEY"),
  stripeWebhookSecret: read("STRIPE_WEBHOOK_SECRET"),
  stripePriceLite: read("STRIPE_PRICE_LITE"),
  stripePricePro: read("STRIPE_PRICE_PRO"),

  sentryDsn: read("NEXT_PUBLIC_SENTRY_DSN"),
  posthogKey: read("NEXT_PUBLIC_POSTHOG_KEY"),
  posthogHost: read("NEXT_PUBLIC_POSTHOG_HOST") || "https://eu.i.posthog.com",
};

/** Вход и база настроены — можно заводить учётные записи. */
export const authReady = Boolean(env.supabaseUrl && env.supabaseAnonKey);

/** Приём оплаты настроен. Без этого кнопки оплаты не показываем вовсе. */
export const paymentsReady = Boolean(env.stripeSecretKey);

/** Ключ для тарифа есть — значит, за него можно заплатить. */
export function priceFor(tier: "lite" | "pro"): string {
  return tier === "pro" ? env.stripePricePro : env.stripePriceLite;
}
