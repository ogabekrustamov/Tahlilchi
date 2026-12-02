# Tahlilchi: Technical Spec (receipts MVP)

> Hand this file to Claude Code at the start of the project (save it as `SPEC.md` in the repo root and say: "Read SPEC.md and build milestone M1"). Build one milestone at a time, commit after each feature, and keep the README current.

## 1. Goal

Tahlilchi is a Telegram bot plus a small web dashboard that protects shoppers in Uzbekistan. A user sends a photo of a shop receipt. In under 10 seconds the bot replies with:

1. The extracted receipt (store, date, items, VAT, total, payment method).
2. A fiscal check: is the receipt's QR code present, and does it match the tax portal (soliq.uz)?
3. Math and VAT checks on the receipt itself.
4. Price comparison: each item's price against prices seen at other stores, with an **overcharge flag** when it is far above the median.
5. On request, a **complaint draft** in Uzbek or Russian that the user copies and sends themselves.
6. When one purchase has **more than one receipt** (e.g. the cashier's receipt plus the fiscal receipt, or a receipt plus a card terminal slip), a **cross-check** that the products, quantities, prices and totals are the same on all of them.

Hackathon track: consumer rights protection and competition. The pitch is "verify every receipt, catch overcharging, make prices transparent."

Team: 3 people over 2 days (roles: **AI**, **Bot**, **Web + Pitch**). There is a midterm check partway through, so a working end-to-end flow, README and architecture description must exist by the end of Day 1 morning.

## 2. Tech stack

| Layer | Choice |
| --- | --- |
| Language | Python 3.12 (backend + bot), TypeScript (dashboard) |
| Bot | aiogram 3, long polling |
| Backend core | Plain Python package `core/` (FastAPI only if the dashboard needs an endpoint the DB can't serve) |
| AI | Anthropic Python SDK. `claude-sonnet-5-5` for receipt extraction and complaint drafts; `claude-haiku-5-5` for product-name normalization |
| Image | Pillow (EXIF rotation, resize), pyzbar with OpenCV `QRCodeDetector` fallback |
| HTTP / parsing | httpx, BeautifulSoup4 |
| Matching | rapidfuzz (item names across receipts) |
| Database + storage | Supabase (Postgres + private storage bucket `receipts`) via `supabase-py` |
| Dashboard | Next.js (App Router) + Recharts, deployed on Vercel, reads Supabase with the anon key and row-level security |
| Hosting | Railway (bot worker) |
| Tests | pytest |

Use the `claude-api` skill when writing Anthropic SDK code. Use structured outputs (`output_config.format` with a JSON schema) for extraction, check `stop_reason` (handle `refusal` by telling the user and offering manual entry), and read the text block, not `content[0]`, since thinking blocks may come first.

## 3. Repo layout

```text
tahlilchi/
  bot/
    main.py           # entry point, dispatcher, polling
    handlers/         # start, photo, stats, narx, delete, complaint, callbacks
    keyboards.py
    texts/            # uz.json, ru.json, en.json
  core/
    preprocess.py     # rotate, resize, hash
    qr.py             # decode fiscal QR
    extract.py        # Claude call -> Receipt model
    validate.py       # math, VAT, date checks -> list[Flag]
    fiscal.py         # soliq.uz check
    normalize.py      # item name -> canonical product (Haiku)
    prices.py         # median, overcharge, cheapest store
    complaint.py      # complaint draft (Sonnet)
    crosscheck.py     # group receipts into purchases, compare items/prices/totals
    models.py         # pydantic models: Receipt, Item, Flag, FiscalResult
    pipeline.py       # process_receipt(image_bytes, user) -> ReceiptResult
    db.py             # Supabase client and queries
  db/
    schema.sql
    seed.sql          # seed stores, products, price_observations (source='seed')
  web/                # Next.js dashboard
  tests/
    fixtures/         # 15+ labeled receipts: image + expected.json
    test_validate.py
    test_prices.py
    test_qr.py
    eval_accuracy.py  # runs extraction on fixtures, prints accuracy
  .env.example
  README.md
  SPEC.md
```

## 4. Environment variables

```text
ANTHROPIC_API_KEY=
TELEGRAM_BOT_TOKEN=
SUPABASE_URL=
SUPABASE_SERVICE_KEY=        # backend only, never in web/
NEXT_PUBLIC_SUPABASE_URL=
NEXT_PUBLIC_SUPABASE_ANON_KEY=
EXTRACT_MODEL=claude-sonnet-5-5
NORMALIZE_MODEL=claude-haiku-5-5
OVERCHARGE_THRESHOLD=1.30    # flag if unit price > 1.3 x median
OVERCHARGE_MIN_OBS=3
```

`.env` is in `.gitignore`. Never commit keys.

## 5. Data model (`db/schema.sql`)

All money is stored as **integer so'm** (no floats).

```sql
create table users (
  id bigserial primary key,
  telegram_id bigint unique not null,
  language text not null default 'uz',      -- 'uz' | 'ru' | 'en'
  created_at timestamptz default now()
);

create table stores (
  id bigserial primary key,
  name text not null,
  name_latin text,
  tax_id text,                               -- STIR/INN
  address text,
  unique (tax_id, name)
);

create table products (
  id bigserial primary key,
  canonical_name text not null,              -- e.g. 'milk'
  unit text not null,                        -- 'l' | 'kg' | 'pcs' | ...
  unit_size numeric not null default 1,      -- e.g. 1.0 for 1 L
  category text not null,                    -- food | pharmacy | household | transport | other
  unique (canonical_name, unit, unit_size)
);

create table purchases (
  id bigserial primary key,
  user_id bigint references users(id) on delete cascade,
  store_id bigint references stores(id),
  purchased_at timestamptz,
  link_method text not null,                 -- 'album' | 'manual' | 'auto'
  cross_check_status text not null default 'single', -- single | match | mismatch | partial
  created_at timestamptz default now()
);

create table receipts (
  id bigserial primary key,
  user_id bigint references users(id) on delete cascade,
  purchase_id bigint references purchases(id) on delete set null,
  receipt_kind text not null default 'cashier', -- cashier | fiscal | card_slip | other
  is_primary boolean default true,           -- only the primary receipt of a purchase feeds price_observations
  store_id bigint references stores(id),
  purchased_at timestamptz,
  total integer,
  vat integer,
  payment_method text,
  qr_raw text,
  fiscal_status text not null default 'no_qr', -- no_qr | qr_unverified | verified | mismatch
  fiscal_total integer,
  image_path text,
  image_hash text unique,
  raw_json jsonb,
  confirmed boolean default false,
  created_at timestamptz default now()
);

create table receipt_items (
  id bigserial primary key,
  receipt_id bigint references receipts(id) on delete cascade,
  name_raw text not null,
  product_id bigint references products(id),
  qty numeric,
  unit_price integer,
  line_total integer
);

create table price_observations (
  id bigserial primary key,
  product_id bigint references products(id),
  store_id bigint references stores(id),
  unit_price integer not null,               -- price per product unit_size
  observed_at timestamptz not null,
  source text not null,                      -- 'user' | 'seed'
  receipt_item_id bigint references receipt_items(id) on delete cascade
);

create table flags (
  id bigserial primary key,
  receipt_id bigint references receipts(id) on delete cascade,
  purchase_id bigint references purchases(id) on delete cascade, -- set for cross_check flags
  type text not null,                        -- math | vat | fiscal | overcharge | low_confidence | cross_check
  detail jsonb not null
);
```

Enable row-level security. The dashboard reads only aggregate views (`v_prices_by_store`, `v_flags_by_store`) and, for the "my receipts" page, rows filtered by a signed link token (see F8).

## 6. Extraction schema (`core/models.py`)

```json
{
  "is_receipt": "boolean",
  "receipt_kind": "cashier | fiscal | card_slip | other (card_slip = bank terminal slip, usually total only)",
  "store_name": "string | null (as printed)",
  "store_name_latin": "string | null (Uzbek Latin transliteration)",
  "tax_id": "string | null",
  "datetime": "string | null (ISO 8601, Asia/Tashkent)",
  "items": [
    {"name": "string (as printed)", "qty": "number", "unit_price": "integer so'm", "line_total": "integer so'm"}
  ],
  "vat": "integer so'm | null",
  "total": "integer so'm | null",
  "payment_method": "cash | card | click | payme | uzum | other | null",
  "language": "uz-latn | uz-cyrl | ru | mixed",
  "low_confidence_fields": ["string"]
}
```

System prompt rules for extraction:
- Receipts may mix Uzbek Latin, Uzbek Cyrillic and Russian. Keep names as printed; give `store_name_latin` in Uzbek Latin.
- Amounts are integers in so'm. "125 000,00" and "125.000" both mean 125000.
- Never invent a value. If unreadable, use null and add the field name to `low_confidence_fields`.
- If the QR data is provided and contains a total, report what is printed anyway; comparison happens in code.

## 7. Features and acceptance criteria

### F1. Bot onboarding (`/start`, language)
- `/start` creates the user if new and asks for language (uz / ru / en buttons). All later texts use that language from `bot/texts/*.json`.
- **Done when:** a new Telegram account can pick a language and gets a short "send me a receipt photo" message in it.

### F2. Photo intake and preprocessing
- Accept photos and image documents (jpg/png). Download the largest size. Reply immediately with a "processing" message, then edit it with the result.
- Fix EXIF rotation, resize to max 1,500 px on the long side, JPEG quality 85. Compute SHA-256 of the original bytes.
- If `image_hash` already exists for this user, return the stored result without calling the API.
- Upload the image to the private `receipts` bucket at `{telegram_id}/{image_hash}.jpg`.
- **Done when:** sending the same photo twice makes only one API call; a sideways photo is processed upright.

### F3. QR decode (`core/qr.py`)
- Try pyzbar on the processed image, then on a grayscale + thresholded version, then OpenCV `QRCodeDetector`. Return the raw string or None.
- **Done when:** unit tests decode the QR on at least 4 of 5 fixture receipts that have a readable QR.

### F4. AI extraction (`core/extract.py`)
- One call to `EXTRACT_MODEL` with the image, the QR string (or "none"), the system prompt from section 6, and structured outputs bound to the schema. Effort `low`; raise to `medium` only if the accuracy eval improves.
- Parse into the pydantic `Receipt` model. If `is_receipt` is false, reply "this does not look like a receipt" and stop.
- On API errors: retry once, then reply with a friendly error. On `refusal`: reply that the receipt could not be processed and offer manual entry of store + total.
- Log input/output token counts per call.
- **Done when:** `tests/eval_accuracy.py` reports, on the labeled fixtures, the share of receipts with the correct total, correct date and correct item count. Target: at least 85% correct totals.

### F5. Validation (`core/validate.py`)
- Sum of `line_total` vs `total`: flag `math` if the difference is more than 1% (or more than 500 so'm).
- For each item, `qty * unit_price` vs `line_total`: flag `math` if off by more than 1%.
- If VAT is present: expected VAT is about `total * 12 / 112`; flag `vat` if off by more than 2%.
- Date in the future or more than 1 year old: flag `low_confidence`.
- Every field in `low_confidence_fields` becomes a `low_confidence` flag.
- Never silently change numbers.
- **Done when:** pytest covers each rule with a passing and a failing case.

### F6. Fiscal check (`core/fiscal.py`)
**Verify the format first (Day 1, first 2 hours):** scan 5 to 10 real receipts, record what the QR contains (URL to the tax portal's receipt page, or a parameter string), and whether that page returns the total in plain HTML or needs JavaScript. Write the findings into the README and adjust this feature.

- If no QR: `fiscal_status = no_qr`, add a `fiscal` flag ("no fiscal QR; every sale should come with a fiscal receipt").
- If QR found: fetch the URL with httpx (timeout 5 s, a normal User-Agent with no personal data), parse total and date with BeautifulSoup.
  - Totals match (within 1 so'm): `verified`.
  - Totals differ: `mismatch`, add a `fiscal` flag with both totals.
  - Page unreachable, needs JavaScript or can't be parsed: `qr_unverified`, show an "Open on soliq.uz" URL button.
- Cache by `qr_raw`; never fetch the same receipt twice. Max 1 request per second overall.
- **Done when:** each of the four statuses can be produced (use a hand-edited fixture for `mismatch`).

### F7. Product normalization and price check (`core/normalize.py`, `core/prices.py`)
- Batch all item names of a receipt into one `NORMALIZE_MODEL` call that returns, per item, `canonical_name`, `unit`, `unit_size`, `category` (structured output). Reuse existing `products` rows when the canonical triple matches; insert otherwise. Cache name_raw to product_id.
- Compute the unit price per product `unit_size` and insert a `price_observations` row (`source='user'`).
- For each item: median unit price for that product over the last 30 days across all stores (seed + user, excluding this receipt). If observations >= `OVERCHARGE_MIN_OBS` and price > `OVERCHARGE_THRESHOLD` x median, add an `overcharge` flag with the price, median and percent above.
- Also return the cheapest store seen for that product in the last 30 days.
- **Done when:** pytest for `prices.py` covers the thresholds; with seed data loaded, a receipt with an inflated milk price gets flagged.

### F8. Reply card and buttons
- One message: store, date, total; fiscal badge (verified / mismatch / unverified / no QR); items list (max 15 lines, then "+N more") with a warning mark on flagged items; a "Cheaper at" line for up to 3 items; a summary of flags.
- Inline buttons: Confirm, Edit total, Complaint (only if there is at least one flag), Delete.
- Edit total: the bot asks for a number, updates `total`, re-runs validation.
- Confirm sets `confirmed = true`.
- **Done when:** the full photo-to-card flow works on a live bot for 5 different real receipts.

### F9. Complaint draft (`core/complaint.py`)
- On Complaint: call `EXTRACT_MODEL` with the receipt data and its flags (no image needed) to write a short, factual complaint in the user's language (uz or ru; en falls back to uz). It includes store name, tax ID, date, total, what is wrong, and a polite request.
- The bot sends the text as a copyable message plus a short list of where it can be filed (consumer-protection agency and tax hotline; confirm current contacts on Day 1 and put them in `bot/texts`).
- The bot never sends anything on the user's behalf.
- **Done when:** a receipt with a mismatch flag produces a complaint draft in Uzbek and in Russian.

### F10. Commands
- `/stats`: this month's total spending, by category, and count of flagged receipts.
- `/narx <product>`: cheapest 5 stores for that product (fuzzy match on `canonical_name`).
- `/delete`: confirm, then delete the user's rows (cascade) and storage objects.
- `/help`: what the bot does and that images are processed by the Claude API.
- **Done when:** each command works on a live bot and `/delete` leaves no rows or images for that user.

### F11. Dashboard (`web/`)
- Page 1 "Prices": table of products x stores with median unit price; search box; highlight the cheapest store per product.
- Page 2 "Flags": most-flagged stores by type (bar chart), recent flags list (no user data).
- Page 3 "My receipts": opened from a `/dashboard` bot command that sends a signed, expiring link; shows that user's receipts, flags and monthly category chart.
- Mobile-friendly. Uzbek as default UI language.
- **Done when:** all three pages render with seed data on the Vercel URL.

### F12. Seed data (`db/seed.sql`)
- 30 to 50 real receipts collected by the team, run through the pipeline (they become `source='user'` rows from a team test account).
- About 50 hand-entered prices from public shop websites for common products (milk, bread, eggs, sugar, oil, rice, flour, tea, water, a few medicines) across at least 4 stores, inserted with `source='seed'`. No automated scraping.
- **Done when:** `/narx sut` returns at least 3 stores.

### F13. Cross-check receipts of one purchase (`core/crosscheck.py`)
One purchase can produce several receipts: the cashier's printed receipt, the fiscal receipt, and a card terminal slip. They must agree. A difference is a consumer-rights signal (e.g. the fiscal receipt shows fewer items or a lower total than what was charged).

**Grouping receipts into one purchase** (in priority order):
1. **Album:** photos sent together as one Telegram media group (`media_group_id`) form one purchase automatically (`link_method = 'album'`). Wait about 2 s after the last photo of the group before processing.
2. **Manual:** the reply card has a "Add another receipt for this purchase" button. The next photo the user sends within 10 minutes joins that purchase (`link_method = 'manual'`). Also an "Unlink" button on each receipt.
3. **Auto-suggest:** when a new receipt has the same store (same tax ID, or same normalized name) and a purchase time within 15 minutes of an existing receipt of the same user, and either total within 1% or the same QR, the bot asks "Is this the same purchase as <store, time, total>?" with Yes / No. Only link on Yes (`link_method = 'auto'`). Never link silently.

**Primary receipt:** the receipt with the most items (prefer `fiscal` on ties) is `is_primary = true`. Only the primary one feeds `price_observations`, so one purchase is never counted twice in price stats. Re-pick and rebuild observations if receipts are added or removed.

**Matching items across receipts:**
- Match items by `product_id` first (from F7), then by fuzzy name similarity (rapidfuzz `token_set_ratio` >= 85 on Latin-transliterated names), then by identical `line_total` as a last resort. One-to-one matching; use the highest-similarity pairs first.
- A `card_slip` (or any receipt with no items) is compared on total only.

**Checks (each failure is a `cross_check` flag on the purchase with both values in `detail`):**
| Check | Rule |
| --- | --- |
| `missing_item` | item on one receipt has no match on another receipt that has items |
| `extra_item` | the reverse (reported from the primary receipt's point of view) |
| `qty_diff` | matched items with different `qty` |
| `price_diff` | matched items whose `unit_price` differs by more than 1 so'm |
| `total_diff` | receipt totals differ by more than 1 so'm (includes card slip vs receipts) |
| `store_diff` | different tax IDs on receipts linked to one purchase (warn: probably linked by mistake) |
| `time_diff` | purchase times more than 30 min apart (warn) |

`cross_check_status`: `single` (one receipt), `match` (no flags), `mismatch` (any `missing_item`, `extra_item`, `qty_diff`, `price_diff` or `total_diff`), `partial` (only a card slip to compare on total, or some items had low confidence).

**Reply:** after the second and every later receipt in a purchase, the bot sends a cross-check card: "2 receipts compared: 14 items match, 1 price differs (Sut 1 l: 11 000 vs 12 500 so'm), totals differ by 1 500 so'm." The Complaint button (F9) becomes available on a `mismatch`, and the complaint text includes the differences.

**Dashboard:** the "My receipts" page groups receipts by purchase and shows the cross-check status; the "Flags" page counts `cross_check` flags per store.

**Done when:**
- Unit tests in `tests/test_crosscheck.py` cover: identical receipts (`match`), one missing item, one different price, one different quantity, different totals, card slip with matching and with different total, mixed-script names that should match ("Сут 1л" vs "Sut 1 l").
- On the live bot: sending 2 receipts of one purchase as an album produces one purchase and a cross-check card; adding a third with the button works; a hand-edited fixture with a changed price produces a `price_diff` flag and a complaint draft that mentions it.
- Price stats count the purchase once (only the primary receipt creates observations).

## 8. Milestones (3 people, 2 days)

| Milestone | When | AI | Bot | Web + Pitch | Exit check |
| --- | --- | --- | --- | --- | --- |
| M0 Setup | Day 1, first 2 h | Schema + system prompt draft | Repo, `.env.example`, Supabase project, `schema.sql`, bot token | Collect receipts; README skeleton | Everyone can run the bot locally |
| M1 End-to-end | Day 1 morning | F4 extraction | F1, F2, minimal F8 card | Label 15 fixtures; architecture slide | Photo -> card on a live bot. **Midterm-ready.** |
| M2 Checks | Day 1 afternoon | F5 validation, F3 QR | F6 fiscal check (after format check), buttons | F11 page 1 with seed prices | All fiscal statuses + math flags work |
| M3 Prices | Day 1 evening | F7 normalize + overcharge, accuracy eval | Deploy to Railway, F10 `/stats` `/narx` | F12 seed data, F11 page 2 | Inflated price gets flagged on deployed bot |
| M4 Complete | Day 2 morning | F9 complaint, F13 matching + checks (`core/crosscheck.py` + tests) | F13 grouping (album, button, auto-suggest) and cross-check card; F10 `/delete` `/help` | F11 page 3 (grouped by purchase); collect 3 to 5 real multi-receipt purchases as fixtures | Full demo path works, including a 2-receipt purchase |
| M5 Freeze | Day 2 afternoon | Final eval numbers for slides | Bug fixes only, record backup video | Slides, demo script, rehearsal | Code freeze 2 h before judging |

If behind at end of Day 1: drop F11 pages 2 and 3, then `/stats`, then F13 auto-suggest (keep album and button grouping). Never drop F4, F6, F7 overcharge or the Telegram flow.

## 9. Engineering rules

- Small commits with clear messages, from all three members (the midterm checks the repo and its commit dates).
- Keep `core/` free of Telegram code so it can be tested and reused by the dashboard.
- Type hints and pydantic models everywhere; no floats for money.
- Every external call (Claude, soliq.uz, Supabase) has a timeout and a user-facing error message.
- Log per-call token usage and latency; print a cost estimate in `eval_accuracy.py`.
- README must contain: problem, solution, architecture diagram, how to run, team roles, mentor feedback log, accuracy numbers, privacy note.

## 10. Out of scope

- Invoices, contracts, or any non-receipt documents.
- Submitting complaints automatically or contacting any agency on the user's behalf.
- Automated scraping of shop websites or bulk requests to the tax portal.
- Payments, Payme/Click integration, user accounts outside Telegram.
- Native mobile apps, offline mode, training custom OCR or ML models.
- Multi-tenant B2B features (mention as future work in the pitch only).
