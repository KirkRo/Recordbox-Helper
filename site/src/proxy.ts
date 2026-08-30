/**
 * Язык в адресе и продление сессии.
 *
 * Файл называется `proxy`, а не `middleware`: в Next.js 16 старое имя объявлено
 * устаревшим. Функция тоже должна называться `proxy`.
 *
 * Две задачи, и обе нельзя решить в другом месте.
 *
 * **Голый адрес надо куда-то отправить.** Страниц по адресу `/` нет: они живут
 * под `/ru` и `/en`. Выбор делается по запомненному языку, а если человек здесь
 * впервые, по тому, что просит браузер.
 *
 * **Сессия Supabase живёт в куке и протухает через час.** Обновить её может
 * только тот, кому разрешено писать куки, а серверным страницам это запрещено.
 * Без этого человек, оставивший вкладку открытой, через час оказывался бы
 * выброшенным на страницу входа.
 */

import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { authReady, env } from "@/lib/env";
import { DEFAULT_LOCALE, isLocale, LOCALES } from "@/lib/i18n";

/** Какой язык показать тому, кто пришёл на голый адрес. */
function chooseLocale(request: NextRequest): string {
  const remembered = request.cookies.get("locale")?.value;
  if (remembered && isLocale(remembered)) return remembered;

  // Заголовок выглядит так: `en-GB,en;q=0.9,ru;q=0.8`. Берём первый язык,
  // который мы умеем показывать, а не первый вообще: просить у человека
  // немецкий и отдавать ему русский по умолчанию не лучше, чем спросить.
  const header = request.headers.get("accept-language") ?? "";
  for (const part of header.split(",")) {
    const tag = part.split(";")[0].trim().slice(0, 2).toLowerCase();
    if (isLocale(tag)) return tag;
  }
  return DEFAULT_LOCALE;
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // Языка в адресе нет — добавляем и уводим. Обработчики (`/api`, `/auth`) сюда
  // не попадают: они отсечены в matcher ниже.
  const hasLocale = LOCALES.some(
    (locale) => pathname === `/${locale}` || pathname.startsWith(`/${locale}/`),
  );
  if (!hasLocale) {
    const locale = chooseLocale(request);
    const target = request.nextUrl.clone();
    target.pathname = pathname === "/" ? `/${locale}` : `/${locale}${pathname}`;
    return NextResponse.redirect(target);
  }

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
  // Статику, картинки и обработчики трогать незачем: продлевать сессию при
  // загрузке иконки — это лишний поход к Supabase на каждый файл, а адрес
  // `/auth/callback` не должен обрастать языком.
  matcher: [
    "/((?!api|auth|_next/static|_next/image|favicon.ico|.*\\.(?:png|jpg|svg|json|ico|txt|xml)$).*)",
  ],
};
