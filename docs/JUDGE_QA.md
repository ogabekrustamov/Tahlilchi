# Hard questions judges may ask, and our answers

Short answers first, then the detail. Every number has a source or a command that reproduces it. Where something is a plan, it says so.

Contents: [Data localization](#data-localization) · [soliq.uz terms](#soliquz-terms) · [Cost](#cost) · [If Anthropic is down](#if-anthropic-is-down) · [Our own model](#our-own-model) · [Is it AI if it calls an API?](#is-it-ai-if-it-calls-an-api) · [Built during the hackathon?](#built-during-the-hackathon) · [Accuracy](#accuracy) · [False flags](#false-flags) · [Why not the Soliq app?](#why-not-the-soliq-app)

## Data localization

**Q: Uzbekistan's personal-data law says citizens' data must be stored in the country. You send photos to Supabase and Anthropic abroad. Is that legal?**

**Short answer:** For the hackathon prototype we run on foreign cloud services, we collect as little personal data as we can, and in-country hosting is the first step before a public launch. The law also changed in March 2026.

- **What the law says now.** The 2021 amendment required personal data of Uzbek citizens to be stored on servers in Uzbekistan ([Mondaq summary](https://www.mondaq.com/data-protection/1070336/personal-data-of-uzbek-citizens-now-must-be-stored-in-uzbekistan)). Amendments signed on 26 March 2026 keep strict in-country storage only for biometric and genetic data and for telecom subscribers' data. Other personal data may be stored abroad if the destination country is recognised as adequate, or the operator uses approved standard contractual clauses or binding corporate rules, or follows the listed international standards ([Kun.uz, 28.03.2026](https://kun.uz/en/news/2026/03/28/uzbekistan-amends-personal-data-law-to-facilitate-global-payment-systems)). We are not lawyers; before launch we will get a legal opinion.
- **What we store.** A Telegram ID, a language, receipt photos in a private bucket, and the receipt numbers. No name, phone or passport. Store names and prices are business data, not personal data. Card numbers and names on receipts are not extracted.
- **What Anthropic gets.** Only the receipt photo, to read it. The complaint call gets a fact sheet with no photo and no user data. Under Anthropic's commercial terms, API inputs are not used to train their models.
- **The user stays in control.** `/delete` removes all rows and photos. Training use is opt-in (`/consent`) and can be withdrawn.
- **The plan.** (1) Move Supabase (Postgres + storage) to a data centre in Uzbekistan, which is standard Postgres and needs no code change, and register the database in the State Register of Personal Databases. (2) Delete photos after a fixed period (for example 90 days) and keep only the numbers. (3) Replace the external model with our own model hosted in the country (see [Our own model](#our-own-model)), so photos never leave Uzbekistan.

## soliq.uz terms

**Q: You load the official soliq.uz receipt page automatically. Is that allowed?**

**Short answer:** We do exactly what a shopper does by tapping the QR link, for that shopper's own receipt, once, slowly. We don't scrape, and we want an official integration.

- The fiscal QR printed on every receipt is a public link to `ofd.soliq.uz/check`, put there so buyers can check their receipt. The bot opens that link only for a receipt the user sent, once per receipt, at most one page per second, with a 15 s timeout (`core/fiscal_browser.py`). It never calls the page's private API directly and never collects receipts it wasn't given.
- We found no published terms of use for automated access to the check page. The Tax Committee publishes a free open-data service for taxpayer information ([gov.uz](https://gov.uz/ru/soliq/pages/soliq-organlarining-markaziy-ma-lumotlar-bazasi-bilan-integratsiya)), but it doesn't cover receipts.
- If the page can't be read or we are asked to stop, the bot falls back to an "Open on soliq.uz" button and lets the user confirm the total. `FISCAL_CHECK=off` disables it in one setting.
- **Ask:** an official receipt-verification API from the Tax Committee. It would make the check instant and reliable, and would remove the 48-hour window we see on the public page.

## Cost

**Q: What does it cost per receipt, and at 100,000 receipts a month?**

**Short answer:** $0.013 per receipt measured, so about $1,300 a month for the AI at 100,000 receipts, or about 1.3 cents per user receipt. Hosting adds a few hundred dollars.

| Item | Per receipt | 100,000 receipts / month | Source |
| --- | --- | --- | --- |
| Receipt reading, Claude Sonnet 5.5, low effort | $0.013 | $1,300 | measured on 15 real photos, `python -m tests.eval_accuracy` |
| Product names, Claude Haiku 5.5 (one call per receipt, a few hundred tokens) | about $0.0003 (estimate) | about $30 | list price $0.10 / $0.50 per million tokens |
| Complaint draft (only when the user taps Complaint) | about $0.003 (estimate) | small: only a few percent of receipts | Sonnet list price |
| Supabase, Railway, Vercel | | about $100 to $500 (estimate) | provider price lists |
| **Total** | | **about $1,500 to $1,900** | |

Ways to cut it, in order:

1. **A cheaper reading model where it's accurate enough.** Haiku 5.5's list price is 20 times lower per token than Sonnet 5.5. If `python -m tests.eval_accuracy --compare` shows Haiku reads totals as well on our photos, the reading cost at 100,000 receipts drops from about $1,300 to under $100. A hybrid also works: Haiku first, Sonnet only when the validation rules flag a problem. TODO: run the comparison and put the numbers in the README.
2. **No repeated calls.** The same photo sent twice already costs nothing (SHA-256 dedup), and product names are cached.
3. **Our own model** once volume passes roughly 200,000 receipts a month ([SCALING.md](SCALING.md)).

## If Anthropic is down

**Q: Your whole product depends on one API. What happens when it's unavailable?**

**What happens today:** every call has a timeout and one retry. If it still fails, the user gets a clear "couldn't read this receipt, please try again" message instead of a crash (typed errors in `core/extract.py`, friendly texts in `bot/texts/`). Nothing is half-saved, so resending the same photo later is safe.

**What still works without the AI:** QR decoding, the soliq.uz check, `/narx`, `/stats`, the dashboard and complaint contacts. Reading the items is the only step that needs the model.

**What we will add** (plan, not built yet):

- **Queue and retry.** Save the photo, tell the user "we'll send the result in a few minutes", and process it when the API is back.
- **Same model, second cloud.** Claude models are also sold through Amazon Bedrock and Google Cloud Vertex AI. The Anthropic SDK has clients for both, so a fallback is a change to `core/extract.py: make_client` plus a setting.
- **Model as a setting.** `EXTRACT_MODEL` already switches models without code changes, so we can move to another Claude model in minutes.
- **Our own model** as the long-term answer ([Our own model](#our-own-model)).
- **The architecture keeps judgment in code.** Math, VAT, fiscal, overcharge and cross-check rules don't depend on the AI provider, so swapping the reader doesn't change any verdict logic.

## Our own model

**Q: Everything is calls to Claude. Will you ever have your own model?**

**Short answer:** Yes, and the data pipeline for it is already built. We'll switch only when our model is as accurate and volume makes it cheaper.

- **Built today:** opt-in consent (`/consent`), a `training_samples` table that keeps the model's raw output next to the best known truth, label sources from weakest to strongest (`model` → `user_confirmed` → `user_edited` → `team_verified`), the soliq.uz total as an independent check, and an exporter that writes `images/` + `labels.jsonl` with no user IDs (`python -m scripts.export_dataset --reviewed`).
- **Path:** collect 5,000 to 10,000 human-checked receipts → fine-tune an open-licence vision model (or OCR + a small parser) → run it in the shadow next to Claude and compare on our eval → hybrid (our model first, Claude only when unsure) → fully own, hosted in Uzbekistan. Details and costs: [SCALING.md](SCALING.md).
- **Rule we keep:** we train on human-checked labels, not on raw Claude outputs, and check the model provider's terms before training.

## Is it AI if it calls an API?

**Q: You didn't train a model. Where is your AI work?**

The AI work is making a general model reliable on a narrow, messy, local task, and proving it with measurements:

- A strict schema with structured outputs, "never invent a value" rules and low-confidence fields, so the model can't return free text or guessed numbers.
- Code-side checks (math, VAT, dates, soliq.uz) that catch model mistakes instead of trusting the model.
- An evaluation set of real Uzbek receipts in three scripts, a per-item scorer and a model comparison mode (`tests/eval_accuracy.py`).
- Computer vision for the fiscal QR: locate, crop, correct perspective, remove shadows, threshold (`core/qr.py`), raising QR reads from 8 to 10 of 15 real photos.
- A data pipeline for training our own model ([Our own model](#our-own-model)).

## Built during the hackathon?

**Q: Your first commits landed minutes apart, and SPEC.md says "Hand this file to Claude Code". Was this pasted in?**

Facts from the git history: the first commit is on 02.12.2026; 76 commits across 02.12 and 03.12 from three team members, plus merged pull requests per area. The spec was written first and given to a coding assistant one milestone at a time, as the spec itself says; the team owned the design, the real receipts, the labels, the tests and the review.

TODO (team): explain in your own words why 14 commits arrived within 7 minutes (for example, if work done locally was pushed in one go), and how you split and reviewed the work. Be ready to open any file and explain it.

## Accuracy

**Q: 15 photos is a small test. How do you know it works?**

- 15 photos of 11 distinct real receipts, deliberately hard: Uzbek Cyrillic and Russian, a torn card slip, curled and shadowed paper, a pharmacy and a driving school. Results: 100% totals, 93% dates, 100% item counts.
- The eval now scores every line item and every field, and compares models on the same photos.
- Anything the model misreads is usually caught by the code checks (lines vs total, VAT), and the user can confirm or edit the total. We never change numbers silently.
- TODO (team): grow the labeled set to 30 to 50 receipts (more Cyrillic, faded, crumpled) and rerun.

## False flags

**Q: What if Tahlilchi flags an honest shop?**

Flags are facts with numbers ("38% above the 30-day median of 5 stores"), not accusations, and need at least 3 price observations. On known cases (`python -m tests.eval_overcharge`): 180 of 180 planted prices handled correctly; on real chain shelf prices, 4 of 91 are flagged, all 31% to 38% above the other chains. Complaints are drafts the user reviews and sends; the bot never contacts an agency itself.

## Why not the Soliq app?

**Q: The Soliq app already scans fiscal receipts. Why do we need this?**

7.47 million people used the Soliq app's cashback in 2025 ([Kun.uz](https://www.kun.uz/en/news/2026/02/04/uzbekistan-pays-out-over-uzs-15-trillion-in-tax-cashback-in-2025)), so people already photograph receipts. The Soliq app registers that a receipt exists. Tahlilchi reads every line, checks math, VAT and the soliq.uz record field by field, cross-checks the cashier receipt against the fiscal receipt and card slip, compares each price with other stores, and drafts a complaint. Full comparison: [README, How we differ](../README.md#how-we-differ).
