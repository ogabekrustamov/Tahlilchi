# Scaling plan

How Tahlilchi grows from a Telegram bot to a national price and receipt-check service. Numbers marked "estimate" are assumptions to check with real quotes; measured numbers say how they were measured.

## The starting point

People already photograph receipts at national scale: 7.47 million people scanned 1.6 billion fiscal receipts in the Soliq app in 2025 for cashback ([Kun.uz, 04.02.2026](https://www.kun.uz/en/news/2026/02/04/uzbekistan-pays-out-over-uzs-15-trillion-in-tax-cashback-in-2025)). The government is also considering replacing the 1% cashback with a receipt lottery ([Kun.uz, 08.07.2026](https://kun.uz/en/news/2026/07/08/uzbekistan-considers-scrapping-1-tax-cashback-on-purchase-receipts-d5cda5)); if that happens, shoppers will look for another reason to keep scanning, and saving money on prices is one.

## Three growth engines

### 1. Crowdsourced price index (the network effect)

Every receipt adds price observations: product, store, date, unit price, often confirmed on soliq.uz. Today we start from 103 public prices for 20 products in 6 chains (Central Bank table on narxtahlil.uz). Each user receipt adds more products, more stores, the bazaar and the corner shop, and daily rather than weekly prices.

- The more people use it, the better `/narx` and the "cheaper at" line get for everyone. A new competitor starts with no data.
- Medians resist outliers; one purchase with several receipts counts once; flags need at least 3 observations.
- Output: a public, anonymous price map by product, store and district on the dashboard.

### 2. B2B and government data (revenue)

Only anonymous, aggregated data is ever shared. We never sell personal data and never let anyone pay to hide a flag.

| Customer | What they get | Model (estimate) |
| --- | --- | --- |
| Competition and Consumer Protection Committee | stores and products most often flagged for overcharge, price spreads by district, verified complaint evidence | yearly contract or grant |
| State Tax Committee | anonymous counts of receipts with no QR or a soliq.uz mismatch, by store type and district | data partnership |
| Central Bank / statistics | a daily, receipt-based price series to complement weekly monitoring | data partnership |
| Retailers and brands | how their prices compare with the market, by product and region | $200 to $2,000 per report or subscription |
| Banks, fintech, accounting software | receipt reading and checks as an API inside their apps | per receipt |
| Small businesses and accountants | expense receipts as bookkeeping data, 1C and Excel export | monthly plan |

### 3. Our own model (cost and data sovereignty)

The opt-in training pipeline is already built: consent, `training_samples` with model output vs best known truth, label sources up to `team_verified`, the soliq.uz total as an independent check, and a clean exporter (`python -m scripts.export_dataset --reviewed`).

| Phase | When (estimate) | What | Gate to move on |
| --- | --- | --- | --- |
| 0. Collect | now to month 3 | Claude in production; collect 5,000 to 10,000 human-checked receipts (user confirmed or edited, team verified) | enough labels across 50+ store types |
| 1. Shadow | months 3 to 6 | fine-tune an open-licence vision model (or OCR + small parser); run it next to Claude on every receipt, users see Claude's answer | ≥ 95% correct totals on our eval set |
| 2. Hybrid | months 6 to 9 | our model first; only receipts it is unsure of, or that fail the code checks, go to Claude; hosting moves to Uzbekistan | quality equal to Claude on the eval set |
| 3. Own | months 9 to 18 | our model handles nearly everything; on-premise option for banks and government | |

Cost at scale (estimate; Claude at the measured $0.013 per receipt; own model on two rented GPU servers at about $1,000 each per month, plus 15% of receipts still sent to Claude):

| Receipts per month | Claude only | Own model + 15% Claude | Saving |
| --- | --- | --- | --- |
| 100,000 | $1,300 | $2,200 | Claude is cheaper |
| 300,000 | $3,900 | $2,600 | about 33% |
| 1,000,000 | $13,000 | $3,950 | about 70% |

The break-even is around 200,000 receipts a month, so we switch when volume justifies it, not before. If the Haiku comparison (`python -m tests.eval_accuracy --compare`) shows Haiku is accurate enough, the Claude-only column drops and the break-even moves later.

## Technical scaling

| Bottleneck | Today | At scale |
| --- | --- | --- |
| Bot | one Railway worker, long polling | webhooks behind a load balancer, several workers; Telegram's per-bot limits apply |
| AI calls | one call per receipt, retried once | a queue (photo saved first, result sent when ready), per-user rate limits, a second cloud for the same model |
| soliq.uz check | headless browser, one page per second | an official receipt-verification API from the Tax Committee (our ask) |
| Database | Supabase Postgres with row-level security | same schema on a managed Postgres in Uzbekistan; price observations partitioned by month |
| Photos | private bucket | in-country object storage, deleted after a fixed period, numbers kept |

## Geography

Tashkent pilot (1,000 users, 10,000 receipts in 3 months) → Samarkand, Bukhara, Fergana valley → other countries with fiscal QR receipts (for example Kazakhstan). The code already separates country-specific parts: the QR URL format and link rebuild (`core/qr.py`), VAT rates (`core/validate.py`), agency contacts (complaint texts) and seed prices (`core/seed_data.py`).
