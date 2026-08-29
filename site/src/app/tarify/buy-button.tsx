"use client";

import { useState } from "react";

export function BuyButton({ tier, ready }: { tier: "lite" | "pro"; ready: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!ready) {
    // Кнопки, которая ничего не делает, быть не должно. Пусть лучше честно
    // написано, что оплата ещё не подключена.
    return (
      <div className="text-sm text-ink-faint">
        Оплата пока не подключена. Напишите — выдам ключ вручную.
      </div>
    );
  }

  async function buy() {
    setBusy(true);
    setError("");
    try {
      const answer = await fetch("/api/checkout", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tier }),
      });
      const data = await answer.json();
      if (!answer.ok || !data.url) {
        setError(data.error ?? "Не получилось начать оплату.");
        setBusy(false);
        return;
      }
      window.location.href = data.url;
    } catch {
      setError("Сеть не отвечает. Попробуйте ещё раз.");
      setBusy(false);
    }
  }

  return (
    <div>
      <button
        type="button"
        onClick={buy}
        disabled={busy}
        className="w-full rounded bg-mint px-4 py-3 font-semibold text-on-mint hover:bg-mint-deep disabled:opacity-50"
      >
        {busy ? "Открываю оплату..." : "Оформить"}
      </button>
      {error && <p className="mt-2 text-sm text-red-300">{error}</p>}
    </div>
  );
}
