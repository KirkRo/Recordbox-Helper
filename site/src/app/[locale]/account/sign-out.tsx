"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { href, type Locale } from "@/lib/i18n";
import { browserClient } from "@/lib/supabase/browser";

export function SignOut({ label, locale }: { label: string; locale: Locale }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  return (
    <button
      type="button"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        await browserClient()?.auth.signOut();
        // refresh, а не push: серверная страница обязана перечитать сессию,
        // иначе кабинет останется нарисованным по старым данным.
        router.refresh();
        router.push(href(locale));
      }}
      className="rounded border border-line px-4 py-2 text-sm text-ink-dim hover:border-mint hover:text-mint disabled:opacity-50"
    >
      {label}
    </button>
  );
}
