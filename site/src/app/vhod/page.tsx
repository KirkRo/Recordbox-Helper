"use client";

/**
 * Вход по ссылке на почту. Пароля нет — и это лучше, чем есть.
 *
 * Пароль пришлось бы хранить, восстанавливать, объяснять требования к сложности
 * и однажды потерять вместе с базой. Ссылка на почту не хранится нигде и живёт
 * час. Заодно почта сразу подтверждена: без доступа к ней войти нельзя.
 */

import Link from "next/link";
import { useState } from "react";

import { browserClient } from "@/lib/supabase/browser";

/**
 * Ошибки Supabase приходят по-английски. Интерфейс русский, и оставлять в нём
 * «email rate limit exceeded» нельзя: человек не понимает ни что случилось, ни
 * что делать. Переводим то, что реально встречается, а незнакомое показываем
 * как есть — это честнее, чем прятать за «что-то пошло не так».
 */
const ERRORS: [RegExp, string][] = [
  [
    /rate limit/i,
    "Слишком много писем за короткое время. Встроенная почта Supabase шлёт не "
    + "больше двух писем в час — это её ограничение, не наше. Подождите час "
    + "или подключите свою почтовую службу.",
  ],
  [
    /invalid.*email|email.*invalid/i,
    "Адрес почты выглядит неправильно. Проверьте, нет ли опечатки.",
  ],
  [
    /signups? not allowed|disabled/i,
    "Регистрация новых людей сейчас выключена в настройках Supabase.",
  ],
  [
    /redirect|not allowed/i,
    "Адрес возврата не разрешён в настройках Supabase: "
    + "Authentication → URL Configuration → Redirect URLs.",
  ],
];

function explain(message: string): string {
  for (const [pattern, text] of ERRORS) {
    if (pattern.test(message)) return text;
  }
  return message;
}

export default function SignIn() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    const supabase = browserClient();
    if (!supabase) {
      setError("Вход пока не настроен: не заданы ключи Supabase.");
      return;
    }
    setBusy(true);
    const { error: failure } = await supabase.auth.signInWithOtp({
      email: email.trim(),
      options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
    });
    setBusy(false);
    if (failure) {
      setError(explain(failure.message));
      return;
    }
    setSent(true);
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4">
      <Link href="/" className="label hover:text-mint">
        ← rbmate
      </Link>
      <h1 className="mt-4 text-3xl font-extrabold">Вход</h1>

      {sent ? (
        <div className="card mt-6 p-6">
          <p className="text-ink">Письмо ушло на {email}.</p>
          <p className="mt-3 text-sm text-ink-dim">
            Откройте его и нажмите ссылку — она вернёт вас сюда уже внутрь.
            Ссылка живёт час. Если письма нет, посмотрите в спаме.
          </p>
        </div>
      ) : (
        <form onSubmit={send} className="card mt-6 p-6">
          <label className="label" htmlFor="email">
            почта
          </label>
          <input
            id="email"
            type="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="вы@example.com"
            className="mt-2 w-full rounded border border-line bg-surface px-3 py-2 outline-none focus:border-mint"
          />
          <p className="mt-3 text-sm text-ink-faint">
            Пароля нет. Пришлём ссылку — по ней и войдёте.
          </p>
          <button
            type="submit"
            disabled={busy}
            className="mt-4 w-full rounded bg-mint px-4 py-3 font-semibold text-on-mint hover:bg-mint-deep disabled:opacity-50"
          >
            {busy ? "Отправляю..." : "Прислать ссылку"}
          </button>
          {error && <p className="mt-3 text-sm text-red-300">{error}</p>}
        </form>
      )}
    </main>
  );
}
