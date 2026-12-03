# Tahlilchi

A Telegram bot and web dashboard that protects shoppers in Uzbekistan. Send a photo of a shop receipt, and in under 10 seconds Tahlilchi reads it, checks the fiscal QR against the tax portal, checks the math and VAT, compares prices with other stores, and can draft a complaint you send yourself.

Hackathon track: consumer rights protection and competition. Full technical spec: [SPEC.md](SPEC.md).

## Try it

| | |
| --- | --- |
| Telegram bot | **TODO: @bot_username** (send `/start`, then a photo of any receipt) |
| Web dashboard | **TODO: dashboard URL** (Prices and Flags pages are public) |
| Demo video (90 s) | **TODO: link to the demo video or GIF** |
| Pitch slides | **TODO: `docs/pitch.pdf`** |

No receipt at hand? Send one of the photos in [`tests/fixtures/`](tests/fixtures/). For judges: [demo script](docs/DEMO_SCRIPT.md) · [hard questions and our answers](docs/JUDGE_QA.md) · [scaling plan](docs/SCALING.md).

## Problem

Shoppers rarely check receipts. Missing fiscal receipts, wrong totals, VAT errors and overcharging go unnoticed, and there is no easy way to see whether a price is fair compared with other shops. The numbers show this is common and growing:

