/**
 * Клиент Supabase для браузера.
 *
 * Работает с публичным ключом, и это не оплошность: ключ на то и публичный, что
 * лежит прямо в коде страницы. Всё, что он позволяет, ограничено правилами
 * доступа в самой базе — человек видит только свою строку и не может изменить
 * ни одной. Смотри `supabase/schema.sql`.
 *
 * Здесь не должно появиться ни одного импорта из серверной части: за ним
 * потянется `next/headers`, и сборка встанет.
 */

import { createBrowserClient } from "@supabase/ssr";
import type { SupabaseClient } from "@supabase/supabase-js";

import { authReady, env } from "../env";

export function browserClient(): SupabaseClient | null {
  if (!authReady) return null;
  return createBrowserClient(env.supabaseUrl, env.supabaseAnonKey);
}
