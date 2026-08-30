import Image from "next/image";
import { notFound } from "next/navigation";

import { DeckRack } from "@/components/deck-rack";
import { LanguageSwitch } from "@/components/language-switch";
import { dict, isLocale } from "@/lib/i18n";

// Программа лежит в GitHub Releases, а не в репозитории: 48 МБ двоичного файла,
// который меняется с каждой сборкой, остались бы в истории git навсегда.
// «latest» всегда указывает на свежий релиз; имя файла обновляем при новой сборке.
const DOWNLOAD =
  "https://github.com/KirkRo/Recordbox-Helper/releases/latest/download/rbmate-setup-0.3.0.exe";
const SOURCES = "https://github.com/KirkRo/Recordbox-Helper";
const VERSION = "0.3.0";
const SIZE_MB = 48;

export default async function Home({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = dict(locale).home;

  return (
    <main className="mx-auto max-w-5xl px-4 py-10 sm:px-8 sm:py-16">
      <header className="flex items-center gap-4">
        <Image src="/rbmate.png" alt="" width={44} height={44} className="rounded-lg" priority />
        <div>
          <div className="text-xl font-extrabold tracking-tight text-mint">rbmate</div>
          <div className="tag">{t.tagline}</div>
        </div>
        <nav className="ml-auto flex items-center gap-3">
          <a href={SOURCES} className="tag hover:text-ink">
            GitHub
          </a>
          <LanguageSwitch current={locale} />
        </nav>
      </header>

      {/*
        Панель стоит выше заголовка намеренно. Ценность программы — одно число на
        экране в нужную секунду; показать его честнее, чем пересказать словами.
        Заголовок работает подписью под прибором, а не вывеской над ним.
      */}
      <section className="mt-10">
        <DeckRack strings={t.rack} />
      </section>

      <section className="mt-10 max-w-3xl">
        <h1 className="text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">
          {t.headlineBefore}
          <br />
          <span className="text-mint">{t.headlineAfter}</span>
        </h1>
        <p className="mt-5 max-w-2xl text-ink-dim">{t.intro}</p>
        <div className="mt-7 flex flex-wrap items-center gap-4">
          <a
            href={DOWNLOAD}
            className="rounded bg-mint px-6 py-3 font-semibold text-on-mint hover:bg-teal focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-mint"
          >
            {t.download}
          </a>
          <span className="readout text-sm text-ink-faint">
            {t.version(VERSION, SIZE_MB)}
          </span>
        </div>
      </section>

      {/*
        Возможности набраны как модули стойки: подпись моноширинная и пронумерована
        не для красоты. Порядок здесь настоящий — так эти четыре шага и идут во
        время сета: услышать, отсчитать, выбрать следующий, разобрать после.
      */}
      <section className="mt-16 grid gap-3 sm:grid-cols-2">
        {t.features.map((item, index) => (
          <div key={item.title} className="panel p-5">
            <div className="flex items-baseline gap-3">
              <span className="readout text-sm">{String(index + 1).padStart(2, "0")}</span>
              <span className="font-semibold">{item.title}</span>
            </div>
            <p className="mt-2 text-sm text-ink-dim">{item.text}</p>
          </div>
        ))}
      </section>

      <section className="mt-4 grid gap-3 lg:grid-cols-2">
        <div className="panel">
          <div className="panel-bar">
            <span className="tag">{t.installLabel}</span>
          </div>
          <div className="space-y-4 p-5 text-sm text-ink-dim">
            <p>{t.install.run}</p>
            <p>
              <strong className="text-ink">{t.install.smartscreen}</strong>
              {t.install.smartscreenRest}
            </p>
            <p>{t.install.needs}</p>
          </div>
        </div>

        <div className="panel">
          <div className="panel-bar">
            <span className="tag">{t.limitsLabel}</span>
          </div>
          <div className="space-y-4 p-5 text-sm text-ink-dim">
            {t.limits.map((item) => (
              <p key={item.title}>
                <strong className="text-ink">{item.title}</strong>
                {item.text}
              </p>
            ))}
          </div>
        </div>
      </section>

      <section className="mt-4">
        <div className="panel">
          <div className="panel-bar">
            <span className="tag">{t.freeLabel}</span>
            <span className="readout ml-auto text-lg">0 $</span>
          </div>
          <p className="p-5 text-sm text-ink-dim">{t.free}</p>
        </div>
      </section>

      <footer className="mt-16 border-t border-line-soft pt-6 text-sm text-ink-faint">
        {t.footer}
      </footer>
    </main>
  );
}
