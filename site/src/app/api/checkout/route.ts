/**
 * Начало оплаты: заводит сессию Stripe Checkout и отдаёт ссылку на неё.
 *
 * Форму оплаты рисует сам Stripe, у себя. Это осознанно: номер карты не должен
 * проходить через наш сайт даже мельком — тогда с нас нечего взять, и требования
 * к безопасности платёжных данных выполняет Stripe, а не мы.
 */

import { NextResponse } from "next/server";

import { env, paymentsReady, priceFor } from "@/lib/env";
import { stripe } from "@/lib/stripe";
import { serverClient } from "@/lib/supabase/server";

export async function POST(request: Request) {
  if (!paymentsReady) {
    return NextResponse.json(
      { error: "Приём оплаты пока не настроен: нет ключа Stripe." },
      { status: 503 },
    );
  }

  const body = await request.json().catch(() => ({}));
  const tier = body?.tier === "pro" ? "pro" : "lite";
  const price = priceFor(tier);
  if (!price) {
    return NextResponse.json(
      { error: `Для тарифа ${tier} не задана цена в Stripe.` },
      { status: 503 },
    );
  }

  const supabase = await serverClient();
  const { data } = (await supabase?.auth.getUser()) ?? { data: { user: null } };
  const user = data?.user;
  if (!user) {
    return NextResponse.json({ error: "Сначала войдите." }, { status: 401 });
  }

  const client = stripe();
  if (!client) {
    return NextResponse.json({ error: "Stripe не настроен." }, { status: 503 });
  }

  const session = await client.checkout.sessions.create({
    mode: "subscription",
    line_items: [{ price, quantity: 1 }],
    customer_email: user.email ?? undefined,
    // По этим двум полям обработчик уведомлений потом поймёт, кому засчитать
    // оплату. Полагаться на почту нельзя: её можно поменять.
    client_reference_id: user.id,
    subscription_data: { metadata: { user_id: user.id, tier } },
    metadata: { user_id: user.id, tier },
    success_url: `${env.siteUrl}/kabinet?paid=1`,
    cancel_url: `${env.siteUrl}/tarify?canceled=1`,
    locale: "ru",
  });

  return NextResponse.json({ url: session.url });
}
