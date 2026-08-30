import { redirect } from "next/navigation";

import { href, isLocale } from "@/lib/i18n";
import { SUBSCRIPTIONS_ON } from "@/lib/muted";

import { Real } from "./real";

/**
 * Пока подписки выключены, страница уводит на главную. Настоящая лежит рядом,
 * в `real.tsx`, и включается одним флагом в `lib/muted.ts`.
 */
export default async function Page({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  const language = isLocale(locale) ? locale : "ru";
  if (!SUBSCRIPTIONS_ON) redirect(href(language));
  return <Real params={params} />;
}
