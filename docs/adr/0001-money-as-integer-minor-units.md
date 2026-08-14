# 1. Money as integer minor units

## Status

Accepted.

## Context

ExpenseFlow stores and computes monetary amounts in two places per expense: the amount as
originally entered (`original_amount_minor`, in the submitter's currency) and that amount
converted to the base currency, INR (`base_amount_minor`). A currency conversion multiplies an
amount by an FX rate, an operation that is exactly where floating-point representation error
tends to surface — and approve/reject decisions are made against `base_amount_minor`, so any
drift there is a decision made on a silently wrong number.

## Decision

Amounts are stored and manipulated as integers in minor units (e.g. paise for INR, cents for
USD) everywhere in the system — never as `float` or `Decimal`. This is enforced by convention
(`CLAUDE.md`: "Money is stored as integer minor units, never float") and by schema (`app/models.py`
has `CheckConstraint` clauses requiring `original_amount_minor > 0` and `base_amount_minor > 0`;
`app/schemas.py`'s `ExpenseCreate.original_amount_minor` is `Field(gt=0)`, an `int`).

The FX rate itself is stored the same way: `fx_rate_scaled` is an integer, fixed-point scaled by
`1,000,000` (so the real rate is `fx_rate_scaled / 1_000_000`), rather than a `float`. Conversion
is `base_amount_minor = round(original_amount_minor * fx_rate_scaled / 1_000_000)`, computed once
at submission time and never recomputed — so a later change in the FX rate doesn't retroactively
change a stored expense's base amount.

## Alternatives considered

- **`float` amounts (e.g. `150000.00`).** Rejected. IEEE-754 doubles cannot represent most
  decimal fractions exactly; repeated arithmetic (especially multiplication by an FX rate)
  accumulates rounding error. For an approval workflow, a one-paise drift between what a
  submitter saw and what got stored is a correctness bug, not a rounding footnote.

- **`Decimal` amounts.** Rejected for this PoC. `Decimal` avoids the binary-fraction problem and
  would have been a reasonable choice, but it doesn't map cleanly onto SQLite's storage classes
  (SQLite has no native fixed-point/decimal type — it would still be stored as `TEXT` or `REAL`
  under the hood), and it adds serialization complexity through pydantic and JSON (JSON has no
  decimal type either, so API responses would need a string or float encoding regardless).
  Plain integers sidestep both problems: SQLite's `INTEGER` is exact, and JSON numbers up to
  2^53 round-trip exactly.

- **Storing the FX rate as a `float`.** Rejected for the same reason as float amounts: the rate
  is exactly the value that turns an exact integer into `base_amount_minor`, so letting the rate
  itself carry binary-fraction error defeats the point of keeping the amount an integer. Storing
  it as `fx_rate_scaled` (integer, scaled by `1,000,000`) keeps every number in the conversion
  path exact and gives an auditable trail of exactly what rate produced a given
  `base_amount_minor`.

## Consequences

**Positive:**
- Arithmetic is exact and reproducible — the same inputs always produce the same
  `base_amount_minor`, with no platform- or library-dependent rounding differences.
- Constraints like `original_amount_minor > 0` are simple integer `CHECK` clauses, not
  epsilon-based float comparisons.
- No precision is lost serializing to/from JSON, since API consumers exchange plain integers.

**Negative / costs:**
- Every caller of the API must know the amount is in minor units and divide by 100 (or the
  relevant subunit factor) for display — a caller that forgets this will show amounts 100x too
  large. The bundled Streamlit UI's `_format_minor()` helper (`ui/app.py`) exists specifically to
  centralize this conversion for display.
- Minor-unit assumption (2 decimal places, factor of 100) is INR/USD-shaped; currencies with a
  different number of minor-unit decimals (e.g. JPY, which has none) aren't accounted for
  anywhere in the current schema or conversion logic. This is an open gap, not something this
  ADR resolves.
- The FX conversion this ADR's integer-rate approach is meant to support is not actually wired
  up yet — `app/routes.py` currently hardcodes `fx_rate_scaled = 1_000_000` (a fixed 1:1 rate)
  with a `TODO` for a real rate lookup. The integer representation is in place; the live
  conversion is not.
