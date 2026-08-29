import "server-only";

/**
 * Клиенты Supabase для сервера. Два, и путать их нельзя.
 *
 * `serverClient` — с публичным ключом и куками запроса. Через него страница
 * понимает, кто пришёл, и видит ровно то же, что увидел бы сам человек.
 *
 * `adminClient` — со служебным ключом, в обход всех правил доступа. Нужен ровно
 * в одном месте: когда приходит уведомление об оплате от Stripe, пользователя
 * рядом нет, и записать подписку больше некому.
 *
 * `server-only` в первой строке — не украшение. Если этот файл однажды случайно
 * потянут в браузерный компонент, сборка упадёт с внятной ошибкой, а не увезёт
 * служебный ключ в код страницы.
 */

import { createServerClient } from "@supabase/ssr";
import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { cookies } from "next/headers";

import { authReady, env } from "../env";

export async function serverClient(): Promise<SupabaseClient | null> {
  if (!authReady) return null;
  const store = await cookies();
  return createServerClient(env.supabaseUrl, env.supabaseAnonKey, {
    cookies: {
      getAll() {
        return store.getAll();
      },
      setAll(list) {
        // В серверном компоненте писать куки нельзя, и это нормально: сессию
        // продлевает proxy.ts. Молча пропускаем, иначе страница падала бы.
        try {
          list.forEach(({ name, value, options }) => store.set(name, value, options));
        } catch {
          /* читаем из серверного компонента — записи не будет */
        }
      },
    },
  });
}

export function adminClient(): SupabaseClient | null {
  if (!env.supabaseUrl || !env.supabaseServiceKey) return null;
  return createClient(env.supabaseUrl, env.supabaseServiceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}
