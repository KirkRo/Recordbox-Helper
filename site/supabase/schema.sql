-- Схема базы rbmate. Выполнить один раз в Supabase: SQL Editor -> New query.
--
-- Таблица ровно одна. Учётные записи Supabase ведёт сам, в auth.users, дублировать
-- их незачем. Здесь лежит только то, чего Supabase не знает: какой у человека
-- тариф, какой выдан ключ и до какого числа оплачено.
--
-- Ключ хранится, а не считается на лету, по одной причине: если алгоритм когда-то
-- изменится, у уже заплативших ключ обязан остаться прежним.

create table if not exists public.subscriptions (
  user_id uuid primary key references auth.users (id) on delete cascade,
  email text not null,
  tier text not null default 'free' check (tier in ('free', 'lite', 'pro')),
  licence_key text not null default '',
  status text not null default 'none',
  stripe_customer_id text,
  stripe_subscription_id text,
  current_period_end timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists subscriptions_customer_idx
  on public.subscriptions (stripe_customer_id);

-- Построчный доступ. Без этого публичный ключ открывал бы всю таблицу всем:
-- он на то и публичный, что лежит прямо в коде страницы.
alter table public.subscriptions enable row level security;

drop policy if exists "видно только свою подписку" on public.subscriptions;
create policy "видно только свою подписку"
  on public.subscriptions for select
  using (auth.uid() = user_id);

-- Права на запись не выдаются никому. Строку создаёт и меняет только служебный
-- ключ — из обработчика уведомлений Stripe. Иначе человек мог бы выписать себе
-- тариф Pro одним запросом из консоли браузера.

-- Новому пользователю сразу заводится строка с бесплатным тарифом: тогда кабинету
-- не нужно разбираться, чего ещё нет.
create or replace function public.on_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.subscriptions (user_id, email)
  values (new.id, coalesce(new.email, ''))
  on conflict (user_id) do nothing;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.on_new_user();

-- Отметка времени последнего изменения — чтобы было видно, когда приходила оплата.
create or replace function public.touch_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists subscriptions_touch on public.subscriptions;
create trigger subscriptions_touch
  before update on public.subscriptions
  for each row execute function public.touch_updated_at();
