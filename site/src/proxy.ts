/**
 * Продление сессии на каждом запросе.
 *
 * Файл называется `proxy`, а не `middleware`: в Next.js 16 старое имя объявлено
 * устаревшим. Функция тоже должна называться `proxy`.
 *
 * Зачем он вообще нужен. Сессия Supabase живёт в куке и протухает через час.
 * Обновить её может только тот, кому разрешено писать куки, — а серверным
 * страницам это запрещено. Без этого файла человек, оставивший вкладку открытой,
 * через час оказывался бы выброшенным на страницу входа.
 */

import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { authReady, env } from "@/lib/env";

export async function proxy(request: NextRequest) {
  const response = NextResponse.next({ request });
  if (!authReady) return response;

  const supabase = createServerClient(env.supabaseUrl, env.supabaseAnonKey, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(list) {
        list.forEach(({ name, value, options }) =>
          response.cookies.set(name, value, options),
        );
      },
    },
  });

  // Именно getUser, а не getSession: getSession верит куке на слово, а getUser
  // спрашивает сервер. Здесь нужна правда, а не то, что написано в куке.
  await supabase.auth.getUser();
  return response;
}

export const config = {
  // Статику и картинки трогать незачем: продлевать сессию при загрузке иконки —
  // это лишний поход к Supabase на каждый файл.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:png|jpg|svg|json)$).*)"],
};
