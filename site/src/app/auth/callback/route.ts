/**
 * Возврат по ссылке из письма: меняет одноразовый код на сессию.
 *
 * Именно здесь, в обработчике, а не в странице: только обработчику разрешено
 * записывать куки, а сессия — это кука.
 */

import { NextResponse } from "next/server";

import { serverClient } from "@/lib/supabase/server";

export async function GET(request: Request) {
  const url = new URL(request.url);

  // Supabase может привести сюда и с отказом вместо кода. Причину надо передать
  // дальше как есть: «что-то пошло не так» человеку не помогает, а `otp_expired`
  // страница умеет объяснить словами.
  const refused = url.searchParams.get("error");
  if (refused) {
    const back = new URL("/vhod", url.origin);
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
      const back = new URL("/vhod", url.origin);
      back.searchParams.set("error_code", "otp_expired");
      return NextResponse.redirect(back);
    }
  }

  return NextResponse.redirect(new URL("/kabinet", url.origin));
}
