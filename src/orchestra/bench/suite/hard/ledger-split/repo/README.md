# ledger

Small invoicing helpers: money, VAT, invoices and bill splitting.

## Rounding rules

1. Amounts are whole cents (`Money.cents`). Floats are never used for money.
2. A percentage of an amount (`Money.percent`) is rounded to the cent **half up**, that is
   away from zero: 10.5 cents becomes 11 and -10.5 cents becomes -11.
3. VAT is computed **per invoice line** with rule 2. The VAT of an invoice, and the VAT of
   each rate in its breakdown, is the sum of the VAT of its lines.
4. Splitting an amount by weights (`allocate`) uses the largest remainder method: each
   share first gets `floor(amount * weight / total_weight)` cents; the cents left over go
   one each to the shares with the largest remainders; equal remainders favour the earlier
   share. Shares therefore always add up exactly to the amount.
5. A negative amount (a refund) is split like its absolute value, then every share is
   negated.
6. Weights are non-negative whole numbers. A negative weight, or weights that add up to
   zero, raise `ValueError`.

Every function that splits money (`allocate`, `split_bill`, `split_evenly`) follows rules
4 to 6.
