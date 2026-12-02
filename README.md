# Tahlilchi

A Telegram bot and web dashboard that protects shoppers in Uzbekistan. Send a photo of a shop receipt, and in under 10 seconds Tahlilchi reads it, checks the fiscal QR against the tax portal, checks the math and VAT, compares prices with other stores, and can draft a complaint you send yourself.

Hackathon track: consumer rights protection and competition. Full technical spec: [SPEC.md](SPEC.md).

## Problem

Shoppers rarely check receipts. Missing fiscal receipts, wrong totals, VAT errors and overcharging go unnoticed, and there is no easy way to see whether a price is fair compared with other shops.

## Solution

1. **Read** the receipt with a vision model (store, date, items, VAT, total, payment method).
2. **Verify** the fiscal QR code against soliq.uz.
3. **Check** line math, totals and VAT.
4. **Compare** each price with what other stores charge and flag overcharges.
5. **Act**: a ready-to-send complaint draft in Uzbek or Russian.
6. **Cross-check** several receipts of one purchase (cashier receipt, fiscal receipt, card slip).

## Architecture

```mermaid
flowchart LR
    U[Shopper<br/>Telegram] -->|receipt photo| B[bot/<br/>aiogram 3]
    B --> P[core/pipeline.py]
    subgraph core [core/ - no Telegram code]
      P --> PRE[preprocess<br/>rotate, resize, hash]
      PRE --> QR[qr<br/>pyzbar / OpenCV]
      QR --> EX[extract<br/>Claude Sonnet 5.5<br/>structured output]
      EX --> VAL[validate<br/>math, VAT, dates]
      VAL --> FIS[fiscal<br/>soliq.uz check]
      FIS --> NORM[normalize + prices<br/>Claude Haiku 5.5, medians]
    end
    P <--> DB[(Supabase<br/>Postgres + private<br/>image bucket)]
    DB --> W[web/<br/>Next.js dashboard]
    B -->|card + buttons| U
```

Status of each step:

| Step | Feature | Status |
| --- | --- | --- |
| Onboarding, language | F1 | ✅ M1 |
| Photo intake, preprocessing, dedup | F2 | ✅ M1 |
| QR decode | F3 | ✅ core (real-receipt check pending) |
| AI extraction | F4 | ✅ M1 |
| Math / VAT validation | F5 | ✅ core |
| Fiscal check | F6 | M2 (format check first) |
| Normalization, overcharge | F7 | ✅ core (needs seed data) |
| Reply card and buttons | F8 | ✅ minimal (Confirm, Delete) |
| Complaint draft | F9 | ✅ core (`core/complaint.py`), bot button pending |
| `/stats`, `/narx`, `/delete`, `/help` | F10 | `/help` ✅, rest M3/M4 |
| Dashboard | F11 | M2 to M4 |
| Seed data | F12 | M3 |
| Multi-receipt cross-check | F13 | ✅ core (`core/crosscheck.py`), bot grouping pending |

## Repo layout

```text
bot/      Telegram bot (aiogram 3): handlers, keyboards, card, texts/{uz,ru,en}.json
core/     receipt processing, no Telegram code: preprocess, extract, models, pipeline, db
db/       schema.sql, seed.sql
web/      Next.js dashboard (from M2)
tests/    pytest, fixtures/, eval_accuracy.py
```

## How to run

Requirements: Python 3.12+, a Telegram bot token from [@BotFather](https://t.me/BotFather), and an Anthropic API key.

```bash
# QR decoding needs zbar: sudo apt install libzbar0  (macOS: brew install zbar)
# Without it the bot falls back to OpenCV only.
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in TELEGRAM_BOT_TOKEN and ANTHROPIC_API_KEY
python -m bot.main
```

Without `SUPABASE_URL` the bot keeps everything in memory, which is enough to try it locally. To use Supabase:

1. Create a Supabase project, open the SQL editor and run `db/schema.sql`.
2. Create a **private** storage bucket named `receipts`.
3. Put `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` in `.env` (the service key is for the backend only; never put it in `web/`).

Each team member should use their own test bot token, since two processes can't long-poll the same bot.

### Tests and eval

```bash
pytest                          # unit tests, no network or API key needed
python -m tests.eval_accuracy   # real API calls on tests/fixtures/, prints accuracy and cost
```

## Accuracy

Measured with `tests/eval_accuracy.py` on the labeled fixtures. Target: at least 85% correct totals.

| Date | Model | Effort | Receipts | Correct total | Correct date | Correct item count | Cost per receipt |
| --- | --- | --- | --- | --- | --- | --- | --- |
| _run `python -m tests.eval_accuracy` with your key_ | claude-sonnet-5-5 | low | 15 | | | | |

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
- VAT seen: 12% included (most), 0% "QQS siz" (services, small sellers), and 6% on one service receipt. Still to check (B6): whether the `ofd.soliq.uz/check` page returns the total in plain HTML or needs JavaScript.

## Team

| Role | Member | Owns |
| --- | --- | --- |
| AI | rahmatullakhujaev | extraction, validation, normalization, eval |
| Bot | _name_ | Telegram flow, fiscal check, deployment |
| Web + Pitch | _name_ | dashboard, seed data, slides, demo |

## Mentor feedback log

| When | Mentor | Feedback | What we changed |
| --- | --- | --- | --- |
| | | | |

## Privacy

- Receipt photos are stored in a private bucket under the user's Telegram ID and are used only to process that receipt.
- Images are sent to the Claude API (Anthropic) for extraction. `/help` tells users this.
- The public dashboard shows only aggregate prices and flag counts, never user data.
- `/delete` (M4) removes all of a user's rows and images.
- The bot never sends complaints or contacts any agency on the user's behalf.
- No API keys are committed; see `.env.example`.
