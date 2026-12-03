-- Tahlilchi database schema (Supabase / Postgres).
-- All money is stored as integer so'm (no floats).
-- Run the whole file in the Supabase SQL editor. It is safe to run again:
-- every statement is "if not exists" / "or replace".

create table if not exists users (
  id bigserial primary key,
  telegram_id bigint unique not null,
  language text not null default 'uz' check (language in ('uz', 'ru', 'en')),
  created_at timestamptz default now()
);

create table if not exists stores (
  id bigserial primary key,
  name text not null,
  name_latin text,
  tax_id text,                               -- STIR/INN
  address text,
  unique (tax_id, name)
);

create table if not exists products (
  id bigserial primary key,
  canonical_name text not null,              -- e.g. 'milk'
  unit text not null,                        -- 'l' | 'kg' | 'pcs' | ...
  unit_size numeric not null default 1,      -- e.g. 1.0 for 1 L
  category text not null,                    -- food | pharmacy | household | transport | other
  unique (canonical_name, unit, unit_size)
);

create table if not exists purchases (
  id bigserial primary key,
  user_id bigint references users(id) on delete cascade,
  store_id bigint references stores(id),
  purchased_at timestamptz,
  link_method text not null check (link_method in ('album', 'manual', 'auto')),
  cross_check_status text not null default 'single'
    check (cross_check_status in ('single', 'match', 'mismatch', 'partial')),
  created_at timestamptz default now()
);

create table if not exists receipts (
  id bigserial primary key,
  user_id bigint references users(id) on delete cascade,
  purchase_id bigint references purchases(id) on delete set null,
  receipt_kind text not null default 'cashier'
    check (receipt_kind in ('cashier', 'fiscal', 'card_slip', 'other')),
  is_primary boolean default true,           -- only the primary receipt of a purchase feeds price_observations
  store_id bigint references stores(id),
  purchased_at timestamptz,
  total integer,
  vat integer,
  payment_method text,
  qr_raw text,
  fiscal_status text not null default 'no_qr'
    check (fiscal_status in ('no_qr', 'qr_unverified', 'verified', 'mismatch')),
  fiscal_total integer,
  image_path text,
  image_hash text,
  raw_json jsonb,
  confirmed boolean default false,
  created_at timestamptz default now(),
  -- Dedup is per user (F2): the same photo from two users is two receipts.
  unique (user_id, image_hash)
);

create table if not exists receipt_items (
  id bigserial primary key,
  receipt_id bigint references receipts(id) on delete cascade,
  name_raw text not null,
  product_id bigint references products(id),
  qty numeric,
  unit_price integer,
  line_total integer
);

create table if not exists price_observations (
  id bigserial primary key,
  product_id bigint references products(id),
  store_id bigint references stores(id),
  unit_price integer not null,               -- price per product unit_size
  observed_at timestamptz not null,
  source text not null check (source in ('user', 'seed')),
  receipt_item_id bigint references receipt_items(id) on delete cascade
);

create table if not exists flags (
  id bigserial primary key,
  receipt_id bigint references receipts(id) on delete cascade,
  purchase_id bigint references purchases(id) on delete cascade, -- set for cross_check flags
  type text not null
    check (type in ('math', 'vat', 'fiscal', 'overcharge', 'low_confidence', 'cross_check')),
  detail jsonb not null,
  created_at timestamptz default now()
);
-- For databases created from an earlier version of this file.
alter table flags add column if not exists created_at timestamptz default now();

-- /dashboard links (F11 page 3). The bot stores a random token; the dashboard
-- passes it to dashboard_my_receipts() below. Expired rows are useless and can be purged.
create table if not exists dashboard_tokens (
  token text primary key,
  user_id bigint not null references users(id) on delete cascade,
  expires_at timestamptz not null,
  created_at timestamptz default now()
);

-- Training dataset (opt-in). One row per receipt of a user who agreed with /consent.
-- model_output is the extraction exactly as the model returned it and is never edited.
-- label is the best known truth: it starts as model_output and is replaced when the
-- user confirms or edits the receipt, or when the team verifies it by hand.
alter table users add column if not exists training_consent boolean not null default false;
alter table users add column if not exists consent_at timestamptz;

