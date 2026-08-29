"use client";

/**
 * PostHog: сколько людей зашло и куда нажали.
 *
 * Два правила, от которых нельзя отступать.
 *
 * **Без ключа ничего не происходит.** Не настроено — компонент просто не делает
 * ничего. Иначе сборка на GitHub и запуск из исходников требовали бы настоящих
 * ключей аналитики, а это глупо.
 *
 * **Личное не собираем.** Ни почта, ни ключ подписки, ни идентификатор человека
 * сюда не уходят. Считаем только страницы: сколько раз открыли и откуда пришли.
 * Это ровно тот минимум, ради которого аналитика вообще ставится.
 */

import { usePathname, useSearchParams } from "next/navigation";
import posthog from "posthog-js";
import { Suspense, useEffect } from "react";

import { env } from "@/lib/env";

function Tracker() {
  const pathname = usePathname();
  const search = useSearchParams();

  useEffect(() => {
    if (!env.posthogKey) return;
    if (!posthog.__loaded) {
      posthog.init(env.posthogKey, {
        api_host: env.posthogHost,
        // Историю переходов внутри сайта шлём сами: у Next.js переход между
        // страницами не перезагружает вкладку, и автоматический счётчик его
        // не замечает.
        capture_pageview: false,
        // Записи экрана не ведём: человек не подписывался на то, чтобы за ним
        // смотрели.
        disable_session_recording: true,
        persistence: "localStorage",
      });
    }
    const query = search?.toString();
    posthog.capture("$pageview", {
      $current_url: window.location.origin + pathname + (query ? `?${query}` : ""),
    });
  }, [pathname, search]);

  return null;
}

export function Analytics() {
  if (!env.posthogKey) return null;
  // useSearchParams требует границы ожидания, иначе вся страница перестаёт
  // собираться заранее и начинает рисоваться на каждый запрос.
  return (
    <Suspense fallback={null}>
      <Tracker />
    </Suspense>
  );
}
