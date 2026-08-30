/**
 * Возврат по ссылке из письма: меняет одноразовый код на сессию.
 *
 * Именно здесь, в обработчике, а не в странице: только обработчику разрешено
 * записывать куки, а сессия это кука.
 *
 * Адрес намеренно лежит вне языкового куска (`/auth/callback`, а не
 * `/ru/auth/callback`). Он уже прописан в настройках Supabase, менять его там
 * ради красоты было бы больно и незачем: человеку этот адрес не показывают.
 * Язык приезжает отдельным параметром, его добавляет страница входа.
 */

import { NextResponse } from "next/server";

import { DEFAULT_LOCALE, href, isLocale } from "@/lib/i18n";
import { serverClient } from "@/lib/supabase/server";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const asked = url.searchParams.get("locale") || "";
  const locale = isLocale(asked) ? asked : DEFAULT_LOCALE;

  // Supabase может привести сюда и с отказом вместо кода. Причину надо передать
  // дальше как есть: «что-то пошло не так» человеку не помогает, а `otp_expired`
  // страница умеет объяснить словами.
  const refused = url.searchParams.get("error");
  if (refused) {
    const back = new URL(href(locale, "login"), url.origin);
    back.searchParams.set("error", refused);
    const code = url.searchParams.get("error_code");
    if (code) back.searchParams.set("error_code", code);
    return NextResponse.redirect(back);
  }

  const code = url.searchParams.get("code");
  const supabase = await serverClient();

  if (code && supabase) {
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (error) {
      // Ссылку уже использовали или она протухла. Это не поломка, а обычное
      // дело: человек нажал на письмо второй раз, или её открыл до него
      // почтовый сервис, проверяя вложения.
      const back = new URL(href(locale, "login"), url.origin);
      back.searchParams.set("error_code", "otp_expired");
      return NextResponse.redirect(back);
    }
  }

  return NextResponse.redirect(new URL(href(locale, "account"), url.origin));
}
