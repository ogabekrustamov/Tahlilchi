# Tahlilchi dashboard (`web/`)

Next.js 15 (App Router) + Supabase anon key. Uzbek UI. Three pages (F11):

| Page | Path | Data |
| --- | --- | --- |
| Narxlar (Prices) | `/` | `v_prices_by_store`: products x stores, median unit price for 30 days, search, cheapest store highlighted |
| Ogohlantirishlar (Flags) | `/flags` | `v_flags_by_store` (stacked bars by flag type, top 10 stores) and `v_recent_flags` (last 50, no user data) |
| Mening cheklarim (My receipts) | `/me?t=<token>` | `dashboard_my_receipts(p_token)` RPC: receipts grouped by purchase, flags, monthly spending by category |

The anon key can only read the three views and call the RPC (see `db/schema.sql`). `/me` is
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
2. Add `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` (Supabase: Project Settings > API).
3. Deploy, then set the bot's `DASHBOARD_URL` to the Vercel URL (no trailing slash) so `/dashboard` links to `<url>/me?t=...`.

Prices and flags are cached for 60 seconds.
