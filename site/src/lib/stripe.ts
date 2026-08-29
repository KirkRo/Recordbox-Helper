/**
 * Stripe. Только сервер: секретный ключ в браузер не попадает никогда.
 *
 * Честное предупреждение, которое надо помнить при настройке. **Stripe не
 * работает с российскими реквизитами.** Для приёма настоящих денег нужен счёт и
 * юридическое лицо в одной из поддерживаемых стран. Тестовый режим при этом
 * работает у кого угодно: ключи вида `sk_test_...` выдаются сразу и позволяют
 * пройти весь путь оплаты игрушечными картами. Для личного пользования и для
 * разработки этого достаточно.
 */

import Stripe from "stripe";

import { env } from "./env";

let cached: Stripe | null = null;

/** Клиент Stripe или null, если ключ не задан. Падать на этом нельзя. */
export function stripe(): Stripe | null {
  if (!env.stripeSecretKey) return null;
  if (!cached) {
    cached = new Stripe(env.stripeSecretKey, {
      // Версию API закрепляем: без этого Stripe однажды поменяет формат ответа
      // сам, и обработчик уведомлений сломается в тот день, когда никто не ждёт.
      apiVersion: "2026-08-26.dahlia",
      appInfo: { name: "rbmate", version: "0.3.0" },
    });
  }
  return cached;
}

/** Тестовый ключ виден по названию — это стоит показывать в кабинете. */
export function isTestMode(): boolean {
  return env.stripeSecretKey.startsWith("sk_test_");
}
