# Tahlilchi AI pipeline (A: Rakhmatulla Xo'jayev)

How a receipt photo becomes a checked result, which AI models and services are used where, and why. Code lives in `core/` and has no Telegram code, so it is unit-tested on its own and can be reused by the dashboard.

## 1. The flow, step by step

```mermaid
flowchart TD
    A[Photo from Telegram] --> B[preprocess.py<br/>rotate, resize, SHA-256]
    B --> C{Same photo<br/>already sent<br/>by this user?}
    C -- yes --> R[Return saved result<br/>no API call]
    C -- no --> D[qr.py<br/>read fiscal QR]
    D --> E[extract.py<br/>Claude Sonnet 5.5 reads the receipt]
    E --> F[validate.py<br/>math, VAT, dates]
    F --> G[normalize.py<br/>Claude Haiku 5.5 names products]
    G --> H[prices.py<br/>median, overcharge, cheaper store]
    H --> I[db.py<br/>save receipt, items, flags, image,<br/>add price observations]
    I --> J[ReceiptResult to the bot card]
```

Entry point: `core/pipeline.py: process_receipt(image_bytes, telegram_id) -> ReceiptResult`.

| Step | File | What it does | Tech |
| --- | --- | --- | --- |
| 1 | `core/preprocess.py` | Fixes phone rotation from EXIF, shrinks to max 1,500 px, re-saves as JPEG quality 85, computes SHA-256 of the original bytes | Pillow |
| 2 | `core/db.py` | If this user already sent the identical photo, returns the stored result: no second API call | Supabase / in-memory |
| 3 | `core/qr.py` | Reads the fiscal QR from the original photo: zxing-cpp and pyzbar on the whole photo; then it locates a QR that couldn't be read, crops it, corrects perspective, divides out shadows and applies adaptive thresholding, and decodes the crop; then the older multi-scale passes. Stops within 6 s. Prefers the `soliq.uz` QR over store promo QRs. If no QR can be read, the pipeline rebuilds the tax-portal link from the printed FM number, receipt number, date and fiscal sign | zxing-cpp, pyzbar (zbar), OpenCV, NumPy |
| 4 | `core/extract.py` | One vision call: image + QR text → structured receipt | Claude API, `claude-sonnet-5-5` |
| 5 | `core/validate.py` | Rule checks that produce flags; never changes numbers | Pure Python |
| 6 | `core/normalize.py` | All item names of a receipt in one call → generic product (`sut`, `non`, ...) with unit and pack size | Claude API, `claude-haiku-5-5` |
| 7 | `core/prices.py` | Compares each price with other stores over 30 days | Pure Python (statistics) |
| 8 | `core/db.py` | Saves store, receipt, items, flags, image; adds this receipt's prices as observations | Supabase (Postgres + Storage) |

Separate modules used on demand:

| File | When | Tech |
| --- | --- | --- |
| `core/complaint.py` | User taps "Complaint" on a receipt with problems | Claude API, `claude-sonnet-5-5` |
| `core/crosscheck.py` | A purchase has 2+ receipts (cashier + fiscal + card slip) | rapidfuzz, pure Python |

## 2. AI: which model does what, and why

We use the **Anthropic Claude API** through the official Python SDK (`anthropic`). Two models:

| Task | Model | Why this model | Settings |
| --- | --- | --- | --- |
| Read the receipt photo (vision) | `claude-sonnet-5-5` | Strong at reading photos with mixed Uzbek Latin, Uzbek Cyrillic and Russian; good accuracy for the price ($2 / $10 per million input / output tokens) | effort `low`, structured output, 60 s timeout |
| Product names (text only) | `claude-haiku-5-5` | Simple mapping task, very cheap ($0.10 / $0.50 per million tokens) and fast | effort `low`, structured output, 30 s timeout |
| Complaint draft (text only) | `claude-sonnet-5-5` | Needs careful, polite, factual writing in Uzbek or Russian | effort `low`, plain text, 45 s timeout |

Model names come from `.env` (`EXTRACT_MODEL`, `NORMALIZE_MODEL`), so they can be changed without code changes.

**Structured outputs.** For extraction and normalization we pass a pydantic model as the output format (`client.beta.messages.parse(..., output_format=Receipt)`). The API is constrained to return JSON that matches the schema, and the SDK validates it into a Python object. No regex parsing of free text.

**The extraction schema** (`core/models.py: Receipt`, spec section 6): `is_receipt`, `receipt_kind` (cashier / fiscal / card_slip / other), `store_name`, `store_name_latin`, `tax_id`, `datetime`, `items[]` (name, qty, unit_price, line_total), `vat`, `total`, `payment_method`, `language`, `low_confidence_fields`, plus `fiscal_module`, `fiscal_receipt_number`, `fiscal_sign` (added after testing real receipts, used to rebuild the tax-portal link when the QR is unreadable).

