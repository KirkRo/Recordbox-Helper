"use client";

import { useState } from "react";

type Labels = { buy: string; buying: string; notReady: string };

export function BuyButton({
  tier,
  ready,
  labels,
}: {
  tier: "lite" | "pro";
  ready: boolean;
  labels: Labels;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!ready) {
    // Кнопки, которая ничего не делает, быть не должно. Пусть лучше честно
    // написано, что оплата ещё не подключена.
    return <div className="text-sm text-ink-faint">{labels.notReady}</div>;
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
        setError(data.error ?? "…");
        setBusy(false);
        return;
      }
      window.location.href = data.url;
    } catch {
      setError("…");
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
        {busy ? labels.buying : labels.buy}
      </button>
      {error && <p className="mt-2 text-sm text-red-300">{error}</p>}
    </div>
  );
}
