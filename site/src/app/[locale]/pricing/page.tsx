import { notFound } from "next/navigation";

import { PageTop } from "@/components/page-top";
import { paymentsReady } from "@/lib/env";
import { dict, isLocale } from "@/lib/i18n";
import { PLANS } from "@/lib/plans";

import { BuyButton } from "./buy-button";

export default async function Pricing({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = dict(locale).pricing;
  const plans = dict(locale).plans;

  return (
    <main className="mx-auto max-w-5xl px-4 py-16 sm:px-8">
      <PageTop locale={locale} />
      <h1 className="mt-4 text-4xl font-extrabold">{t.title}</h1>
      <p className="mt-3 max-w-2xl text-ink-dim">{t.intro}</p>

      <div className="mt-10 grid gap-4 md:grid-cols-3">
        {PLANS.map((plan) => (
          <div key={plan.name} className="card flex flex-col p-6">
            <div className="text-xl font-bold">{plans[plan.name].title}</div>
            <div className="mt-1 font-mono text-3xl text-mint">
              {plan.priceUsd === 0 ? "0 $" : `${plan.priceUsd} $`}
              {plan.priceUsd > 0 && (
                <span className="text-sm text-ink-faint">{t.perMonth}</span>
              )}
            </div>
            <p className="mt-3 text-sm text-ink-dim">{plans[plan.name].tagline}</p>

            <div className="label mt-6">
              {plan.name === "free" ? t.included : t.adds}
            </div>
            <ul className="mt-2 space-y-2 text-sm">
              {plans[plan.name].adds.map((item) => (
                <li key={item} className="flex gap-2">
                  <span className="text-mint">+</span>
                  <span className="text-ink-dim">{item}</span>
                </li>
              ))}
            </ul>

            <div className="mt-6 grow" />
            {plan.name === "free" ? (
              <div className="text-sm text-ink-faint">{t.nothingToDo}</div>
            ) : (
              <BuyButton
                tier={plan.name}
                ready={paymentsReady}
                labels={{ buy: t.buy, buying: t.buying, notReady: t.notReady }}
              />
            )}
          </div>
        ))}
      </div>

      <div className="card mt-10 p-6 text-sm text-ink-dim">
        <div className="label">{t.honestLabel}</div>
        <p className="mt-3">{t.honest}</p>
      </div>
    </main>
  );
}
