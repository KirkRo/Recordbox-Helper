/**
 * Уведомления от Stripe: оплатили, продлили, отменили.
 *
 * Это единственное место, где подписка появляется в базе. Не после возврата
 * человека на сайт — вернуться он может и не дойдя до оплаты, а браузер вообще
 * закрыть. Правду знает только Stripe, и он присылает её сюда.
 *
 * Подпись проверяется обязательно. Без проверки любой, кто узнает адрес, выпишет
 * себе Pro обычным curl.
 */

import { NextResponse } from "next/server";
import type Stripe from "stripe";

import { env } from "@/lib/env";
import { makeKey, type Tier } from "@/lib/licence";
import { stripe } from "@/lib/stripe";
import { adminClient } from "@/lib/supabase/server";

/** Тело нужно сырым, побайтно: Stripe считает подпись именно по нему. */
export const runtime = "nodejs";

type Row = {
  tier: Tier;
  status: string;
  licence_key: string;
  stripe_customer_id: string | null;
  stripe_subscription_id: string | null;
  current_period_end: string | null;
};

async function saveSubscription(userId: string, email: string, row: Row) {
  const db = adminClient();
  if (!db) {
    console.error("Нет служебного ключа Supabase — подписку записать некуда");
    return;
  }
  const { error } = await db
    .from("subscriptions")
    .upsert({ user_id: userId, email, ...row }, { onConflict: "user_id" });
  if (error) {
    console.error("Не удалось записать подписку:", error.message);
  }
}

function periodEnd(subscription: Stripe.Subscription): string | null {
  const item = subscription.items?.data?.[0];
  const seconds = item?.current_period_end;
  return typeof seconds === "number" ? new Date(seconds * 1000).toISOString() : null;
}

export async function POST(request: Request) {
  const client = stripe();
  if (!client || !env.stripeWebhookSecret) {
    return NextResponse.json({ error: "Stripe не настроен." }, { status: 503 });
  }

  const signature = request.headers.get("stripe-signature");
  if (!signature) {
    return NextResponse.json({ error: "Нет подписи." }, { status: 400 });
  }

  const raw = await request.text();
  let event: Stripe.Event;
  try {
    event = client.webhooks.constructEvent(raw, signature, env.stripeWebhookSecret);
  } catch (error) {
    // Не разбираем причину: снаружи это всегда одно и то же — подпись не сошлась.
    console.warn("Уведомление с неверной подписью отклонено:", error);
    return NextResponse.json({ error: "Подпись не сошлась." }, { status: 400 });
  }

  switch (event.type) {
    case "checkout.session.completed": {
      const session = event.data.object;
      const userId = session.client_reference_id ?? session.metadata?.user_id ?? "";
      const tier = (session.metadata?.tier as Tier) ?? "lite";
      const email = session.customer_details?.email ?? session.customer_email ?? "";
      if (!userId) break;

      let end: string | null = null;
      if (typeof session.subscription === "string") {
        const subscription = await client.subscriptions.retrieve(session.subscription);
        end = periodEnd(subscription);
      }

      await saveSubscription(userId, email, {
        tier,
        status: "active",
        // Ключ считаем от почты: её человек впишет в программе как имя владельца.
        licence_key: makeKey(email || userId, tier),
        stripe_customer_id:
          typeof session.customer === "string" ? session.customer : null,
        stripe_subscription_id:
          typeof session.subscription === "string" ? session.subscription : null,
        current_period_end: end,
      });
      break;
    }

    case "customer.subscription.updated":
    case "customer.subscription.deleted": {
      const subscription = event.data.object;
      const userId = subscription.metadata?.user_id ?? "";
      const tier = (subscription.metadata?.tier as Tier) ?? "lite";
      if (!userId) break;

      // Подписка кончилась — тариф падает до бесплатного. Ключ при этом остаётся
      // в базе: человек заплатил за прошедший месяц, и стирать след оплаты
      // незачем. Программа всё равно спрашивает не базу, а свой ключ.
      const alive = subscription.status === "active" || subscription.status === "trialing";
      const db = adminClient();
      if (!db) break;
      await db
        .from("subscriptions")
        .update({
          tier: alive ? tier : "free",
          status: subscription.status,
          current_period_end: periodEnd(subscription),
        })
        .eq("user_id", userId);
      break;
    }

    default:
      // Остальные события Stripe шлёт десятками. Молча подтверждаем: иначе он
      // будет повторять их сутками и в конце концов отключит адрес.
      break;
  }

  return NextResponse.json({ received: true });
}