create table if not exists training_samples (
  id bigserial primary key,
  receipt_id bigint unique not null references receipts(id) on delete cascade,
  user_id bigint not null references users(id) on delete cascade,
  image_path text not null,                  -- same object as receipts.image_path (private bucket)
  image_width integer,
  image_height integer,
  qr_raw text,
  model text,
  prompt_version text,                       -- hash of the extraction prompt + schema
  input_tokens integer,
  output_tokens integer,
  latency_ms integer,
  model_output jsonb not null,
  label jsonb not null,
  label_source text not null default 'model'
    check (label_source in ('model', 'user_confirmed', 'user_edited', 'team_verified')),
  edited_fields text[] not null default '{}',
  fiscal_total integer,                      -- total from soliq.uz: an independent check of label.total
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

create index if not exists receipts_user_idx on receipts (user_id, created_at desc);
create index if not exists receipt_items_receipt_idx on receipt_items (receipt_id);
create index if not exists price_obs_product_idx on price_observations (product_id, observed_at desc);
create index if not exists flags_receipt_idx on flags (receipt_id);
create index if not exists flags_purchase_idx on flags (purchase_id);
create index if not exists training_samples_source_idx on training_samples (label_source, created_at);
create index if not exists receipts_purchase_idx on receipts (purchase_id);
create index if not exists purchases_user_idx on purchases (user_id, created_at desc);
create index if not exists receipt_items_product_idx on receipt_items (product_id);
create index if not exists price_obs_item_idx on price_observations (receipt_item_id);
create index if not exists products_name_idx on products (canonical_name);

-- Row-level security: the bot uses the service key (bypasses RLS).
-- The dashboard (anon key) can read only the aggregate views below.
alter table users enable row level security;
alter table stores enable row level security;
alter table products enable row level security;
alter table purchases enable row level security;
alter table receipts enable row level security;
alter table receipt_items enable row level security;
alter table price_observations enable row level security;
alter table flags enable row level security;
alter table dashboard_tokens enable row level security;
alter table training_samples enable row level security;
-- No policies: with RLS on and no policy, the anon key reads nothing from these tables.

-- Aggregate views for the public dashboard (no user data).
create or replace view v_prices_by_store as
select
  p.id as product_id,
  p.canonical_name,
  p.unit,
  p.unit_size,
  p.category,
  s.id as store_id,
  coalesce(s.name_latin, s.name) as store_name,
  percentile_cont(0.5) within group (order by po.unit_price)::integer as median_unit_price,
  count(*) as observations,
  max(po.observed_at) as last_seen
from price_observations po
join products p on p.id = po.product_id
join stores s on s.id = po.store_id
where po.observed_at > now() - interval '30 days'
group by p.id, s.id;

-- cross_check flags belong to a purchase (receipt_id is null), so the store
-- comes from the receipt or, failing that, from the purchase.
create or replace view v_flags_by_store as
select
  s.id as store_id,
  coalesce(s.name_latin, s.name) as store_name,
  f.type,
  count(*) as flag_count
from flags f
left join receipts r on r.id = f.receipt_id
left join purchases pu on pu.id = f.purchase_id
join stores s on s.id = coalesce(r.store_id, pu.store_id)
where f.type <> 'low_confidence'
group by s.id, f.type;

-- Recent flags for the "Flags" page: store, type and the check name only (no user data).
create or replace view v_recent_flags as
select
  f.id,
  f.created_at,
  f.type,
  f.detail ->> 'check' as check_name,
  coalesce(s.name_latin, s.name) as store_name
from flags f
left join receipts r on r.id = f.receipt_id
left join purchases pu on pu.id = f.purchase_id
join stores s on s.id = coalesce(r.store_id, pu.store_id)
where f.type <> 'low_confidence'
order by f.created_at desc
limit 50;

-- Headline numbers for the dashboard home page (counts only, no user data).
create or replace view v_public_stats as
select
  (select count(*) from receipts) as receipts_checked,
  (select count(distinct f.receipt_id) from flags f
     where f.receipt_id is not null and f.type <> 'low_confidence') as receipts_with_problems,
  (select count(*) from receipts where fiscal_status = 'verified') as fiscal_verified,
  (select count(*) from receipts where fiscal_status = 'mismatch') as fiscal_mismatch,
  (select count(*) from receipts where fiscal_status = 'no_qr') as fiscal_no_qr,
  (select count(*) from flags where type = 'overcharge') as overcharges,
  (select count(distinct store_id) from price_observations
     where observed_at > now() - interval '30 days') as stores_with_prices,
  (select count(distinct product_id) from price_observations
     where observed_at > now() - interval '30 days') as products_with_prices;

grant select on v_public_stats to anon;
grant select on v_prices_by_store to anon;
grant select on v_flags_by_store to anon;
grant select on v_recent_flags to anon;

-- "My receipts" page (F11 page 3). The anon key may call this function only;
-- it returns one user's data when given an unexpired token from /dashboard.
create or replace function dashboard_my_receipts(p_token text)
returns jsonb
language plpgsql
stable
security definer
set search_path = public
as $$
declare
  v_user bigint;
begin
  select user_id into v_user
  from dashboard_tokens
  where token = p_token and expires_at > now();
  if v_user is null then
    return null;
  end if;

  return jsonb_build_object(
    'receipts', coalesce((
      select jsonb_agg(jsonb_build_object(
        'id', r.id,
        'purchase_id', r.purchase_id,
        'cross_check_status', pu.cross_check_status,
        'receipt_kind', r.receipt_kind,
        'is_primary', r.is_primary,
        'store_name', coalesce(s.name_latin, s.name),
        'purchased_at', coalesce(r.purchased_at, r.created_at),
        'total', r.total,
        'fiscal_status', r.fiscal_status,
        'fiscal_total', r.fiscal_total,
        'vat', r.vat,
        'items', coalesce((
          select jsonb_agg(jsonb_build_object('name', ri.name_raw, 'qty', ri.qty,
                                              'unit_price', ri.unit_price, 'line_total', ri.line_total)
                           order by ri.id)
          from receipt_items ri where ri.receipt_id = r.id
        ), '[]'::jsonb),
        'flags', coalesce((
          select jsonb_agg(jsonb_build_object('type', f.type, 'detail', f.detail))
          from flags f
          where f.receipt_id = r.id and f.type <> 'low_confidence'
        ), '[]'::jsonb)
      ) order by coalesce(r.purchased_at, r.created_at) desc)
      from receipts r
      left join stores s on s.id = r.store_id
      left join purchases pu on pu.id = r.purchase_id
      where r.user_id = v_user
    ), '[]'::jsonb),
    'purchase_flags', coalesce((
      select jsonb_agg(jsonb_build_object('purchase_id', f.purchase_id, 'detail', f.detail))
      from flags f
      join purchases pu on pu.id = f.purchase_id
      where pu.user_id = v_user and f.type = 'cross_check'
    ), '[]'::jsonb),
    -- Spending by month and category, counting each purchase once (primary receipts only).
    'monthly', coalesce((
      select jsonb_agg(jsonb_build_object('month', x.month, 'category', x.category, 'amount', x.amount)
                       order by x.month, x.category)
      from (
        select
          to_char(date_trunc('month', coalesce(r.purchased_at, r.created_at)), 'YYYY-MM') as month,
          coalesce(p.category, 'other') as category,
          sum(ri.line_total) as amount
        from receipts r
        join receipt_items ri on ri.receipt_id = r.id
        left join products p on p.id = ri.product_id
        where r.user_id = v_user and r.is_primary
        group by 1, 2
      ) x
    ), '[]'::jsonb)
  );
end;
$$;

revoke all on function dashboard_my_receipts(text) from public;
grant execute on function dashboard_my_receipts(text) to anon;

-- One receipt for the detail page (F11 page 3). Same token check; null if the token is bad,
-- expired, or the receipt belongs to someone else. The web server turns image_path into a
-- short-lived signed URL with the service key (the bucket stays private).
create or replace function dashboard_my_receipt(p_token text, p_receipt_id bigint)
returns jsonb
language plpgsql
stable
security definer
set search_path = public
as $$
declare
  v_user bigint;
begin
  select user_id into v_user from dashboard_tokens where token = p_token and expires_at > now();
  if v_user is null then
    return null;
  end if;

  return (
    select jsonb_build_object(
      'id', r.id,
      'purchase_id', r.purchase_id,
      'receipt_kind', r.receipt_kind,
      'store_name', coalesce(s.name_latin, s.name),
      'store_tax_id', s.tax_id,
      'purchased_at', r.purchased_at,
      'created_at', r.created_at,
      'total', r.total,
      'vat', r.vat,
      'payment_method', r.payment_method,
      'fiscal_status', r.fiscal_status,
      'fiscal_total', r.fiscal_total,
      'qr_raw', r.qr_raw,
      'fiscal_module', r.raw_json ->> 'fiscal_module',
      'fiscal_receipt_number', r.raw_json ->> 'fiscal_receipt_number',
      'fiscal_sign', r.raw_json ->> 'fiscal_sign',
      'image_path', r.image_path,
      'items', coalesce((
        select jsonb_agg(jsonb_build_object('name', ri.name_raw, 'qty', ri.qty,
                                            'unit_price', ri.unit_price, 'line_total', ri.line_total)
                         order by ri.id)
        from receipt_items ri where ri.receipt_id = r.id
      ), '[]'::jsonb),
      'flags', coalesce((
        select jsonb_agg(jsonb_build_object('type', f.type, 'detail', f.detail))
        from flags f where f.receipt_id = r.id and f.type <> 'low_confidence'
      ), '[]'::jsonb),
      'purchase_flags', coalesce((
        select jsonb_agg(f.detail) from flags f
        where r.purchase_id is not null and f.purchase_id = r.purchase_id and f.type = 'cross_check'
      ), '[]'::jsonb)
    )
    from receipts r
    left join stores s on s.id = r.store_id
    where r.id = p_receipt_id and r.user_id = v_user
  );
end;
$$;

revoke all on function dashboard_my_receipt(text, bigint) from public;
grant execute on function dashboard_my_receipt(text, bigint) to anon;

-- Private bucket for receipt photos ({telegram_id}/{image_hash}.jpg).
insert into storage.buckets (id, name, public)
values ('receipts', 'receipts', false)
on conflict (id) do nothing;
