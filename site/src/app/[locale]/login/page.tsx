"use client";

/**
 * Вход по ссылке на почту. Пароля нет, и это лучше, чем есть.
 *
 * Пароль пришлось бы хранить, восстанавливать, объяснять требования к сложности
 * и однажды потерять вместе с базой. Ссылка на почту не хранится нигде и живёт
 * час. Заодно почта сразу подтверждена: без доступа к ней войти нельзя.
 */

import { use, useState } from "react";

import { PageTop } from "@/components/page-top";
import { dict, type Locale } from "@/lib/i18n";
import { browserClient } from "@/lib/supabase/browser";

export default function SignIn({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = use(params);
  const language = (locale === "en" ? "en" : "ru") as Locale;
  const t = dict(language).login;

  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  /** Ошибки Supabase приходят по-английски и без оглядки на язык страницы. */
  function explain(message: string): string {
    for (const { pattern, text } of t.errors) {
      if (pattern.test(message)) return text;
    }
    return message;
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    const supabase = browserClient();
    if (!supabase) {
      setError(t.notConfigured);
      return;
    }
    setBusy(true);
    const { error: failure } = await supabase.auth.signInWithOtp({
      email: email.trim(),
      options: { emailRedirectTo: `${window.location.origin}/auth/callback?locale=${language}` },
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
      <PageTop locale={language} />
      <h1 className="mt-4 text-3xl font-extrabold">{t.title}</h1>

      {sent ? (
        <div className="card mt-6 p-6">
          <p className="text-ink">{t.sentTo(email)}</p>
          <p className="mt-3 text-sm text-ink-dim">{t.sentHint}</p>
        </div>
      ) : (
        <form onSubmit={send} className="card mt-6 p-6">
          <label className="label" htmlFor="email">
            {t.email}
          </label>
          <input
            id="email"
            type="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder={t.placeholder}
            className="mt-2 w-full rounded border border-line bg-surface px-3 py-2 outline-none focus:border-mint"
          />
          <p className="mt-3 text-sm text-ink-faint">{t.noPassword}</p>
          <button
            type="submit"
            disabled={busy}
            className="mt-4 w-full rounded bg-mint px-4 py-3 font-semibold text-on-mint hover:bg-mint-deep disabled:opacity-50"
          >
            {busy ? t.sending : t.send}
          </button>
          {error && <p className="mt-3 text-sm text-red-300">{error}</p>}
        </form>
      )}
    </main>
  );
}