| Fact | Number | Source |
| --- | --- | --- |
| Citizen reports of a **receipt not issued**, Jan to Sep 2025 | **74,970** of 82,857 reports to the tax app (plus 184 reports of prices raised for card payment); violations were confirmed in **98.8%** of the 34,196 resulting inspections | State Tax Committee via [Zamin.uz, 24.10.2025](https://zamin.uz/en/uzbekistan/164785-more-than-24-billion-in-monetary-rewards-were-paid-to-citizens-who-reported-tax-violations.html) |
| Consumer complaints to the Competition and Consumer Protection Committee | 20,691 (2023) → 30,070 (2024) → **53,670 (2025)**; 33,354 in Jan to Jul 2026 | [UzDaily, 21.08.2026](https://www.uzdaily.uz/en/uzbekistan-competition-committee-returns-3993bn-soums/) |
| Shoppers already scanning fiscal receipts in the Soliq app | **7.47 million** people, **1.6 billion** fiscal receipts in 2025 | State Tax Committee via [Kun.uz, 04.02.2026](https://www.kun.uz/en/news/2026/02/04/uzbekistan-pays-out-over-uzs-15-trillion-in-tax-cashback-in-2025) |
| Hidden turnover in trade and catering, Jan to Nov 2025 audits | UZS 7.7 trillion of violations, **64%** of all violations found | State Tax Committee via [Kun.uz, 24.12.2025](https://kun.uz/en/news/2025/12/24/tax-committee-reports-121-trillion-uzs-in-violations-over-eleven-months) |
| Same product, different chain (our seed data: 20 products, 6 chains, 25.11.2026) | median gap between the cheapest and dearest chain **17%**; 7 of 20 products differ by more than 30%, e.g. minced meat 84,950 vs 139,990 so'm/kg (+65%), flour 6,490 vs 10,500 (+62%) | Central Bank price table on [narxtahlil.uz](https://narxtahlil.uz/supermarketlar/); computed by `python -m tests.eval_overcharge` |

Two takeaways: people already photograph receipts at scale (7.47 million for cashback), and the main reported violation is a missing receipt. Tahlilchi adds what those people don't get today: a check of the receipt itself, a fair-price check, and a ready complaint.

### Who it's for

**Dilnoza, 38, Tashkent, mother of three** (illustrative persona). She does a big shop at Korzinka or Havas every week and smaller buys at the bazaar and a pharmacy near home, about 4 to 5 million so'm a month. She already scans receipts in the Soliq app for the 1% cashback, so she is used to photographing them. She has noticed prices differ between chains but has no time to compare, and has never complained because she doesn't know whom to write to or what to say. **Her goal:** know within seconds whether a receipt is correct and fiscal, whether she overpaid, and where it's cheaper. **Success for her:** one photo per receipt, an answer before she leaves the till, and a complaint she can send by copy and paste.

Secondary users: pensioners and students (every overcharge matters), small business owners who need expense receipts as data, and the Competition and Tax Committees, who get evidence instead of anonymous tips.

### Expected results (pilot targets, to measure)

| Metric | Target |
| --- | --- |
| Receipts read with the correct total | ≥ 95% (today 100% on 15 photos) |
| Receipts with a soliq.uz link (decoded or rebuilt) | ≥ 90% (today 13 of 15) |
| Time from photo to card | < 10 s (median AI read today 3.0 s) |
| Pilot | 1,000 users and 10,000 receipts in Tashkent in 3 months |
| Share of receipts with at least one real problem found | measure in the pilot |

## Solution

1. **Read** the receipt with a vision model (store, date, items, VAT, total, payment method).
2. **Verify** the fiscal QR code against soliq.uz.
3. **Check** line math, totals and VAT.
4. **Compare** each price with what other stores charge and flag overcharges.
5. **Act**: a ready-to-send complaint draft in Uzbek or Russian.
6. **Cross-check** several receipts of one purchase (cashier receipt, fiscal receipt, card slip).

## How we differ

Parts of this exist. The official Soliq app registers fiscal receipts for cashback, and narxtahlil.uz publishes chain prices. What's new is joining them around the shopper's own receipt.

| | Tahlilchi | Soliq app (Tax Committee) | narxtahlil.uz (Central Bank) | Generic receipt scanners (expense apps, ChatGPT) |
| --- | --- | --- | --- | --- |
| Reads every line item of a paper receipt | ✅ Uzbek Latin, Cyrillic, Russian | ❌ registers the fiscal QR | ❌ | ✅ (not tuned for Uzbek receipts) |
| Checks the receipt on soliq.uz, field by field | ✅ total, VAT, STIR, date, every item | partly: registers the receipt | ❌ | ❌ |
| Checks the math and 12% / 6% / 0% VAT | ✅ in code, same answer every time | ❌ | ❌ | ❌ or different each time |
| Cross-checks several receipts of one purchase (cashier receipt, fiscal receipt, card slip) | ✅ missing items, quantity, price, total | ❌ | ❌ | ❌ |
| Flags an overcharge against other stores' prices | ✅ > 30% above the 30-day median | ❌ | ❌ shows prices, not your receipt | ❌ no shared price data |
| Shows where it's cheaper | ✅ on the card and with `/narx` | ❌ | table of 20 products, 6 chains | ❌ |
| Drafts a complaint with the right agency's contacts | ✅ Uzbek or Russian, the user sends it | ❌ | ❌ | ❌ |
| Price data grows with every receipt | ✅ | ❌ | weekly, chosen products | ❌ |
| Where | Telegram, nothing to install | mobile app | website | separate apps |

Sources: [Soliq app on the App Store](https://apps.apple.com/uz/app/id1518038410?l=en-gb) (publisher: State Tax Committee; features: receipt cashback, "Mening cheklarim", violation reports); [narxtahlil.uz](https://narxtahlil.uz/supermarketlar/) (Central Bank price monitoring; 20 products across Baraka, Havas, Korzinka, Magnit, Makro, Olma; Excel downloads, no receipt upload). Checked 03.12.2026.

The one-line version: **the Soliq app proves a receipt exists; Tahlilchi checks whether it's right and whether the price was fair, and helps you act on it.**

## Architecture

```mermaid
flowchart LR
    U[Shopper<br/>Telegram] -->|receipt photo| B[bot/<br/>aiogram 3]
    B --> P[core/pipeline.py]
    subgraph core [core/ - no Telegram code]
      P --> PRE[preprocess<br/>rotate, resize, hash]
      PRE --> QR[qr<br/>zxing-cpp, pyzbar, OpenCV<br/>crop + perspective fix]
      QR --> EX[extract<br/>Claude Sonnet 5.5<br/>structured output]
      EX --> VAL[validate<br/>math, VAT, dates]
      VAL --> FIS[fiscal<br/>soliq.uz check]
      FIS --> NORM[normalize + prices<br/>Claude Haiku 5.5, medians]
    end
    P <--> DB[(Supabase<br/>Postgres + private<br/>image bucket)]
    DB --> W[web/<br/>Next.js dashboard]
    B -->|card + buttons| U
```

Status of each step (03.12.2026):

| Step | Feature | Status |
| --- | --- | --- |
| Onboarding, language | F1 | ✅ uz / ru / en, opt-in consent for training data |
| Photo intake, preprocessing, dedup | F2 | ✅ JPG, PNG, HEIC, albums; same photo never costs a second API call |
| QR decode | F3 | ✅ checked on 15 real photos: QR read on 10 (zxing-cpp + crop and threshold); with the link rebuilt from printed fields, 13 of 15 have a soliq.uz link |
| AI extraction | F4 | ✅ 100% correct totals, 93% correct dates on 15 real photos ([Accuracy](#accuracy)) |
| Math / VAT validation | F5 | ✅ no false flags on the 15 real photos |
| Fiscal check | F6 | ✅ reads the official soliq.uz page in headless Chromium and compares every field; falls back to an "Open on soliq.uz" button (see below) |
| Normalization, overcharge | F7 | ✅ core, works on seed prices |
| Reply card and buttons | F8 | ✅ Confirm, Edit total, Complaint, Delete, soliq.uz link, cheaper stores |
| Complaint draft | F9 | ✅ core + Complaint button with official contacts (C9, checked 03.12.2026) |
| `/stats`, `/narx`, `/delete`, `/help`, `/dashboard` | F10 | ✅ |
| Dashboard | F11 | ✅ 3 pages in `web/` (Prices, Flags, My receipts); deploy on Vercel, see `web/README.md` |
| Seed data | F12 | ✅ 103 prices, 20 products, 6 chains (narxtahlil.uz, 25.11.2026) |
| Multi-receipt cross-check | F13 | ✅ core + bot: album, Add another receipt, auto-suggest Yes/No, Unlink, cross-check card |

## Repo layout

```text
bot/      Telegram bot (aiogram 3): handlers, keyboards, card, texts/{uz,ru,en}.json
core/     receipt processing, no Telegram code: preprocess, qr, extract, validate, fiscal,
          normalize, prices, complaint, crosscheck, purchases, stats, pipeline, db
db/       schema.sql, seed.sql
web/      Next.js dashboard (Vercel, root directory web/)
tests/    pytest, fixtures/, eval_accuracy.py, eval_overcharge.py
docs/     AI_PIPELINE.md, JUDGE_QA.md, SCALING.md, DEMO_SCRIPT.md
```

## How to run

Requirements: Python 3.12+, a Telegram bot token from [@BotFather](https://t.me/BotFather), and an Anthropic API key.

```bash
# QR decoding uses zxing-cpp (installed by pip). zbar is optional extra help:
# sudo apt install libzbar0  (macOS: brew install zbar)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium   # headless browser for the soliq.uz check
cp .env.example .env        # fill in TELEGRAM_BOT_TOKEN and ANTHROPIC_API_KEY
python -m bot.main
```

Without `SUPABASE_URL` the bot keeps everything in memory, which is enough to try it locally. To use Supabase:

1. Create a Supabase project, open the SQL editor and run all of `db/schema.sql`. It creates the tables, row-level security, the dashboard views and RPC, and the **private** storage bucket `receipts`. The file is safe to run again after changes.
2. Run `db/seed.sql` for seed prices (103 public prices across Baraka, Havas, Korzinka, Magnit, Makro, Olma). Edit prices in `core/seed_data.py` and regenerate with `python -m db.make_seed`. Without Supabase, the in-memory store loads the same seed on start, so the overcharge flag and `/narx` work locally.
3. Put `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` in `.env` (the service key is for the backend only; never put it in `web/`).

Each team member should use their own test bot token, since two processes can't long-poll the same bot.

### Bot commands

| Command | What it does |
| --- | --- |
| `/start` | create the user, choose uz / ru / en |
| `/help` | what the bot does; images are processed by the Claude API |
| `/stats` | this month's spending by category, flagged receipts (a purchase with several receipts counts once) |
| `/narx sut` | 5 cheapest stores for a product over the last 30 days (fuzzy match, Latin or Cyrillic) |
| `/dashboard` | a link to the "My receipts" web page, valid 24 hours |
| `/consent` | allow or stop using your receipts to improve recognition |
| `/delete` | after confirmation, deletes all the user's rows and photos |
| `/cancel` | stop "Edit total" |

Several receipts of one purchase (cashier receipt, fiscal receipt, card slip): send them together as an album, or press **Add another receipt for this purchase** and send the next photo within 10 minutes. If a new receipt looks like an earlier one (same store, within 15 minutes, same total or QR), the bot asks before linking.

### Deploy (Railway)

The repo has a `Dockerfile` (Python 3.12 + zbar) and `railway.json` (1 replica, restart on failure).

1. Railway: New Project → Deploy from GitHub repo → pick this repo. It builds from the `Dockerfile`.
2. Variables: `TELEGRAM_BOT_TOKEN`, `ANTHROPIC_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DASHBOARD_URL`, and optionally `EXTRACT_MODEL`, `NORMALIZE_MODEL`, `OVERCHARGE_THRESHOLD`, `OVERCHARGE_MIN_OBS`.
3. No port or domain is needed: the bot uses long polling.
4. Keep exactly one replica, and stop any local copy using the same token, or Telegram returns "Conflict: terminated by other getUpdates request".
5. Restart check: Railway → Deployments → Restart, then send a photo. Updates sent during the restart are still processed (`drop_pending_updates=False`). Everything except a pending "Add another receipt" lives in Supabase, so nothing else is lost.

### Tests and eval

```bash
pytest                                    # unit tests, no network or API key needed
python -m tests.eval_accuracy             # real API calls on tests/fixtures/, prints accuracy and cost
python -m tests.eval_accuracy --compare   # Haiku 5.5 vs Sonnet 5.5 on the same photos, per-item accuracy
python -m tests.eval_overcharge           # offline: overcharge flags on known cases, price spread between chains
```

## Accuracy

Measured with `tests/eval_accuracy.py` on the labeled fixtures (15 photos of 11 distinct real receipts: Uzbek Latin, Uzbek Cyrillic and Russian; a pharmacy, a supermarket, a driving school, a torn card slip, curled and shadowed paper). Target: at least 85% correct totals.

| Date | Model | Effort | Receipts | Correct total | Correct date | Correct item count | Cost per receipt |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-03 | claude-sonnet-5-5 | low | 15 (11 distinct receipts) | **100%** | **93%** | 100% | **$0.013** (median 3.0 s) |

About $0.013 a receipt is $1,300 a month at 100,000 receipts ([cost details](docs/JUDGE_QA.md#cost)).

**Model comparison (Haiku 5.5 vs Sonnet 5.5) and per-item accuracy.** The eval now runs several models on the same photos and scores every line item (line total, quantity, unit price, missed and invented items) and the STIR, VAT and payment fields:

```bash
python -m tests.eval_accuracy --compare --json eval_results.json   # Haiku 5.5 vs Sonnet 5.5
python -m tests.eval_accuracy --models claude-sonnet-5-5 --efforts low,medium
```

| Metric | claude-haiku-5-5 (low) | claude-sonnet-5-5 (low) |
| --- | --- | --- |
| Correct total | TODO: run `--compare` | 100% |
| Item line total / quantity / unit price | TODO | TODO |
| Cost per receipt | TODO (list price is 20x lower per token) | $0.013 |
| Median latency | TODO | 3.0 s |

Why we picked a vision LLM over classic OCR (Tesseract, PaddleOCR) plus a parser: receipts mix three scripts and dozens of layouts, and an OCR pipeline still needs a hand-written parser per layout. The table above is how we check that choice against a cheaper model; an OCR baseline is next.

**QR decoding** (no API, `pytest tests/test_qr.py`): the fiscal QR is read on **10 of 15** photos, up from 8, after adding zxing-cpp and a second pass that locates an unreadable QR, crops it, corrects perspective, divides out shadows and applies adaptive thresholding. The 5 still unread are a torn QR and four codes on sharply curled, shadowed paper. With the link rebuilt from the printed fields, **13 of 15** have a soliq.uz link.

**Overcharge flag on known cases** (no API, `python -m tests.eval_overcharge`):

- Planted prices from 0.9x to 2x the market median on every seed product: **180 of 180** flagged correctly (no misses, no false flags at the 30% threshold).
- Real shelf prices: treating each of the 91 seed prices as a receipt (compared with the other chains' prices), **4 of 91** are flagged: minced meat at Magnit (+31%) and cucumbers at Havas, Makro and Olma (+33% to +38%). Cucumbers show the limit of a median over only 5 chains: when half the chains are expensive, half get flagged. Real receipts add observations and make the median steadier.

## Fiscal QR format (F6 findings)

Checked on 11 real receipts (15 photos in `tests/fixtures/`). The fiscal QR is a **URL to the tax portal**:

```text
https://ofd.soliq.uz/check?t=<FM number>&r=<receipt number>&c=<YYYYMMDDhhmmss>&s=<fiscal sign>
```

| Receipt | `t` (FM) | `r` | `c` (date/time) | `s` (fiscal sign) | Decoded |
| --- | --- | --- | --- | --- | --- |
| AUTODRIVER STUDY | YZ231006043577 | 37504 | 20261127093111 | 510451924966 | yes |
| ERA | VG544170048028 | 3072 | 20261123131443 | 649854451006 | yes |
| XALQ RETAIL | LG420211614936 | 109679 | 20261125221220 | 105621157306 | yes in the sideways photo; no in the photo where the QR is torn |
| Korzinka (2 receipts) | UZ210317220188 | 130268, 130269 | 20261202140144, 20261202140211 | 405713739911, 397022433342 | yes (a promo QR sits above it; we prefer the soliq.uz one) |

- The FM number, receipt number, date and fiscal sign in the URL match what is printed on the receipt (FM / TI, Chek raqami / # / RS, date, FB / FS / Fiskal belgi). When the QR can't be read, `core/qr.py: build_soliq_url` rebuilds the same link from those printed fields, which the model extracts.
- QR decoding works on 8 of 15 photos. Failures are curled or shadowed paper and one torn QR. With the rebuilt link, 13 of 15 have a portal URL.
- VAT seen: 12% included (most), 0% "QQS siz" (services, small sellers), and 6% on one service receipt. **B6 result (03.12.2026):** `ofd.soliq.uz/check` is a JavaScript app: the HTML is an empty shell and the page's own script loads the receipt from a signed private API. So after the card is sent, the bot opens the official page in headless Chromium (`core/fiscal_browser.py`, Playwright), the way a person's browser does, reads the registered receipt (the data the page itself loaded) and compares it field by field with the photo: total, VAT, STIR, date and time, receipt number, and every item (quantity and amount; items on the photo but not on soliq.uz are "not fiscalized"). The card is edited to `verified` or `mismatch` with a list of differences (`core/fiscal_compare.py`). It never calls the private API itself; one page at a time, at most 1 per second, each link once, 15 s timeout. If the page can't be read, the card keeps the "Open on soliq.uz" link and "total matches / doesn't match" buttons. `FISCAL_CHECK=browser|html|off` picks the mode. Debug one receipt: `python -m core.fiscal_browser "<soliq.uz link>"`.

How to check one receipt quickly:

```bash
python -c "from core.qr import decode_qr; print(decode_qr(open('receipt.jpg','rb').read()))"
python -c "import asyncio,sys; from core.fiscal import portal_url, fetch_portal_total; q=sys.argv[1]; print(asyncio.run(fetch_portal_total(q, portal_url(q))))" "<qr string>"
```

Fiscal statuses: `no_qr` (adds a `fiscal` flag, not on card slips), `qr_unverified` (link built; the page check is running or failed, so the user can compare), `verified` (portal total within 1 so'm, or confirmed by the user), `mismatch` (adds a `fiscal` flag).

## Training data (opt-in)

After choosing a language, users are asked whether their receipts may be used to improve recognition. They can change this any time with `/consent`. For users who agree, every processed receipt also gets a `training_samples` row:

| Column | Meaning |
| --- | --- |
| `image_path` | the photo in the private `receipts` bucket (upright, max 1 500 px, JPEG) |
| `model_output` | the extraction exactly as the model returned it; never edited |
| `label` | the best known truth; use it as the training target |
| `label_source` | `model` → `user_confirmed` (Confirm button) → `user_edited` (Edit total) → `team_verified` (set by hand); a weaker source never overwrites a stronger one |
| `edited_fields` | which fields differ from `model_output` |
| `fiscal_total` | the total from soliq.uz, an independent check of `label.total` |
| `model`, `prompt_version`, tokens, `latency_ms` | which model and prompt produced the output |

To verify a sample by hand, fix `label` in the Supabase table editor and set `label_source` to `team_verified`.

Export (needs the Supabase keys in `.env`):

```bash
python -m scripts.export_dataset --out dataset/
python -m scripts.export_dataset --out dataset/ --reviewed   # only labels a person checked
```

This writes `dataset/images/<id>.jpg` and `dataset/labels.jsonl`, with no Telegram or user ids. `dataset/` is git-ignored; it contains user photos, so keep it private.

## Dashboard data contract (for `web/`)

The dashboard uses the anon key and can read only these:

| Object | Used by | Columns |
| --- | --- | --- |
| `v_public_stats` | Home page tiles | receipts_checked, receipts_with_problems, fiscal_verified, fiscal_mismatch, fiscal_no_qr, overcharges, stores_with_prices, products_with_prices |
| `v_prices_by_store` | Page 1 "Prices" | product_id, canonical_name, unit, unit_size, category, store_id, store_name, median_unit_price, observations, last_seen (30 days) |
| `v_flags_by_store` | Page 2 "Flags" chart | store_name, type, flag_count (includes `cross_check`) |
| `v_recent_flags` | Page 2 recent list | created_at, type, check_name, store_name (last 50, no user data) |
| `dashboard_my_receipt(p_token, p_receipt_id)` RPC | Receipt detail page | one receipt with image_path, fiscal fields for the soliq.uz link, items, flags; `null` unless the token's user owns it |
| `dashboard_my_receipts(p_token)` RPC | Page 3 "My receipts" | `{receipts: [...with purchase_id, cross_check_status, fiscal_total, vat, items, flags], purchase_flags: [...], monthly: [{month, category, amount}]}`; `null` for a bad or expired token |

`/dashboard` sends `{DASHBOARD_URL}/me?t=<token>`. Call it from the page with `supabase.rpc('dashboard_my_receipts', { p_token: t })`.

## Team

| Role | Member | GitHub | Owns |
| --- | --- | --- | --- |
| A: AI | Rakhmatulla Xo'jayev | `rahmatullakhujaev` | extraction, validation, normalization, QR decoding, eval |
| B: Bot and backend | Samoyiddin Jo'rayev | `samoyiddin1394` | Telegram flow, soliq.uz check, cross-check flow, Supabase, Railway deployment |
| C: Web, data and pitch | Og'abek Rustamov | `ogabekrustamov` | dashboard, seed price data, slides, demo |

How we work: one written spec ([SPEC.md](SPEC.md)) split into milestones M0 to M5, one owner per area, a branch and a pull request per area, merged into `main` after review. We used Claude Code as a coding assistant against that spec. TODO (team): add two or three sentences in your own words on how you split and reviewed the work.

## Mentor feedback log

TODO (team): fill in the feedback you actually received. One row per piece of advice, with what you changed and a link to the commit or PR.

| When | Mentor | Feedback | What we changed |
| --- | --- | --- | --- |
| TODO | TODO | TODO | TODO |

## Privacy

- Receipt photos are stored in a private bucket under the user's Telegram ID and are used only to process that receipt.
- Images are sent to the Claude API (Anthropic) for extraction. `/help` tells users this. On Uzbekistan's personal-data localization rules and our plan for in-country hosting, see [docs/JUDGE_QA.md](docs/JUDGE_QA.md#data-localization).
- The public dashboard shows only aggregate prices and flag counts, never user data.
- `/delete` removes all of a user's rows (cascade) and every image under their folder in the bucket.
- `/dashboard` links use a random token that expires after 24 hours; the anon key can't read user tables directly.
- Receipts are kept for training only if the user agrees (`/consent`); saying no later deletes their training rows, and `/delete` deletes everything.
- The bot never sends complaints or contacts any agency on the user's behalf.
- No API keys are committed; see `.env.example`.
