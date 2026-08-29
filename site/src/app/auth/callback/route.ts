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
  const code = url.searchParams.get("code");
  const supabase = await serverClient();

  if (code && supabase) {
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (error) {
      // Ссылку уже использовали или она протухла. Это не поломка, а обычное
      // дело: человек нажал на письмо второй раз.
      return NextResponse.redirect(new URL("/vhod?error=link", url.origin));
    }
  }

  return NextResponse.redirect(new URL("/kabinet", url.origin));
}
