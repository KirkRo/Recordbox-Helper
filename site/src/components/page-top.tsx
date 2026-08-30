import Link from "next/link";

import { LanguageSwitch } from "@/components/language-switch";
import { href, type Locale } from "@/lib/i18n";

/**
 * Верхняя строка внутренних страниц: возврат на главную и выбор языка.
 *
 * Отдельным куском, потому что переключатель нужен на каждой странице. Стоять
 * он должен именно здесь: человек, читающий про тарифы, хочет прочитать про
 * тарифы на другом языке, а не начинать с главной.
 */
export function PageTop({ locale }: { locale: Locale }) {
  return (
    <div className="flex items-center justify-between">
      <Link href={href(locale)} className="label hover:text-mint">
        ← rbmate
      </Link>
      <LanguageSwitch current={locale} />
    </div>
  );
}
