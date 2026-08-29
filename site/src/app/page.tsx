import Image from "next/image";
import Link from "next/link";

import { PLANS } from "@/lib/plans";

// Программа лежит в GitHub Releases, а не в репозитории: 48 МБ двоичного файла,
// который меняется с каждой сборкой, остались бы в истории git навсегда.
// Адрес «latest» постоянный — при выпуске новой версии менять его не надо.
const DOWNLOAD =
  "https://github.com/KirkRo/Recordbox-Helper/releases/latest/download/rbmate-setup.exe";
const SOURCES = "https://github.com/KirkRo/Recordbox-Helper";
const VERSION = "0.3.0";
const SIZE_MB = 48;

const WHAT = [
  {
    title: "Слушает, что играет",
    text: "Узнаёт трек по звуку, без подключения к пульту. Достаточно того, "
      + "что слышно на компьютере.",
  },
  {
    title: "Считает, когда сводить",
    text: "Показывает обратный отсчёт до момента, где заканчивается фраза и "
      + "начинать переход правильно.",
  },
  {
    title: "Объясняет, куда дальше",
    text: "Предлагает следующий трек и говорит почему: темп, тональность, "
      + "энергия, не столкнутся ли два голоса.",
  },
  {
    title: "Разбирает сессию",
    text: "После сета показывает, где темп разъехался и где вход был не на "
      + "границе фразы. К каждой ошибке — упражнение.",
  },
];

export default function Home() {
  return (
    <main className="mx-auto max-w-5xl px-4 py-16 sm:px-8">
      <header className="flex items-center gap-4">
        <Image
          src="/rbmate.png"
          alt=""
          width={56}
          height={56}
          className="rounded-xl"
          priority
        />
        <div>
          <div className="text-2xl font-extrabold tracking-tight text-mint">rbmate</div>
          <div className="label">помощник диджея</div>
        </div>
        <nav className="ml-auto flex gap-2 text-sm">
          <Link href="/tarify" className="rounded px-3 py-2 text-ink-dim hover:text-ink">
            Тарифы
          </Link>
          <Link href="/vhod" className="rounded px-3 py-2 text-ink-dim hover:text-ink">
            Войти
          </Link>
        </nav>
      </header>

      <section className="mt-20 max-w-3xl">
        <h1 className="text-4xl leading-tight font-extrabold tracking-tight sm:text-5xl">
          Отвечает не на вопрос «что поставить»,
          <br />
          а на вопрос <span className="text-mint">«когда и как свести»</span>.
        </h1>
        <p className="mt-6 max-w-2xl text-lg text-ink-dim">
          Программа для Windows. Работает рядом с rekordbox или вовсе без него —
          просто читая папку с музыкой. Ничего никуда не отправляет: вся работа
          идёт на вашем компьютере.
        </p>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <a
            href={DOWNLOAD}
            className="rounded bg-mint px-6 py-3 text-lg font-semibold text-on-mint hover:bg-mint-deep"
          >
            Скачать для Windows
          </a>
          <span className="font-mono text-sm text-ink-faint">
            версия {VERSION} · {SIZE_MB} МБ
          </span>
        </div>
        <div className="mt-4 flex flex-wrap gap-3">
          <Link href="/tarify" className="text-sm text-mint hover:underline">
            Тарифы →
          </Link>
          <a href={SOURCES} className="text-sm text-ink-faint hover:text-ink">
            Исходники на GitHub
          </a>
        </div>
      </section>

      <section className="mt-20 grid gap-4 sm:grid-cols-2">
        {WHAT.map((item) => (
          <div key={item.title} className="card p-6">
            <div className="text-lg font-bold">{item.title}</div>
            <p className="mt-2 text-ink-dim">{item.text}</p>
          </div>
        ))}
      </section>

      <section className="mt-20">
        <div className="label">как поставить</div>
        <div className="card mt-3 p-6 text-ink-dim">
          <p>
            Скачать <span className="font-mono text-ink">rbmate-setup.exe</span> и
            запустить. Прав администратора не нужно: программа ставится в папку
            пользователя, делает ярлык в меню Пуск и запись в списке программ.
            Удаляется оттуда же.
          </p>
          <p className="mt-4">
            <strong className="text-ink">
              При первом запуске Windows предупредит, что издатель неизвестен.
            </strong>{" "}
            Это ожидаемо: у нового файла ещё нет репутации у SmartScreen, а подпись
            своя, а не купленная у удостоверяющего центра. Нажмите «Подробнее» →
            «Выполнить в любом случае». Прятать это предупреждение мы не умеем и не
            делаем вид, что умеем.
          </p>
          <p className="mt-4">
            Нужна Windows 10 или 11. Всё остальное приезжает вместе с программой —
            ни Python, ни библиотек ставить не надо.
          </p>
        </div>
      </section>

      <section className="mt-20">
        <div className="label">честно о том, чего программа не умеет</div>
        <div className="card mt-3 p-6 text-ink-dim">
          <p>
            <strong className="text-ink">Синхронизации с rekordbox нет.</strong>{" "}
            Позиция определяется на слух, с точностью до долей секунды, а не до
            отсчётов. Настоящая синхронизация требует Pro DJ Link, а его нет у
            младших контроллеров.
          </p>
          <p className="mt-4">
            <strong className="text-ink">Сетка битов без rekordbox слабее.</strong>{" "}
            Свой разбор звука определяет темп точнее процента, но фазу держит
            хуже, чем анализ rekordbox.
          </p>
          <p className="mt-4">
            <strong className="text-ink">Ключ подписки — не замок.</strong>{" "}
            Программа стоит у вас, проверка идёт там же, и обойти её может любой,
            кто откроет исходники. Ключ подтверждает оплату, а не запирает дверь.
          </p>
        </div>
      </section>

      <section className="mt-20">
        <div className="label">тарифы</div>
        <div className="mt-3 grid gap-4 sm:grid-cols-3">
          {PLANS.map((plan) => (
            <div key={plan.name} className="card p-6">
              <div className="text-lg font-bold">{plan.title}</div>
              <div className="mt-1 font-mono text-2xl text-mint">
                {plan.priceUsd === 0 ? "0 $" : `${plan.priceUsd} $`}
                <span className="text-sm text-ink-faint">
                  {plan.priceUsd === 0 ? "" : " / мес"}
                </span>
              </div>
              <p className="mt-3 text-sm text-ink-dim">{plan.tagline}</p>
            </div>
          ))}
        </div>
        <Link
          href="/tarify"
          className="mt-4 inline-block text-sm text-mint hover:underline"
        >
          Что входит в каждый тариф →
        </Link>
      </section>

      <footer className="mt-24 border-t border-line pt-8 text-sm text-ink-faint">
        rbmate — учебный проект одного человека. Личные данные не собираются,
        коллекция никуда не отправляется.
      </footer>
    </main>
  );
}
