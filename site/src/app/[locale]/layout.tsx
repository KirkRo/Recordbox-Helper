import type { Metadata } from "next";
import { JetBrains_Mono, Manrope } from "next/font/google";
import { notFound } from "next/navigation";

import { Analytics } from "@/components/analytics";
import { AuthError } from "@/components/auth-error";
import { dict, isLocale, LOCALES, type Locale } from "@/lib/i18n";

import "../globals.css";

// В DESIGN.md указан Hanken Grotesk, но кириллицы у него нет, а сайт открывается
// и по-русски. Manrope того же геометрического склада и с полной кириллицей.
const manrope = Manrope({
  subsets: ["latin", "cyrillic"],
  variable: "--font-manrope",
  display: "swap",
});

const jetbrains = JetBrains_Mono({
  subsets: ["latin", "cyrillic"],
  variable: "--font-jetbrains",
  display: "swap",
});

// Корневая разметка живёт здесь, а не уровнем выше: только отсюда видно, какой
// язык выбран, а его надо поставить в атрибут lang. Без правильного lang браузер
// переносит слова по чужим правилам, а читалки для незрячих произносят текст с
// чужим акцентом.
export async function generateStaticParams() {
  return LOCALES.map((locale) => ({ locale }));
}

export async function generateMetadata(
  { params }: { params: Promise<{ locale: string }> },
): Promise<Metadata> {
  const { locale } = await params;
  const language: Locale = isLocale(locale) ? locale : "ru";
  const russian = language === "ru";
  return {
    title: russian ? "rbmate — помощник диджея" : "rbmate — a DJ's second pair of ears",
    description: russian
      ? "Отвечает не на вопрос «что поставить», а на вопрос «когда и как свести». "
        + "Слушает, что играет, и показывает, сколько осталось до перехода."
      : "It doesn't tell you what to play. It tells you when and how to mix. "
        + "It listens to what is playing and counts down to the transition.",
    alternates: {
      languages: { ru: "/ru", en: "/en" },
    },
  };
}

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = dict(locale);

  return (
    <html lang={locale} className={`${manrope.variable} ${jetbrains.variable}`}>
      <body className="min-h-screen antialiased">
        <Analytics />
        <AuthError locale={locale} strings={t.authError} />
        {children}
      </body>
    </html>
  );
}
