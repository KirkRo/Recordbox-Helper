/**
 * Ключи подписки. Тот же алгоритм, что в программе, в `rbmate/licence.py`.
 *
 * Ключ выдаётся здесь, на сайте, после оплаты, а проверяется там, на компьютере
 * пользователя. Значит, обе половины обязаны считать его одинаково. Если менять —
 * менять сразу в двух местах, иначе выданные ключи перестанут приниматься.
 *
 * Сразу о главном, чтобы не было недоразумений: **это не защита**. Программа
 * стоит у человека, проверка идёт там же, обойти её может любой, кто откроет
 * исходники. Ключ подтверждает оплату, а не запирает дверь. Так же написано и в
 * самой программе, и на экране «Подписка».
 */

import { createHmac } from "crypto";

/** Соль лежит в открытую, и это осознанно: прятать её бессмысленно. */
const SALT = "rbmate-2026";

export const FREE = "free";
export const LITE = "lite";
export const PRO = "pro";

export type Tier = typeof FREE | typeof LITE | typeof PRO;

/** Буква в ключе, по которой видно тариф. */
const LETTERS: Record<string, string> = { [LITE]: "L", [PRO]: "P" };

const KEY_PATTERN = /^RBM-([LP])([A-Z0-9]{3})-([A-Z0-9]{4})-([A-Z0-9]{4})$/;

/**
 * Ключ по имени владельца и тарифу.
 *
 * Имя владельца — то же самое, что человек потом впишет в программе. Проще
 * всего брать почту, по которой он платил: её он точно не забудет.
 */
export function makeKey(owner: string, tier: Tier = PRO): string {
  const letter = LETTERS[tier];
  if (!letter) {
    throw new Error(`платного тарифа "${tier}" нет`);
  }
  const digest = createHmac("sha256", SALT)
    .update(`${tier}:${owner}`, "utf8")
    .digest("hex")
    .toUpperCase();
  const body = digest.replace(/[^A-Z0-9]/g, "").slice(0, 11);
  return `RBM-${letter}${body.slice(0, 3)}-${body.slice(3, 7)}-${body.slice(7, 11)}`;
}

/** Какой тариф зашит в ключе. Неразборчивый ключ — бесплатный. */
export function tierOfKey(key: string): Tier {
  const match = KEY_PATTERN.exec((key || "").trim().toUpperCase());
  if (!match) return FREE;
  return match[1] === "P" ? PRO : LITE;
}

export function keyLooksRight(key: string): boolean {
  return KEY_PATTERN.test((key || "").trim().toUpperCase());
}
