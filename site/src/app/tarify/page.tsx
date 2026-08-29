import Link from "next/link";

import { paymentsReady } from "@/lib/env";
import { PLANS } from "@/lib/plans";

import { BuyButton } from "./buy-button";

export const metadata = { title: "Тарифы — rbmate" };

export default function Tariffs() {
  return (
    <main className="mx-auto max-w-5xl px-4 py-16 sm:px-8">
      <Link href="/" className="label hover:text-mint">
        ← rbmate
      </Link>
      <h1 className="mt-4 text-4xl font-extrabold">Тарифы</h1>
      <p className="mt-3 max-w-2xl text-ink-dim">
        Бесплатным остаётся всё, без чего нельзя научиться сводить. Платное —
        то, что нужно, когда уже играешь сеты. Ничего из того, что работало
        бесплатно, в платное не переносится.
      </p>

      <div className="mt-10 grid gap-4 md:grid-cols-3">
        {PLANS.map((plan) => (
          <div key={plan.name} className="card flex flex-col p-6">
            <div className="text-xl font-bold">{plan.title}</div>
            <div className="mt-1 font-mono text-3xl text-mint">
              {plan.priceUsd === 0 ? "0 $" : `${plan.priceUsd} $`}
              {plan.priceUsd > 0 && (
                <span className="text-sm text-ink-faint"> / мес</span>
              )}
            </div>
            <p className="mt-3 text-sm text-ink-dim">{plan.tagline}</p>

            <div className="label mt-6">
              {plan.name === "free" ? "что входит" : "что добавляет"}
            </div>
            <ul className="mt-2 space-y-2 text-sm">
              {plan.adds.map((item) => (
                <li key={item} className="flex gap-2">
                  <span className="text-mint">+</span>
                  <span className="text-ink-dim">{item}</span>
                </li>
              ))}
            </ul>

            <div className="mt-6 grow" />
            {plan.name === "free" ? (
              <div className="text-sm text-ink-faint">Ничего делать не нужно.</div>
            ) : (
              <BuyButton tier={plan.name} ready={paymentsReady} />
            )}
          </div>
        ))}
      </div>

      <div className="card mt-10 p-6 text-sm text-ink-dim">
        <div className="label">о защите — честно</div>
        <p className="mt-3">
          Ключ подтверждает оплату, а не запирает дверь. Программа стоит на вашем
          компьютере, проверка идёт там же, и обойти её может любой, кто откроет
          исходники. Мы не делаем вид, что это иначе.
        </p>
      </div>
    </main>
  );
}
