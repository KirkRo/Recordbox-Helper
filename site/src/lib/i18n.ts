/**
 * Два языка сайта: русский и английский.
 *
 * Язык живёт в адресе (`/ru/...`, `/en/...`), а не в куке. Так на страницу можно
 * дать ссылку и человек откроет её на том же языке, а поисковики увидят две
 * разные страницы вместо одной, которая меняется под настроение браузера.
 *
 * Обработчики `/auth/callback` и `/api/...` намеренно лежат вне языкового куска
 * адреса: они ничего не показывают человеку, а адрес возврата уже прописан в
 * настройках Supabase, и менять его было бы больно без всякой пользы.
 *
 * Английский текст здесь написан заново, а не переведён дословно. Подстрочник с
 * русского читается как подстрочник, и никакая правка отдельных слов этого не
 * лечит.
 */

export const LOCALES = ["ru", "en"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "ru";

export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

/** Как язык называется на самом себе: в переключателе иначе нельзя. */
export const LOCALE_NAMES: Record<Locale, string> = {
  ru: "Русский",
  en: "English",
};

type Dictionary = {
  nav: { pricing: string; login: string; account: string };
  home: {
    tagline: string;
    headlineBefore: string;
    headlineAfter: string;
    intro: string;
    download: string;
    version: (v: string, mb: number) => string;
    pricingLink: string;
    sources: string;
    features: { title: string; text: string }[];
    installLabel: string;
    install: { run: string; smartscreen: string; smartscreenRest: string; needs: string };
    limitsLabel: string;
    limits: { title: string; text: string }[];
    rack: {
      nowPlaying: string;
      masterTempo: string;
      key: string;
      tempo: string;
      time: string;
      untilMix: string;
      now: string;
      caption: string;
    };
    freeLabel: string;
    free: string;
    footer: string;
  };
  pricing: {
    title: string;
    intro: string;
    included: string;
    adds: string;
    nothingToDo: string;
    buy: string;
    buying: string;
    notReady: string;
    honestLabel: string;
    honest: string;
    perMonth: string;
  };
  login: {
    title: string;
    email: string;
    placeholder: string;
    noPassword: string;
    send: string;
    sending: string;
    sentTo: (email: string) => string;
    sentHint: string;
    notConfigured: string;
    errors: { pattern: RegExp; text: string }[];
  };
  account: {
    title: string;
    notConfigured: string;
    plan: string;
    paidUntil: (date: string) => string;
    keyLabel: string;
    keyHint: string;
    keyOwner: (email: string) => string;
    noKey: string;
    noKeyLink: string;
    signOut: string;
  };
  authError: {
    reasons: Record<string, string>;
    fallback: string;
    retry: string;
  };
  plans: Record<
    "free" | "lite" | "pro",
    { title: string; tagline: string; adds: string[] }
  >;
};

const ru: Dictionary = {
  nav: { pricing: "Тарифы", login: "Войти", account: "Кабинет" },
  home: {
    tagline: "помощник диджея",
    headlineBefore: "Отвечает не на вопрос «что поставить»,",
    headlineAfter: "а на вопрос «когда и как свести».",
    intro:
      "Программа для Windows. Работает рядом с rekordbox или вовсе без него, "
      + "просто читая папку с музыкой. Ничего никуда не отправляет: вся работа "
      + "идёт на вашем компьютере.",
    download: "Скачать для Windows",
    version: (v, mb) => `версия ${v} · ${mb} МБ`,
    pricingLink: "Тарифы →",
    sources: "Исходники на GitHub",
    features: [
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
    ],
    installLabel: "как поставить",
    install: {
      run: "Скачать rbmate-setup.exe и запустить. Прав администратора не нужно: "
        + "программа ставится в папку пользователя, делает ярлык в меню Пуск и "
        + "запись в списке программ. Удаляется оттуда же.",
      smartscreen: "При первом запуске Windows предупредит, что издатель неизвестен.",
      smartscreenRest:
        " Это ожидаемо: у нового файла ещё нет репутации у SmartScreen, а подпись "
        + "своя, а не купленная у удостоверяющего центра. Нажмите «Подробнее», "
        + "затем «Выполнить в любом случае». Прятать это предупреждение мы не "
        + "умеем и не делаем вид, что умеем.",
      needs:
        "Нужна Windows 10 или 11. Всё остальное приезжает вместе с программой: "
        + "ни Python, ни библиотек ставить не надо.",
    },
    limitsLabel: "честно о том, чего программа не умеет",
    limits: [
      {
        title: "Синхронизации с rekordbox нет.",
        text: " Позиция определяется на слух, с точностью до долей секунды, а не "
          + "до отсчётов. Настоящая синхронизация требует Pro DJ Link, а его нет у "
          + "младших контроллеров.",
      },
      {
        title: "Сетка битов без rekordbox слабее.",
        text: " Свой разбор звука определяет темп точнее процента, но фазу держит "
          + "хуже, чем анализ rekordbox.",
      },
      {
        title: "На слух узнаются только те треки, что лежат на диске.",
        text: " Отпечаток считается по звуку файла. Перенесли папку с музыкой и "
          + "не перечитали коллекцию — программа перестанет узнавать половину "
          + "того, что играет.",
      },
    ],
    rack: {
      nowPlaying: "сейчас играет",
      masterTempo: "главный темп",
      key: "ключ",
      tempo: "темп",
      time: "время",
      untilMix: "до сведения",
      now: "ПОРА",
      caption:
        "Столько секунд осталось до конца фразы. Досчитает до нуля — "
        + "начинай переход. Это всё, что программа делает, и всё, ради чего она есть.",
    },
    freeLabel: "сколько стоит",
    free:
      "Нисколько. Программа бесплатна целиком: ни ключа, ни учётной записи, ни "
      + "платных возможностей. Коллекция и настройки остаются на вашем компьютере, "
      + "и отправлять их куда-либо программа не умеет.",
    footer:
      "rbmate — учебный проект одного человека. Личные данные не собираются, "
      + "коллекция никуда не отправляется.",
  },
  pricing: {
    title: "Тарифы",
    intro:
      "Бесплатным остаётся всё, без чего нельзя научиться сводить. Платное — то, "
      + "что нужно, когда уже играешь сеты. Ничего из того, что работало "
      + "бесплатно, в платное не переносится.",
    included: "что входит",
    adds: "что добавляет",
    nothingToDo: "Ничего делать не нужно.",
    buy: "Оформить",
    buying: "Открываю оплату...",
    notReady: "Оплата пока не подключена. Напишите — выдам ключ вручную.",
    honestLabel: "о защите — честно",
    honest:
      "Ключ подтверждает оплату, а не запирает дверь. Программа стоит на вашем "
      + "компьютере, проверка идёт там же, и обойти её может любой, кто откроет "
      + "исходники. Мы не делаем вид, что это иначе.",
    perMonth: " / мес",
  },
  login: {
    title: "Вход",
    email: "почта",
    placeholder: "вы@example.com",
    noPassword: "Пароля нет. Пришлём ссылку — по ней и войдёте.",
    send: "Прислать ссылку",
    sending: "Отправляю...",
    sentTo: (email) => `Письмо ушло на ${email}.`,
    sentHint:
      "Откройте его и нажмите ссылку — она вернёт вас сюда уже внутрь. Ссылка "
      + "живёт час. Если письма нет, посмотрите в спаме.",
    notConfigured: "Вход пока не настроен: не заданы ключи Supabase.",
    errors: [
      {
        pattern: /rate limit/i,
        text: "Слишком много писем за короткое время. Встроенная почта Supabase "
          + "шлёт не больше двух писем в час — это её ограничение, не наше. "
          + "Подождите час или подключите свою почтовую службу.",
      },
      {
        pattern: /invalid.*email|email.*invalid/i,
        text: "Адрес почты выглядит неправильно. Проверьте, нет ли опечатки.",
      },
      {
        pattern: /signups? not allowed|disabled/i,
        text: "Регистрация новых людей сейчас выключена в настройках Supabase.",
      },
      {
        pattern: /redirect|not allowed/i,
        text: "Адрес возврата не разрешён в настройках Supabase: "
          + "Authentication → URL Configuration → Redirect URLs.",
      },
    ],
  },
  account: {
    title: "Кабинет",
    notConfigured:
      "Вход пока не настроен: не заданы ключи Supabase. Смотрите .env.example.",
    plan: "тариф",
    paidUntil: (date) => `оплачено до ${date}`,
    keyLabel: "ключ для программы",
    keyHint: "В программе: «Подписка» → вставить ключ.",
    keyOwner: (email) => `Именем владельца укажите ${email} — ключ посчитан от неё.`,
    noKey:
      "Ключа пока нет: бесплатный тариф в нём не нуждается. Всё, без чего нельзя "
      + "научиться сводить, работает и так.",
    noKeyLink: "Что добавляют платные тарифы →",
    signOut: "Выйти",
  },
  authError: {
    reasons: {
      otp_expired:
        "Ссылка из письма больше не действует. Она живёт час и срабатывает один "
        + "раз, а ещё её иногда «нажимает» за вас почтовый сервис, проверяя "
        + "письма на вирусы. Запросите новую и откройте её сразу.",
      access_denied:
        "Supabase не принял ссылку. Обычно это значит, что она уже использована "
        + "или просрочена.",
      server_error: "Supabase ответил ошибкой. Попробуйте ещё раз через минуту.",
    },
    fallback: "Войти по ссылке не получилось.",
    retry: "Прислать новую ссылку",
  },
  plans: {
    free: {
      title: "Бесплатно",
      tagline: "Всё, чтобы научиться сводить. Без ограничения по времени.",
      adds: [
        "Подбор следующего трека",
        "План перехода: времена обеих дек",
        "Живой режим: отсчёт и волна двух дек",
        "Библиотека, карточка трека, советы",
        "Чтение коллекции из rekordbox или из папки",
        "Подбор из выбранных папок",
      ],
    },
    lite: {
      title: "Lite",
      tagline: "Когда уже играешь сеты и хочешь разбирать свои ошибки.",
      adds: ["Запись сессий и разбор ошибок", "Выгрузка меток обратно в rekordbox"],
    },
    pro: {
      title: "Pro",
      tagline: "Тяжёлые вычисления и работа с большой коллекцией.",
      adds: [
        "Разметка вокала разделением на стемы",
        "Выгрузка плейлиста сыгранной сессии",
        "Ранний доступ к новым возможностям",
      ],
    },
  },
};

const en: Dictionary = {
  nav: { pricing: "Pricing", login: "Sign in", account: "Account" },
  home: {
    tagline: "a DJ's second pair of ears",
    headlineBefore: "It doesn't tell you what to play.",
    headlineAfter: "It tells you when and how to mix.",
    intro:
      "A Windows app. It works alongside rekordbox, or without it, reading a "
      + "folder of music. Nothing leaves your machine: every calculation happens "
      + "on your computer.",
    download: "Download for Windows",
    version: (v, mb) => `version ${v} · ${mb} MB`,
    pricingLink: "Pricing →",
    sources: "Source on GitHub",
    features: [
      {
        title: "It listens to what's playing",
        text: "The track is identified from sound alone. No cable to the "
          + "controller, no link protocol: whatever your computer plays is enough.",
      },
      {
        title: "It counts down to the mix",
        text: "You get seconds remaining until the phrase ends and the transition "
          + "should start.",
      },
      {
        title: "It says what to play next, and why",
        text: "Every suggestion comes with its reasoning: tempo, key, energy, and "
          + "whether two vocals would collide.",
      },
      {
        title: "It reviews the set afterwards",
        text: "Where the tempo drifted, where you came in off the phrase. Each "
          + "mistake comes with a drill to fix it.",
      },
    ],
    installLabel: "installing",
    install: {
      run: "Download rbmate-setup.exe and run it. No administrator rights needed: "
        + "it installs into your user folder, adds a Start menu shortcut and an "
        + "entry in the installed programs list. It uninstalls from there too.",
      smartscreen: "On first run Windows will warn you that the publisher is unknown.",
      smartscreenRest:
        " That is expected. A new file has no reputation with SmartScreen yet, and "
        + "the signature is self-issued rather than bought from a certificate "
        + "authority. Click More info, then Run anyway. We cannot make that warning "
        + "disappear, and we are not going to pretend otherwise.",
      needs:
        "Windows 10 or 11. Everything else ships with the app: no Python, no "
        + "libraries to install.",
    },
    limitsLabel: "what it honestly cannot do",
    limits: [
      {
        title: "There is no sync with rekordbox.",
        text: " Position is worked out by ear, accurate to a fraction of a second "
          + "rather than to the sample. Real sync needs Pro DJ Link, which the "
          + "entry-level controllers do not have.",
      },
      {
        title: "The beat grid is weaker without rekordbox.",
        text: " The built-in analysis gets tempo to within a percent, but holds "
          + "phase less reliably than rekordbox does.",
      },
      {
        title: "It only recognises tracks whose files are on disk.",
        text: " The fingerprint is computed from the audio itself. Move your music "
          + "folder without re-reading the collection, and half of what you play "
          + "stops being recognised.",
      },
    ],
    rack: {
      nowPlaying: "now playing",
      masterTempo: "master tempo",
      key: "key",
      tempo: "tempo",
      time: "time",
      untilMix: "until the mix",
      now: "GO",
      caption:
        "That is how many seconds are left in the phrase. When it reaches zero, "
        + "start the transition. This is the whole job, and the whole reason the "
        + "app exists.",
    },
    freeLabel: "what it costs",
    free:
      "Nothing. The app is free in full: no key, no account, nothing held back. "
      + "Your collection and settings stay on your computer, and the app has no "
      + "way to send them anywhere.",
    footer:
      "rbmate is one person's learning project. No personal data is collected, and "
      + "your collection never leaves your computer.",
  },
  pricing: {
    title: "Pricing",
    intro:
      "Everything you need in order to learn mixing stays free. The paid plans "
      + "cover what you want once you are already playing sets. Nothing that used "
      + "to be free ever moves behind payment.",
    included: "what you get",
    adds: "what it adds",
    nothingToDo: "Nothing to do.",
    buy: "Subscribe",
    buying: "Opening checkout...",
    notReady: "Payments are not connected yet. Write to me and I will issue a key by hand.",
    honestLabel: "about protection, honestly",
    honest:
      "The key confirms payment. It does not bar the door. The app runs on your "
      + "computer and checks the key there, so anyone who opens the source can get "
      + "around it. We are not pretending otherwise.",
    perMonth: " / mo",
  },
  login: {
    title: "Sign in",
    email: "email",
    placeholder: "you@example.com",
    noPassword: "No password. We send a link, and that link signs you in.",
    send: "Send the link",
    sending: "Sending...",
    sentTo: (email) => `The email is on its way to ${email}.`,
    sentHint:
      "Open it and click the link. It brings you back here already signed in. The "
      + "link is good for an hour. If nothing arrives, check your spam folder.",
    notConfigured: "Sign-in is not configured yet: the Supabase keys are missing.",
    errors: [
      {
        pattern: /rate limit/i,
        text: "Too many emails in too short a time. Supabase's built-in mail sends "
          + "no more than two per hour, which is their limit rather than ours. "
          + "Wait an hour, or connect your own mail service.",
      },
      {
        pattern: /invalid.*email|email.*invalid/i,
        text: "That email address looks wrong. Check it for a typo.",
      },
      {
        pattern: /signups? not allowed|disabled/i,
        text: "New sign-ups are currently switched off in the Supabase settings.",
      },
      {
        pattern: /redirect|not allowed/i,
        text: "The return address is not on the allow list in Supabase: "
          + "Authentication → URL Configuration → Redirect URLs.",
      },
    ],
  },
  account: {
    title: "Account",
    notConfigured:
      "Sign-in is not configured yet: the Supabase keys are missing. See .env.example.",
    plan: "plan",
    paidUntil: (date) => `paid through ${date}`,
    keyLabel: "your licence key",
    keyHint: "In the app: Subscription, then paste the key.",
    keyOwner: (email) => `Enter ${email} as the owner name. The key is derived from it.`,
    noKey:
      "No key yet, and the free plan does not need one. Everything you need in "
      + "order to learn mixing already works.",
    noKeyLink: "What the paid plans add →",
    signOut: "Sign out",
  },
  authError: {
    reasons: {
      otp_expired:
        "That sign-in link no longer works. It lasts an hour and works once, and "
        + "mail providers sometimes open it for you while scanning for viruses. "
        + "Request a new one and open it straight away.",
      access_denied:
        "Supabase rejected the link. Usually that means it was already used or it "
        + "expired.",
      server_error: "Supabase returned an error. Try again in a minute.",
    },
    fallback: "Signing in with that link did not work.",
    retry: "Send a new link",
  },
  plans: {
    free: {
      title: "Free",
      tagline: "Everything you need in order to learn mixing. No time limit.",
      adds: [
        "Next-track suggestions",
        "Transition plan with timings for both decks",
        "Live mode: countdown and waveforms for both decks",
        "Library, track pages, per-track advice",
        "Reads your collection from rekordbox or from a folder",
        "Suggestions limited to the folders you pick",
      ],
    },
    lite: {
      title: "Lite",
      tagline: "For when you are playing sets and want to review your own mistakes.",
      adds: ["Session recording and mistake review", "Cue export back into rekordbox"],
    },
    pro: {
      title: "Pro",
      tagline: "Heavy processing and work with a large collection.",
      adds: [
        "Vocal detection through stem separation",
        "Export a played set as a rekordbox playlist",
        "Early access to new features",
      ],
    },
  },
};

const DICTIONARIES: Record<Locale, Dictionary> = { ru, en };

export function dict(locale: Locale): Dictionary {
  return DICTIONARIES[locale] ?? DICTIONARIES[DEFAULT_LOCALE];
}

/** Ссылка внутри сайта с языком в начале: `/ru/pricing`, `/en/login`. */
export function href(locale: Locale, path = ""): string {
  return path ? `/${locale}/${path}` : `/${locale}`;
}
