# Tahlilchi dashboard (`web/`)

Next.js 15 (App Router) + Supabase anon key. Uzbek UI. Three pages (F11):

| Page | Path | Data |
| --- | --- | --- |
| Umumiy (Home) | `/` | `v_public_stats`: receipts checked, receipts with problems, soliq.uz matches and differences, missing fiscal receipts, overcharges; how it works; "Open the bot" button (`NEXT_PUBLIC_BOT_URL`) |
| Narxlar (Prices) | `/prices` | `v_prices_by_store`: products x stores, median unit price for 30 days, search, cheapest store highlighted, price spread |
| Ogohlantirishlar (Flags) | `/flags` | `v_flags_by_store` (stacked bars by flag type, top 10 stores) and `v_recent_flags` (last 50, no user data) |
| Chek (Receipt detail) | `/me/<id>?t=<token>` | `dashboard_my_receipt(p_token, p_receipt_id)` RPC: photo (10-minute signed URL), soliq.uz link or "expired after 48 h", total/VAT/payment, problems, items |
| Mening cheklarim (My receipts) | `/me?t=<token>` | `dashboard_my_receipts(p_token)` RPC: summary tiles, receipts grouped by purchase with readable problem details (incl. soliq.uz differences) and items, monthly spending by category |

The anon key can only read the four views and call the RPC (see `db/schema.sql`). `/me` is
server-rendered on every request, is not indexed, and shows nothing without a valid, unexpired token from
the bot's `/dashboard` command.

## Run locally

```bash
cd web
npm install
cp ../.env.example .env.local   # fill NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY
npm run dev                      # http://localhost:3000
```

## Deploy on Vercel

1. Import the GitHub repo in Vercel and set **Root Directory** to `web`.
2. Add `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` (Supabase: Project Settings > API) and optionally `NEXT_PUBLIC_BOT_URL` (your bot's t.me link).
   To show receipt photos, also add `SUPABASE_SERVICE_KEY` (server-only, no `NEXT_PUBLIC_` prefix: it never reaches the browser). The server uses it only to sign a 10-minute photo link after the token check passed.
3. Deploy, then set the bot's `DASHBOARD_URL` to the Vercel URL (no trailing slash) so `/dashboard` links to `<url>/me?t=...`.

## Telegram Mini App

The same site runs inside Telegram. With an `https://` `DASHBOARD_URL`, the bot:

- sends `/dashboard` (and the "🌐 Cheklarim (veb)" button) as a **web app button**, so "My receipts" opens inside Telegram with the user's 24-hour token;
- sets the chat **menu button** (next to the message field) to open the dashboard home.

Inside Telegram the sidebar becomes a bottom tab bar (`components/TelegramInit.tsx` loads Telegram's `telegram-web-app.js`, calls `ready()` and `expand()`). Nothing to configure in @BotFather. With an `http://localhost` URL the bot falls back to a normal link, because Telegram allows only https for web apps.

Prices and flags are cached for 60 seconds.
