import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";

import { LanguageSwitch } from "@/components/language-switch";
import { dict, href, isLocale } from "@/lib/i18n";
import { PLANS } from "@/lib/plans";

// Программа лежит в GitHub Releases, а не в репозитории: 48 МБ двоичного файла,
// который меняется с каждой сборкой, остались бы в истории git навсегда.
// Адрес «latest» постоянный — при выпуске новой версии менять его не надо.
const DOWNLOAD =
  "https://github.com/KirkRo/Recordbox-Helper/releases/latest/download/rbmate-setup.exe";
const SOURCES = "https://github.com/KirkRo/Recordbox-Helper";
const VERSION = "0.3.0";
const SIZE_MB = 48;

export default async function Home({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = dict(locale).home;
  const plans = dict(locale).plans;

  return (
    <main className="mx-auto max-w-5xl px-4 py-16 sm:px-8">
      <header className="flex items-center gap-4">
        <Image src="/rbmate.png" alt="" width={56} height={56} className="rounded-xl" priority />
        <div>
          <div className="text-2xl font-extrabold tracking-tight text-mint">rbmate</div>
          <div className="label">{t.tagline}</div>
        </div>
        <nav className="ml-auto flex items-center gap-2 text-sm">
          <Link
            href={href(locale, "pricing")}
            className="rounded px-3 py-2 text-ink-dim hover:text-ink"
          >
            {dict(locale).nav.pricing}
          </Link>
          <Link
            href={href(locale, "login")}
            className="rounded px-3 py-2 text-ink-dim hover:text-ink"
          >
            {dict(locale).nav.login}
          </Link>
          <LanguageSwitch current={locale} />
        </nav>
      </header>

      <section className="mt-20 max-w-3xl">
        <h1 className="text-4xl leading-tight font-extrabold tracking-tight sm:text-5xl">
          {t.headlineBefore}
          <br />
          <span className="text-mint">{t.headlineAfter}</span>
        </h1>
        <p className="mt-6 max-w-2xl text-lg text-ink-dim">{t.intro}</p>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <a
            href={DOWNLOAD}
            className="rounded bg-mint px-6 py-3 text-lg font-semibold text-on-mint hover:bg-mint-deep"
          >
            {t.download}
          </a>
          <span className="font-mono text-sm text-ink-faint">
            {t.version(VERSION, SIZE_MB)}
          </span>
        </div>
        <div className="mt-4 flex flex-wrap gap-3">
          <Link href={href(locale, "pricing")} className="text-sm text-mint hover:underline">
            {t.pricingLink}
          </Link>
          <a href={SOURCES} className="text-sm text-ink-faint hover:text-ink">
            {t.sources}
          </a>
        </div>
      </section>

      <section className="mt-20 grid gap-4 sm:grid-cols-2">
        {t.features.map((item) => (
          <div key={item.title} className="card p-6">
            <div className="text-lg font-bold">{item.title}</div>
            <p className="mt-2 text-ink-dim">{item.text}</p>
          </div>
        ))}
      </section>

      <section className="mt-20">
        <div className="label">{t.installLabel}</div>
        <div className="card mt-3 p-6 text-ink-dim">
          <p>{t.install.run}</p>
          <p className="mt-4">
            <strong className="text-ink">{t.install.smartscreen}</strong>
            {t.install.smartscreenRest}
          </p>
          <p className="mt-4">{t.install.needs}</p>
        </div>
      </section>

      <section className="mt-20">
        <div className="label">{t.limitsLabel}</div>
        <div className="card mt-3 p-6 text-ink-dim">
          {t.limits.map((item, index) => (
            <p key={item.title} className={index ? "mt-4" : ""}>
              <strong className="text-ink">{item.title}</strong>
              {item.text}
            </p>
          ))}
        </div>
      </section>

      <section className="mt-20">
        <div className="label">{t.pricingLabel}</div>
        <div className="mt-3 grid gap-4 sm:grid-cols-3">
          {PLANS.map((plan) => (
            <div key={plan.name} className="card p-6">
              <div className="text-lg font-bold">{plans[plan.name].title}</div>
              <div className="mt-1 font-mono text-2xl text-mint">
                {plan.priceUsd === 0 ? "0 $" : `${plan.priceUsd} $`}
                <span className="text-sm text-ink-faint">
                  {plan.priceUsd === 0 ? "" : t.perMonth}
                </span>
              </div>
              <p className="mt-3 text-sm text-ink-dim">{plans[plan.name].tagline}</p>
            </div>
          ))}
        </div>
        <Link
          href={href(locale, "pricing")}
          className="mt-4 inline-block text-sm text-mint hover:underline"
        >
          {t.pricingMore}
        </Link>
      </section>

      <footer className="mt-24 border-t border-line pt-8 text-sm text-ink-faint">
        {t.footer}
      </footer>
    </main>
  );
}
