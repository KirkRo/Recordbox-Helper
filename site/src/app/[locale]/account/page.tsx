/**
 * Личный кабинет: какой тариф и какой ключ вписать в программу.
 *
 * Страница серверная: ключ подписки не должен приезжать в браузер отдельным
 * запросом, который потом видно в консоли. Он просто уже нарисован в разметке
 * для того, кто вошёл.
 */

import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { PageTop } from "@/components/page-top";
import { authReady } from "@/lib/env";
import { dict, href, isLocale } from "@/lib/i18n";
import { PLAN_BY_NAME, type Tier } from "@/lib/plans";
import { serverClient } from "@/lib/supabase/server";
import type { Subscription } from "@/lib/supabase/types";

import { SignOut } from "./sign-out";

export const dynamic = "force-dynamic";

export default async function Account({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = dict(locale).account;
  const plans = dict(locale).plans;

  if (!authReady) {
    return (
      <main className="mx-auto max-w-2xl px-4 py-16">
        <h1 className="text-3xl font-extrabold">{t.title}</h1>
        <div className="card mt-6 p-6 text-ink-dim">{t.notConfigured}</div>
      </main>
    );
  }

  const supabase = await serverClient();
  const { data } = (await supabase?.auth.getUser()) ?? { data: { user: null } };
  const user = data?.user;
  if (!user) redirect(href(locale, "login"));

  const { data: row } = await supabase!
    .from("subscriptions")
    .select("*")
    .eq("user_id", user.id)
    .maybeSingle<Subscription>();

  const tier: Tier = (row?.tier as Tier) ?? "free";
  const plan = PLAN_BY_NAME[tier];
  const key = row?.licence_key ?? "";

  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <PageTop locale={locale} />
      <h1 className="mt-4 text-3xl font-extrabold">{t.title}</h1>
      <p className="mt-2 text-ink-dim">{user.email}</p>

      <div className="card mt-8 p-6">
        <div className="label">{t.plan}</div>
        <div className="mt-1 text-2xl font-bold">{plans[plan.name].title}</div>
        <p className="mt-2 text-ink-dim">{plans[plan.name].tagline}</p>
        {row?.current_period_end && (
          <p className="mt-3 font-mono text-sm text-ink-faint">
            {t.paidUntil(
              new Date(row.current_period_end).toLocaleDateString(
                locale === "en" ? "en-GB" : "ru",
              ),
            )}
          </p>
        )}
      </div>

      {key ? (
        <div className="card mt-4 p-6">
          <div className="label">{t.keyLabel}</div>
          <div className="mt-2 font-mono text-2xl tracking-wider text-mint select-all">
            {key}
          </div>
          <p className="mt-4 text-sm text-ink-dim">
            {t.keyHint} {t.keyOwner(user.email ?? "")}
          </p>
        </div>
      ) : (
        <div className="card mt-4 p-6 text-ink-dim">
          {t.noKey}
          <div className="mt-4">
            <Link href={href(locale, "pricing")} className="text-mint hover:underline">
              {t.noKeyLink}
            </Link>
          </div>
        </div>
      )}

      <div className="mt-8">
        <SignOut label={t.signOut} locale={locale} />
      </div>
    </main>
  );
}
