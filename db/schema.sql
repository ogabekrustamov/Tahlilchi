-- Tahlilchi database schema (Supabase / Postgres).
-- All money is stored as integer so'm (no floats).
-- Run in the Supabase SQL editor, then create a PRIVATE storage bucket named `receipts`.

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
  detail jsonb not null
);

create index if not exists receipts_user_idx on receipts (user_id, created_at desc);
create index if not exists receipt_items_receipt_idx on receipt_items (receipt_id);
create index if not exists price_obs_product_idx on price_observations (product_id, observed_at desc);
create index if not exists flags_receipt_idx on flags (receipt_id);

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

create or replace view v_flags_by_store as
select
  s.id as store_id,
  coalesce(s.name_latin, s.name) as store_name,
  f.type,
  count(*) as flag_count
from flags f
join receipts r on r.id = f.receipt_id
join stores s on s.id = r.store_id
group by s.id, f.type;

grant select on v_prices_by_store to anon;
grant select on v_flags_by_store to anon;
