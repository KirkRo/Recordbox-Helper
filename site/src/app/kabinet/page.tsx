/**
 * Личный кабинет: какой тариф и какой ключ вписать в программу.
 *
 * Страница серверная: ключ подписки не должен приезжать в браузер каким-то
 * запросом, который потом видно в консоли. Он просто уже нарисован в разметке
 * для того, кто вошёл.
 */

import Link from "next/link";
import { redirect } from "next/navigation";

import { authReady } from "@/lib/env";
import { PLAN_BY_NAME, type Tier } from "@/lib/plans";
import { serverClient } from "@/lib/supabase/server";
import type { Subscription } from "@/lib/supabase/types";

import { SignOut } from "./sign-out";

export const dynamic = "force-dynamic";

export default async function Kabinet() {
  if (!authReady) {
    return (
      <main className="mx-auto max-w-2xl px-4 py-16">
        <h1 className="text-3xl font-extrabold">Кабинет</h1>
        <div className="card mt-6 p-6 text-ink-dim">
          Вход пока не настроен: не заданы ключи Supabase. Смотрите{" "}
          <code className="font-mono text-mint">.env.example</code>.
        </div>
      </main>
    );
  }

  const supabase = await serverClient();
  const { data } = (await supabase?.auth.getUser()) ?? { data: { user: null } };
  const user = data?.user;
  if (!user) redirect("/vhod");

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
      <Link href="/" className="label hover:text-mint">
        ← rbmate
      </Link>
      <h1 className="mt-4 text-3xl font-extrabold">Кабинет</h1>
      <p className="mt-2 text-ink-dim">{user.email}</p>

      <div className="card mt-8 p-6">
        <div className="label">тариф</div>
        <div className="mt-1 text-2xl font-bold">{plan.title}</div>
        <p className="mt-2 text-ink-dim">{plan.tagline}</p>
        {row?.current_period_end && (
          <p className="mt-3 font-mono text-sm text-ink-faint">
            оплачено до {new Date(row.current_period_end).toLocaleDateString("ru-RU")}
          </p>
        )}
      </div>

      {key ? (
        <div className="card mt-4 p-6">
          <div className="label">ключ для программы</div>
          <div className="mt-2 font-mono text-2xl tracking-wider text-mint select-all">
            {key}
          </div>
          <p className="mt-4 text-sm text-ink-dim">
            В программе: «Подписка» → вставить ключ. Именем владельца укажите{" "}
            <span className="font-mono text-ink">{user.email}</span> — ключ
            посчитан именно от неё.
          </p>
        </div>
      ) : (
        <div className="card mt-4 p-6 text-ink-dim">
          Ключа пока нет: бесплатный тариф в нём не нуждается. Всё, без чего
          нельзя научиться сводить, работает и так.
          <div className="mt-4">
            <Link href="/tarify" className="text-mint hover:underline">
              Что добавляют платные тарифы →
            </Link>
          </div>
        </div>
      )}

      <div className="mt-8">
        <SignOut />
      </div>
    </main>
  );
}