**Prompt rules** (system prompt in `core/extract.py`): keep names as printed; all money is integer so'm ("125 000,00" = 125000); never invent a value, use null and list the field in `low_confidence_fields`; date in ISO 8601 Tashkent time; report the printed total even if the QR has one (comparison is done in code, not by the model).

**Refusal fallback.** If Claude declines a request for safety reasons, the API can automatically re-run it on a fallback model (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`). Can be turned off with `ENABLE_REFUSAL_FALLBACK=false`. If it still refuses, the bot says the receipt could not be processed.

**Reliability.** Every call has a timeout and is retried once by the SDK. Errors (network, rate limit, server error, invalid output, refusal, output cut off) come back as typed outcomes; the bot turns each into a friendly message. Token counts and latency are logged for every call.

**Cost per receipt** (measured 03.12.2026 on 15 real photos): **$0.013** for the Sonnet vision call (median 3.0 s), plus one Haiku call for product names, a small fraction of a cent. At 100,000 receipts a month that is about $1,300. `python -m tests.eval_accuracy --compare` measures Haiku 5.5 against Sonnet 5.5 on the same photos.

## 3. Database and storage

**Supabase** (hosted Postgres + file storage). Schema in `db/schema.sql`. All money columns are integers (so'm), never floats.

| Table | Holds |
| --- | --- |
| `users` | Telegram ID, chosen language |
| `stores` | Store name (as printed and in Latin), tax ID |
| `products` | Canonical product: name, unit (l / kg / pcs), pack size, category |
| `receipts` | One per photo: store, date, total, VAT, payment method, QR text, fiscal status, image path, image hash, raw extracted JSON |
| `receipt_items` | Lines of a receipt, linked to a product |
| `price_observations` | One price per product per store per date; `source` is `user` (from receipts) or `seed` (hand-entered) |
| `flags` | Every problem found, with type and details (JSON) |
| `purchases` | Groups several receipts of one purchase (for the cross-check) |

- Photos go to a **private** storage bucket `receipts/{telegram_id}/{hash}.jpg`.
- **Row-level security** is on for every table. The bot uses the service key (backend only). The public dashboard can read only two aggregate views, `v_prices_by_store` and `v_flags_by_store`, which contain no user data.
- **No database for local testing:** if `SUPABASE_URL` is empty, `core/db.py` uses an in-memory store with the same interface. Data is lost on restart, but anyone can run the bot with just a bot token and an API key.

## 4. How each check works

### Validation (F5, `core/validate.py`)

| Check | Rule | Flag |
| --- | --- | --- |
| Lines vs total | Sum of line totals differs from the total by more than 1% or more than 500 so'm | `math` |
| Each line | qty × unit price differs from the line total by more than 1% | `math` (with item index) |
| VAT | Uzbekistan VAT is 12% included in the price, so VAT ≈ total × 12 / 112; flag if off by more than 2%. VAT 0 ("QQS siz", exempt) and 6% (seen on a service receipt) are accepted | `vat` |
| Date | In the future, more than 1 year old, or unreadable | `low_confidence` |
| Unreadable fields | Every field the model listed in `low_confidence_fields` | `low_confidence` |

### Product names (F7, `core/normalize.py`)

All item names from one receipt go to Haiku in **one** call. It returns, for each, a generic Uzbek Latin name without brand (`"Сут 1л"`, `"Молоко 1л"` and `"Sut 1 l"` all become `sut`), the unit (`l`, `kg`, `pcs`), the pack size, and a category. Results are cached by name, so a name is sent only once. Uzbek names (not English) are used so that `/narx sut` finds the product directly; seed data must use the same names.

### Price check (F7, `core/prices.py`)

For each item: take all observations of that product from the last 30 days (seed prices + earlier user receipts, all stores). If there are at least `OVERCHARGE_MIN_OBS` (3) and the price is more than `OVERCHARGE_THRESHOLD` (1.3) times the median, add an `overcharge` flag with price, median and percent above. Also find the cheapest other store (by its own median) and, if it is cheaper, return it with the saving; the top 3 savings go to the card's "Cheaper at" line. After saving, the receipt's prices become new observations, so the price database grows with every receipt.

### Complaint draft (F9, `core/complaint.py`)

The code first builds a small fact sheet: store, tax ID, date, total, fiscal status, and each problem with its numbers. Only that goes to Sonnet (no photo, no user data). The prompt says: write in Uzbek (Latin) or Russian, use only these facts, never invent laws or amounts, at most 150 words, end with a polite request, leave `[name]` and `[phone]` placeholders. The bot only shows the text; the user copies and sends it themselves.

### Cross-check of several receipts (F13, `core/crosscheck.py`)

1. **Primary receipt:** the one with the most items (fiscal wins ties). Only it feeds price statistics, so one purchase is never counted twice.
2. **Matching items one to one:** first by product ID, then by name similarity (rapidfuzz `token_set_ratio` ≥ 85 after converting Cyrillic to Latin, so "Сут 1л" matches "Sut 1 l"), then by identical line total as a last resort. Best matches are taken first.
3. **Seven checks:** `missing_item`, `extra_item`, `qty_diff`, `price_diff` (more than 1 so'm), `total_diff` (more than 1 so'm, also against a card slip), `store_diff` (different tax IDs, warning), `time_diff` (more than 30 minutes apart, warning).
4. **Status:** `single`, `match`, `mismatch` (any real difference) or `partial` (only a card slip to compare totals, or unreadable items).
5. **Auto-suggest rule** (`should_suggest_link`): same store, within 15 minutes, and same QR or totals within 1%. The bot only asks; it never links receipts silently.

## 5. Libraries

| Library | Used for |
| --- | --- |
| `anthropic` | Claude API (extraction, normalization, complaints) |
| `pydantic`, `pydantic-settings` | Data models, schema for structured outputs, settings from `.env` |
| `Pillow` | Image rotation, resizing, JPEG |
| `zxing-cpp`, `pyzbar` (+ zbar system library), `opencv-python-headless`, `numpy` | QR decoding (zxing-cpp is a pip wheel; zbar is optional) |
| `rapidfuzz` | Fuzzy name matching in the cross-check |
| `supabase` | Database and storage client |
| `aiogram` 3 | Telegram bot (B: Samoyiddin Jo'rayev) |
| `pytest`, `pytest-asyncio`, `qrcode` | Tests (QR test images are generated) |

## 6. Running it for real

`.env` (copy from `.env.example`):

| Variable | Needed for |
| --- | --- |
| `ANTHROPIC_API_KEY` | All AI calls (from console.anthropic.com) |
| `TELEGRAM_BOT_TOKEN` | The bot (from @BotFather) |
| `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` | Real database; leave empty for the in-memory store |
| `EXTRACT_MODEL`, `NORMALIZE_MODEL` | Defaults `claude-sonnet-5-5`, `claude-haiku-5-5` |
| `EXTRACT_EFFORT` | `low` by default; try `medium` only if the eval improves |
| `ENABLE_REFUSAL_FALLBACK` | `true` by default |
| `OVERCHARGE_THRESHOLD`, `OVERCHARGE_MIN_OBS` | 1.30 and 3 by default |

```bash
pip install -r requirements.txt     # plus: apt install libzbar0 / brew install zbar
pytest                              # all unit tests, no keys needed (fake API clients)
python -m tests.eval_accuracy       # real API: accuracy + cost on tests/fixtures/
python -m bot.main                  # run the bot
```

## 7. What is tested and what is not yet

- **Unit tests** (`pytest`) cover every rule above with passing and failing cases, using fake Claude clients, so they run without keys or network.
- **Real receipts:** 15 labeled photos of 11 receipts in `tests/fixtures/`. QR decoding works on 10 of 15 photos (8 before zxing-cpp and the crop pass); with the rebuilt link, 13 of 15 have a tax-portal URL. Validation raises no false flags on any of them.
- **Extraction accuracy** (`python -m tests.eval_accuracy`, real API): 100% correct totals, 93% correct dates, 100% correct item counts, $0.013 per receipt. The script also scores each line item and compares models (`--compare`).
- **Overcharge flags** (`python -m tests.eval_overcharge`, offline): 180 of 180 planted cases correct; 4 of 91 real chain shelf prices flagged.
- **Not yet measured:** the Haiku vs Sonnet comparison (needs an API key), and the soliq.uz page check on many live receipts (B: Samoyiddin Jo'rayev).

## 8. Questions judges may ask

- **Why an LLM instead of classic OCR?** Receipts mix three scripts and many layouts. One vision call reads and structures them directly; classic OCR would still need a parser per layout. We keep the model honest with a strict schema, "never invent" rules, and code-side math and VAT checks.
- **What if the model misreads a number?** Validation flags it (sums, VAT), unreadable fields are marked low confidence, and the user can confirm or edit the total. We never silently change numbers.
- **Privacy?** Photos are in a private bucket; only the photo goes to the Claude API; the complaint call gets no image and no user data; the public dashboard shows only aggregates; `/delete` removes everything.
- **Cost?** $0.013 per receipt measured (Sonnet 5.5, low effort), about $1,300 a month at 100,000 receipts.

More questions and longer answers: [JUDGE_QA.md](JUDGE_QA.md).
