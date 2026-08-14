# ExpenseFlow Architecture

PoC scope per `CLAUDE.md`: submit an expense, convert it to base currency (INR), approve or reject it. No auth system, no production hardening.

## Design decisions taken

These weren't explicitly specified in `CLAUDE.md`; each is a deliberate choice, not an assumption to be silently relied on:

1. **`app/fx.py` added as a 6th module.** `CLAUDE.md` names 5 files, but the external `httpx` call to the FX-rate provider needs to be isolated so it can be mocked in tests and kept out of `routes.py`.
2. **No auth layer.** `submitted_by` and `reviewed_by` are plain caller-supplied strings in the request body. Nothing validates identity — acceptable for a PoC, must change before this is production.
3. **Read endpoints included.** `GET /expenses` and `GET /expenses/{id}` aren't named in the brief's journey, but approve/reject is meaningless without a way to see what's pending, so they're treated as required support for the stated journey rather than an invented feature.
4. **FX rate stored as a fixed-point integer, not a float.** Keeps the "money is never float" rule effectively extended to the rate that produces money, avoiding rounding drift between what was shown and what was stored.

## 1. Schema — `expenses` table

```sql
CREATE TABLE expenses (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    description          TEXT    NOT NULL,
    category             TEXT    NOT NULL,
    original_amount_minor INTEGER NOT NULL CHECK (original_amount_minor > 0),
    original_currency    TEXT    NOT NULL,
    fx_rate_scaled       INTEGER NOT NULL CHECK (fx_rate_scaled > 0),
    base_amount_minor    INTEGER NOT NULL CHECK (base_amount_minor > 0),
    status               TEXT    NOT NULL DEFAULT 'PENDING'
                                 CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    submitted_by         TEXT    NOT NULL,
    created_at           TEXT    NOT NULL,
    reviewed_by          TEXT,
    reviewed_at          TEXT,
    rejection_reason     TEXT
);
```

| Column | Type | Why it exists |
|---|---|---|
| `id` | `INTEGER PRIMARY KEY` | Stable identifier for lookups and approve/reject actions. |
| `description` | `TEXT NOT NULL` | Human-readable context an approver needs to make a decision. |
| `category` | `TEXT NOT NULL` | Free-text spend category (e.g. "Travel", "Meals"), supplied by the submitter. |
| `original_amount_minor` | `INTEGER NOT NULL` | The amount as entered, in minor units of the *original* currency. Kept separate from the converted value so the source of truth (what was actually spent) is never lost to a later rate change. |
| `original_currency` | `TEXT NOT NULL` | ISO-4217 code of the currency the expense was incurred in. |
| `fx_rate_scaled` | `INTEGER NOT NULL` | The FX rate used at submission time, fixed-point scaled by `1,000,000` (rate = value / 1e6). Stored as an integer — never a float — for the same reason money is: repeatable, exact arithmetic and an audit trail of exactly what rate produced `base_amount_minor`. |
| `base_amount_minor` | `INTEGER NOT NULL` | `original_amount_minor` converted to INR paise, computed once at submission and never recomputed. This is what approval decisions are made against, so it must stay stable even if the FX rate later changes. |
| `status` | `TEXT NOT NULL DEFAULT 'PENDING'` | Drives the approval workflow. `CHECK` constraint substitutes for a native enum, which SQLite doesn't have. |
| `submitted_by` | `TEXT NOT NULL` | Who filed the expense. Plain string — see decision #2 above. |
| `created_at` | `TEXT NOT NULL` | ISO-8601 UTC timestamp; audit ordering and "when was this filed." |
| `reviewed_by` | `TEXT` (nullable) | Who approved/rejected; null while `PENDING`. |
| `reviewed_at` | `TEXT` (nullable) | When it was reviewed; null while `PENDING`. |
| `rejection_reason` | `TEXT` (nullable) | Free-text feedback to the submitter; only meaningful when `status = REJECTED`. |

## 2. Endpoints

| Method | Path | Request body | Response |
|---|---|---|---|
| `POST` | `/expenses` | `{ description, amount_minor, currency, category, submitted_by }` | `201` full expense object (`status = PENDING`, `base_amount_minor` and `fx_rate_scaled` computed server-side) |
| `GET` | `/expenses` | — (optional `?status=PENDING` and/or `?category=` query filters) | `200` list of expense objects |
| `GET` | `/expenses/{id}` | — | `200` expense object, `404` if not found |
| `POST` | `/expenses/{id}/approve` | `{ reviewed_by }` | `200` updated expense (`status = APPROVED`); `409` if not currently `PENDING`; `404` if not found |
| `POST` | `/expenses/{id}/reject` | `{ reviewed_by, rejection_reason? }` | `200` updated expense (`status = REJECTED`); `409` if not currently `PENDING`; `404` if not found |

Approve/reject are separate endpoints (not a generic `PATCH .../status`) so an invalid transition — e.g. setting status back to `PENDING` — isn't representable in the API at all.

## 3. File layout

| File | Contents |
|---|---|
| `app/main.py` | FastAPI app instance, `load_dotenv()`, mounts the router from `routes.py`, startup hook to create tables. |
| `app/db.py` | SQLAlchemy engine + `SessionLocal` + declarative `Base`, `get_db` dependency. DB path read from an env var. |
| `app/models.py` | SQLAlchemy ORM model for `Expense`, mapping to the `expenses` table above. |
| `app/schemas.py` | Pydantic v2 models: `ExpenseCreate`, `ExpenseOut`, `ApproveRequest`, `RejectRequest`. |
| `app/fx.py` | `httpx` client wrapping the external FX-rate API; converts a raw rate into `fx_rate_scaled`; reads the provider URL/key from env vars. |
| `app/routes.py` | The 5 endpoints above. Calls `fx.py` for conversion and `db.py`/`models.py` for persistence; contains no `httpx` or SQL details itself. |

## 4. Edge cases

**1. FX-rate provider is down, slow, or returns garbage.**
Submission depends on a live external call. Handling: wrap the `httpx` call in `fx.py` with an explicit timeout; on failure or malformed response, raise before any DB write happens — the insert only happens after a valid rate is in hand, so there's no half-converted row left behind. Client gets a `502`/`504` and can retry; nothing partial is ever persisted.

**2. Concurrent approve/reject on the same expense (race condition).**
Two requests could both read `status = PENDING` and both proceed — a classic read-then-write race. Handling: the approve/reject handlers issue a single atomic `UPDATE expenses SET status = ... WHERE id = ? AND status = 'PENDING'` and check the affected row count, instead of reading the row first and writing separately. If zero rows were affected, the expense was already decided — return `409 Conflict` rather than silently overwriting a prior decision.

**3. Rounding when converting to base currency.**
Multiplying an integer amount by a rate can produce a fractional paise value, and floats would introduce drift the "never float" rule exists to prevent. Handling: the FX rate is stored and applied as `fx_rate_scaled` (integer, scaled by `1,000,000`), so `base_amount_minor = round(original_amount_minor * fx_rate_scaled / 1_000_000)` using integer division with a single, consistent rounding rule (round-half-up) applied once at submission — never recomputed, never done in floating point.
