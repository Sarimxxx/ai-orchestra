# invoicing

Multi-currency invoicing with invoice-level discounts, line/summary tax modes, FX conversion, and credit notes.

## Public API

* `CurrencySpec(code: str, decimals: int)` and `CURRENCIES`: `JPY` (0), `USD` (2), `EUR` (2), `KWD` (3), `BHD` (3).
* `get_currency(code: str) -> CurrencySpec` (raises `ValueError` for unknown currency codes).
* `Money(minor: int, currency: str)`:
  * `Money.parse(text: str, currency: str) -> Money` (rejects more than the currency's `decimals` fractional digits with `ValueError`)
  * `Money.format() -> str` (e.g. `"100 JPY"`, `"12.30 USD"`, `"1.250 KWD"`, `"-0.05 EUR"`)
  * `Money.zero(currency: str) -> Money`
  * Supports `+`, `-`, unary `-`, and `Money` equality/ordering; combining different currencies raises `CurrencyMismatch(ValueError)`.
* `round_decimal(value: Decimal, currency: str) -> int` — converts a major-unit `Decimal` amount to integer minor units using `ROUND_HALF_EVEN`.
* `TaxRate(code: str, percent: Decimal)`.
* `compute_tax_minor(taxable_minor: int, rate: TaxRate) -> int` — tax on an amount in minor units, rounded with `ROUND_HALF_EVEN`.
* `Line(sku: str, unit_price: Money, quantity: int, rate: TaxRate)`.
* `Invoice(currency: str, tax_mode: str = "line", discount_percent: Decimal = Decimal("0"))`:
  * `add(sku, unit_price, quantity, rate) -> Line` (validates currency match and `quantity > 0`; rejects duplicate SKUs with `ValueError`)
  * `subtotal() -> Money`
  * `discount_total() -> Money`
  * `line_discounts() -> dict[str, Money]`
  * `tax_breakdown() -> dict[str, Money]`
  * `tax_total() -> Money`
  * `grand_total() -> Money`
  * `convert(target_currency: str, fx_rate: Decimal) -> Invoice`
* `CreditNoteError(ValueError)`.
* `CreditNote(currency, lines, subtotal, discount_total, tax_breakdown, tax_total, total)`.
* `CreditLedger(invoice: Invoice)`:
  * `remaining() -> dict[str, int]`
  * `issue(quantities: Mapping[str, int] | None = None) -> CreditNote`

## Rules

1. **Currency precision and rounding**: All arithmetic uses integer minor units or `Decimal` (never floats). Rounding from `Decimal` to a currency's minor units uses **round half to even** (`ROUND_HALF_EVEN`, banker's rounding): e.g. `2.5` JPY -> `2`, `3.5` JPY -> `4`; `0.025` USD -> `2` cents, `0.035` USD -> `4` cents; `0.0025` KWD -> `2` fils, `0.0035` KWD -> `4` fils.
2. **Invoice-level discount allocation**: `discount_total = subtotal * discount_percent / 100`, rounded to minor units with `ROUND_HALF_EVEN`. It is allocated across lines proportionally to each line's net amount (`unit_price.minor * quantity`) using the **largest remainder** method in minor units (floor shares first; leftover minor units go one each to lines with the largest remainder; ties favor the earlier line in insertion order). Thus `sum(line_discounts.values()) == discount_total`. A line's taxable amount is `line_net - line_discount`.
3. **Tax modes**:
   * `"line"`: compute tax on each line's taxable amount, rounded to the currency's minor units with `ROUND_HALF_EVEN`, and sum by `rate.code`.
   * `"summary"`: sum the taxable amounts of all lines sharing the same `rate.code` first, then compute and round tax **once** per `rate.code` with `ROUND_HALF_EVEN`.
   * Any other `tax_mode` raises `ValueError`.
   * `tax_breakdown()` preserves the **first-appearance order** of `rate.code` across lines, including `0%` rates.
   * `grand_total() == subtotal() - discount_total() + tax_total()`.
4. **FX conversion**: `invoice.convert(target_currency, fx_rate)` validates `fx_rate > 0` (`ValueError` otherwise), converts each line's unit price (`Decimal(unit_price.minor) / (10 ** src_decimals) * fx_rate`) to `target_currency` minor units with `ROUND_HALF_EVEN`, preserves `tax_mode`, `discount_percent`, line order, SKUs, quantities, and tax rates.
5. **Credit notes**:
   * `issue(quantities=None)` credits all remaining quantities on the invoice.
   * `issue(quantities={sku: qty, ...})` validates **all** entries before mutating state (atomic on error): non-empty mapping, every `sku` exists on the invoice, every `qty` is an integer `> 0`, and `qty <= remaining[sku]`. Violations raise `CreditNoteError` leaving `remaining()` and prior credits unchanged.
   * All monetary fields on a `CreditNote` (`subtotal`, `discount_total`, every value in `tax_breakdown`, `tax_total`, `total`) are **negative** (or zero). One exception: on a closing credit note `discount_total` and the values of `tax_breakdown` (and so `tax_total`) settle earlier rounding and may be positive.
   * For a **non-closing** credit note (some quantity remains on the invoice afterwards):
     * `subtotal = -sum(line_unit_price.minor * qty)`
     * `discount_total = -sum(allocated_discount_for_qty)` where each SKU's credited discount is rounded from `Decimal(line_discount) * qty / line.quantity` with `ROUND_HALF_EVEN`.
     * Each rate's tax in `tax_breakdown` is computed over the credited lines using the invoice's `tax_mode` (`"line"` or `"summary"`) on `(line_net_credit - line_discount_credit)`, negated.
   * For the **closing** credit note (brings **every** SKU's remaining quantity to `0`):
     * `discount_total` is set to `-(invoice.discount_total().minor + sum(prior.discount_total.minor))`.
     * Each rate's tax in `tax_breakdown` (in the invoice's rate-code order) is set to `-(invoice_tax[code].minor + sum(prior.tax_breakdown.get(code, 0).minor))`.
     * `tax_total = sum(tax_breakdown.values())`, `total = subtotal - discount_total + tax_total`.
     * Therefore, across all issued credit notes covering the full invoice: `sum(note.subtotal) == -invoice.subtotal()`, `sum(note.discount_total) == -invoice.discount_total()`, `sum(note.tax_total) == -invoice.tax_total()`, and `sum(note.total) == -invoice.grand_total()`.
