"use client";

/**
 * Переключатель языка.
 *
 * Ведёт на ту же страницу, а не на главную: человек, читающий про тарифы,
 * хочет прочитать про тарифы на другом языке, а не начинать сначала.
 *
 * Выбор запоминается в куке, и её же читает `proxy.ts`, когда человек приходит
 * на голый адрес сайта. Без этого при каждом заходе снова срабатывало бы
 * угадывание по настройкам браузера, и выбор ничего бы не значил.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";

import { LOCALES, LOCALE_NAMES, type Locale } from "@/lib/i18n";

export function LanguageSwitch({ current }: { current: Locale }) {
  const pathname = usePathname();

  // Меняем только первый кусок адреса: /ru/pricing -> /en/pricing.
  const rest = pathname.split("/").slice(2).join("/");

  return (
    <div className="flex items-center gap-1">
      {LOCALES.map((locale) => {
        const active = locale === current;
        return (
          <Link
            key={locale}
            href={rest ? `/${locale}/${rest}` : `/${locale}`}
            hrefLang={locale}
            aria-current={active ? "true" : undefined}
            onClick={() => {
              // Год: выбор языка не то, что стоит переспрашивать каждую неделю.
              document.cookie = `locale=${locale}; path=/; max-age=31536000; samesite=lax`;
            }}
            className={
              active
                ? "rounded px-2 py-1 text-sm font-semibold text-mint"
                : "rounded px-2 py-1 text-sm text-ink-faint hover:text-ink"
            }
          >
            {locale === "ru" ? "RU" : "EN"}
            <span className="sr-only"> {LOCALE_NAMES[locale]}</span>
          </Link>
        );
      })}
    </div>
  );
}
