/**
 * Что лежит в базе. Отдельным файлом, без единого импорта.
 *
 * Тип нужен и браузерной части, и серверной. Если положить его рядом с любым из
 * клиентов, за ним потянется и сам клиент — а серверный тащит `next/headers`,
 * которого в браузере быть не может. Поэтому здесь только описание формы данных.
 */

export type Subscription = {
  user_id: string;
  email: string;
  tier: "free" | "lite" | "pro";
  licence_key: string;
  status: string;
  stripe_customer_id: string | null;
  stripe_subscription_id: string | null;
  current_period_end: string | null;
  updated_at: string;
};
