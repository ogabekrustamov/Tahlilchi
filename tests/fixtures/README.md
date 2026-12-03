# Receipt fixtures

One folder per receipt:

```text
tests/fixtures/
  001_korzinka/
    image.jpg        # original photo, as sent to the bot
    expected.json    # hand-labeled truth
```

`expected.json` uses the same fields as the extraction schema (SPEC section 6).
The eval only needs `total`, `datetime` and `items`, but label everything you can:

```json
{
  "receipt_kind": "cashier",
  "store_name": "KORZINKA",
  "tax_id": "123456789",
  "datetime": "2026-12-01T18:20:00+05:00",
  "total": 24000,
  "vat": 2571,
  "items": [
    {"name": "Сут 1л", "qty": 2, "unit_price": 12000, "line_total": 24000}
  ],
  "has_qr": true
}
```

Remove personal data (card numbers, names) from photos before committing.
Target: 15+ receipts for M1, mixed scripts (Latin, Cyrillic, Russian) and stores.

## Current set

15 photos of 11 different receipts (4 are second photos of the same receipt, to test lighting and rotation): driving school services, ERA, XALQ RETAIL, Korzinka (weighed banana, 2 x noodles), Marxamat pharmacy (2), Best Market (4 items), and a torn bottom half with only the total. Cardholder and cashier names are blurred. `notes` in each `expected.json` explains anything unusual.
