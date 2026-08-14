# ExpenseFlow — Handoff

## What it does

ExpenseFlow is a small API for one user journey: submit an expense, convert it to a base
currency (INR), then approve or reject it. It is a proof of concept — there is no auth layer,
no rate limiting, and no production hardening. See `docs/ARCHITECTURE.md` for the full design
rationale and `README.md` for the endpoint reference.

An optional Streamlit UI (`ui/app.py`) is bundled as a thin client over the API, useful for
manual testing without curl/Postman.

## How it works

**Request flow.** `app/main.py` builds the FastAPI app, mounts `app/routes.py`'s router, and
runs `init_db()` on startup (via a lifespan hook) to create the `expenses` table if it doesn't
exist. Every route handler takes a SQLAlchemy `Session` via the `get_db` dependency in
`app/db.py`, which opens a session per request and closes it in a `finally` block.

**Data model.** A single table, `expenses` (`app/models.py`), holds everything. Money is always
an integer in minor units (paise) — never a float — both for the original amount and the
INR-converted amount. See `docs/adr/0001-money-as-integer-minor-units.md` for why. Status is a
plain string (`PENDING` / `APPROVED` / `REJECTED`) constrained by a SQLite `CHECK`, since SQLite
has no native enum type.

**Currency conversion.** `POST /expenses` is supposed to look up a live FX rate and convert
`original_amount_minor` to INR. Right now this is a placeholder: `app/routes.py` hardcodes
`fx_rate_scaled = 1_000_000` (a fixed 1:1 rate) and sets `base_amount_minor` equal to
`original_amount_minor`, with a `TODO` marking where a real rate lookup belongs. **Any
deployment that needs real currency conversion needs this wired up first** — right now a $100
expense is recorded as ₹100, not converted at all.

**Approve/reject concurrency.** Both actions execute a single atomic
`UPDATE expenses SET status = ... WHERE id = ? AND status = 'PENDING'` and check the affected
row count, rather than reading then writing. This closes the race where two concurrent
requests both see `PENDING` and both try to act — the loser gets `409 Conflict` instead of
silently overwriting the first decision.

**Insights endpoint.** `GET /reports/insights` (`app/insights.py`) sends a summary of all
expenses (amount, category, status — no PII) to the Anthropic Messages API
(`claude-sonnet-4-6`) and asks for three short bullet insights. If the API call fails for any
reason (missing/invalid key, network error, rate limit), it logs the error and returns a fixed
fallback string instead of a 5xx — this endpoint is designed to never break the rest of the
app.

## What a deployment engineer needs to know

**Runtime.** Python 3.12, FastAPI served by Uvicorn. No process manager, health check, or
Dockerfile is included — this repo is app code only.

**Database.** SQLite, a single file (`expenseflow.db`), path controlled by
`EXPENSEFLOW_DATABASE_URL` (defaults to `sqlite:///./expenseflow.db`). There are no migrations —
`init_db()` calls `Base.metadata.create_all()` on startup, which creates missing tables but
**does not alter existing ones**. Any schema change to `app/models.py` after the table already
exists in a deployed environment needs a manual migration; there is no Alembic (or similar) set
up.

SQLite is a single-writer database. If this is ever run with more than one Uvicorn worker
process (`--workers > 1`), concurrent writes can hit `database is locked` errors — the current
code assumes a single process. Moving to Postgres (or similar) means swapping
`EXPENSEFLOW_DATABASE_URL` and confirming the SQLite-specific `check_same_thread=False`
connect arg in `app/db.py` doesn't need adjusting for the new driver.

**Secrets / environment.** Two env vars matter in practice:

| Variable | Required | Effect if missing |
|---|---|---|
| `ANTHROPIC_API_KEY` | Only for `/reports/insights` | Endpoint returns the fallback message instead of failing; rest of the app is unaffected |
| `EXPENSEFLOW_DATABASE_URL` | No | Falls back to a local SQLite file — **not suitable to leave unset in any shared/production environment**, since the file lives on local disk |

Both are read via `python-dotenv`'s `load_dotenv()`, which reads a `.env` file in the working
directory at process start. In a real deployment, set these as actual environment variables
(not a committed `.env` file) through whatever secret mechanism the hosting platform provides.

**No auth.** `submitted_by` and `reviewed_by` are free-text strings supplied by the caller —
anyone who can reach the API can submit or approve/reject as anyone. This is explicitly called
out as a PoC gap in `docs/ARCHITECTURE.md`; putting this behind an authenticating gateway/proxy
(or adding real auth) is a prerequisite for anything beyond internal/trusted use.

**External dependency.** `/reports/insights` calls out to the Anthropic API over the network.
This is the only outbound call the service makes today (the FX lookup that `httpx` is listed in
the stack for is not yet implemented — see above). Outbound network access to the Anthropic API
needs to be allowed from wherever this is deployed if that endpoint is to work.

**No test suite yet.** `python -m pytest -q` is the intended test command (per `CLAUDE.md`) but
no tests currently exist in the repo. Don't assume CI coverage exists for any of the above.

**Ports.** Uvicorn defaults to `8000`. The bundled Streamlit UI defaults to calling
`http://127.0.0.1:8003` via `API_BASE` — these need to agree if the UI is deployed alongside the
API (see `README.md` for the exact commands).
