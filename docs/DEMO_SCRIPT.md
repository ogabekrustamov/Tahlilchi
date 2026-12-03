# Demo script (3 minutes)

One presenter speaks, one drives the phone (screen mirrored), one drives the laptop with the dashboard. Rehearse twice with a stopwatch.

## Before you go on stage

- [ ] Bot is running on Railway, one replica, no local copy using the same token.
- [ ] Send a test photo 10 minutes before. The soliq.uz page check needs a receipt **less than 48 hours old**: buy something on the day (a Korzinka or Havas receipt with a clear QR is best) and keep it flat.
- [ ] Seed prices are fresh: `OBSERVED_AT` in `core/seed_data.py` is within 30 days, or the overcharge check has nothing to compare with.
- [ ] Have a second receipt of the same purchase (the card slip) for the cross-check.
- [ ] Dashboard open in a browser tab: Prices page and Flags page. `/dashboard` link generated in the last 24 hours for the "My receipts" page.
- [ ] **Backup video** of the whole flow on the laptop, ready to play: TODO (team): record it and link it in the README.
- [ ] Phone on Do Not Disturb, brightness up, Telegram font large.

## The script

| Time | Who / screen | Say | Do |
| --- | --- | --- | --- |
| 0:00 | Presenter, slide | "Last year Uzbeks reported almost 75,000 cases of shops not giving a receipt, in nine months. Complaints to the consumer-protection committee rose by three quarters in a year. And the same kilo of minced meat costs 85,000 in one chain and 140,000 in another. Nobody checks their receipt at the till." | Problem slide with the three numbers and sources |
| 0:20 | Presenter | "Meet Dilnoza. She already scans receipts for cashback. Tahlilchi turns that photo into an answer." | Persona slide |
| 0:30 | Phone | "She sends the photo to our Telegram bot." | Send today's receipt photo |
| 0:35 | Phone | "In a few seconds: store, items, total, VAT, read from Uzbek, Cyrillic or Russian, and the math checked by code, not by the AI." | Card appears; point at items and the ✅ / ⚠️ line |
| 0:50 | Phone | "Here is the important part: the bot opens the official soliq.uz record and compares every field." | Wait for "✅ Matches the official receipt on soliq.uz" (or tap 🔗 Open on soliq.uz if the check is slow) |
| 1:05 | Phone | "And it tells her where it's cheaper." | Point at "💡 Cheaper at" |
| 1:15 | Phone | "Shops often give two papers: a cashier receipt and a fiscal receipt, plus the card slip. Tahlilchi checks they agree." | Tap ➕ Add another receipt for this purchase, send the card slip; show the cross-check card |
| 1:35 | Phone | "If something is wrong, one tap writes a polite complaint in Uzbek or Russian, with the right agency and phone number. She sends it herself; we never act for her." | Tap 📝 Complaint on a receipt with a flag (use a prepared one, see below) |
| 1:55 | Laptop | "Every receipt also feeds a public price map. No personal data, just medians by store." | Dashboard: Prices, then Flags |
| 2:10 | Laptop | "And her own history, by a private link that expires in 24 hours." | My receipts page |
| 2:20 | Presenter, slide | "Results on real receipts: 100% of totals, 93% of dates, about 1 cent per receipt, QR read on 10 of 15 hard photos and a soliq.uz link on 13." | Results slide |
| 2:35 | Presenter, slide | "The Soliq app proves a receipt exists. Tahlilchi checks it's right, that the price was fair, and helps you act. Next: a Tashkent pilot, hosting in Uzbekistan and our own model trained on opt-in receipts." | "How we differ" + roadmap slide |
| 2:55 | Presenter | "Tahlilchi: Chekingiz, tekshirildi. Your receipt, checked. Try it: TODO @bot_username." | QR code to the bot on the last slide |

## A receipt with a problem, for the complaint step

A clean receipt has no complaint to draft ("No problems were found"). Prepare one receipt that shows a flag:

- the torn card slip `tests/fixtures/010_card_slip_torn/image.jpg` (no store and no items, so it should come back with low-confidence warnings; try it before the demo), or
- a real receipt where you buy an item priced well above the seed median (check with `/narx <product>` first), or
- a cashier receipt and card slip from one purchase with different totals (cross-check flag).

## If something breaks

| Problem | What to do |
| --- | --- |
| Bot doesn't answer in 15 s | Say "the live network is slow, here is the same flow recorded this morning" and play the backup video from the same timestamp |
| soliq.uz check doesn't finish | Tap 🔗 Open on soliq.uz to show the official page; say "the official page confirms the total" |
| QR not read | Say "the QR is curled, so the bot rebuilt the official link from the printed fiscal number", and tap the link |
| Dashboard empty | Use the Prices page (seed data is always there) |

## Questions to expect

See [JUDGE_QA.md](JUDGE_QA.md): data localization, soliq.uz terms, cost at 100,000 receipts, what if Anthropic is down, our own model, built during the hackathon.
