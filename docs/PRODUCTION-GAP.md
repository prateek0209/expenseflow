# ExpenseFlow — Production Readiness Gap Audit

Audited against the current code in `app/` and `ui/` (not `docs/ARCHITECTURE.md`'s aspirational
design — see notes where the two diverge). `CLAUDE.md` scopes this repo as "PoC, not
production"; this document is what closing that gap would take.

Classification: **Blocking** = must be fixed before any real (non-trusted-internal) traffic.
**Deferrable** = should be fixed but won't cause an incident or data-integrity problem if it
ships later. Effort is rough order-of-magnitude for one engineer, assuming no surprises.

---

## 1. Authentication and key rotation

**Gap.** There is no authentication anywhere in the API. `submitted_by` and `reviewed_by`
(`app/schemas.py`) are free-text strings supplied by the caller with no verification — anyone
who can reach the API can submit an expense as anyone, or approve/reject anyone's expense.
There's also no API key or session mechanism guarding the endpoints themselves; every route in
`app/routes.py` is open to any caller who can reach the host. The one credential in the system,
`ANTHROPIC_API_KEY` (`app/insights.py`), has no rotation mechanism — rotating it means editing
`.env`/the process environment and restarting.

**Blocking.** An approval workflow with unverified identity is a broken control, not a
missing feature — anyone can approve their own (or anyone's) expense.

**Effort.** Medium-large (1–3 weeks): add an auth layer (session/JWT or delegate to a gateway),
derive `submitted_by`/`reviewed_by` from the authenticated identity instead of the request body,
add an authorization check that a reviewer isn't approving their own submission (a policy
decision that doesn't exist today), and a key-rotation runbook/mechanism for the Anthropic key
(secrets manager with versioning, at minimum).

---

## 2. Input validation

**Gap.** Partial. `original_amount_minor` is validated `> 0` (`Field(gt=0)`), and
`original_currency` is validated to be a 3-letter alphabetic code and uppercased
(`app/schemas.py`). But `description`, `category`, `submitted_by`, `reviewed_by`, and
`rejection_reason` are unconstrained `str` fields — no length cap, no charset restriction, no
rejection of empty strings. A caller can submit a multi-megabyte `description` or an empty
`category`, and it will be accepted and stored. `original_currency` is checked to be
alphabetic but not checked against an actual ISO-4217 currency list, so `"ZZZ"` passes
validation. There's also no cap on pagination for `GET /expenses` — it returns every row
matching the filter, unbounded.

**Blocking** (partially): unbounded string fields and unbounded list responses are both a
resource-exhaustion vector (a large `description` payload, or a table with a few hundred
thousand rows returned in one response) and should be closed before untrusted traffic hits it.
Currency-code correctness is **deferrable** — it fails safe today (an unrecognized code is
just stored and never matched to a real conversion, since conversion isn't implemented yet
either — see the ADR gap below).

**Effort.** Small (2–4 days): add `max_length` to the free-text fields, reject blank/whitespace
descriptions, add `limit`/`offset` (or cursor) pagination to `GET /expenses` with a sane default
and max, and optionally validate `original_currency` against a real ISO-4217 list.

---

## 3. Rate limiting

**Gap.** None exists. There's no middleware, decorator, or dependency limiting request rate on
any endpoint, and no per-caller identity to key a limit on even if one were added (see gap #1).
`GET /reports/insights` is the most exposed case: every call makes a paid, latency-bearing
external call to the Anthropic API with no debouncing, so a caller hitting it in a loop
directly drives API cost and can exhaust rate limits on the Anthropic side, which would then
surface `_FALLBACK_MESSAGE` to every subsequent user until it clears.

**Blocking** for `/reports/insights` specifically (unbounded cost + third-party rate-limit
exposure). **Deferrable** for the CRUD endpoints (SQLite locally is the more likely bottleneck
than raw request volume for a PoC's expected traffic).

**Effort.** Small-medium (3–5 days): add a rate-limiting dependency/middleware (e.g. `slowapi` or
a gateway-level limit) keyed on caller identity once auth exists; for a quick win, per-IP
limiting on `/reports/insights` under 1 day.

---

## 4. Observability and logging

**Gap.** Almost nothing is instrumented. The only logging in the codebase is two `logger.error`
calls in `app/insights.py` on Anthropic API failure — there's no request logging, no structured
logging, no correlation/request IDs, no metrics (request count, latency, error rate), and no
tracing. Uvicorn's own access log is the only signal an operator has by default, and nothing
identifies which caller made which request (nothing to identify them with — see gap #1). There
is no logging around database errors, constraint-violation exceptions, or the approve/reject
409 path.

**Blocking.** Running this without logging/metrics means an incident is diagnosed by reading
Uvicorn's stdout — not viable once this handles real financial data.

**Effort.** Medium (1–2 weeks): structured logging (e.g. `structlog` or stdlib logging with a
JSON formatter) with request-ID propagation, basic metrics (Prometheus client or equivalent) for
request rate/latency/error-rate and Anthropic-call latency/failure-rate specifically, and
shipping logs somewhere queryable.

---

## 5. Error handling

**Gap.** FastAPI's default exception handling is relied on almost everywhere — there are no
custom exception handlers in `app/main.py`. `create_expense` doesn't catch anything: an
`IntegrityError` from a `CheckConstraint` violation (or a database-connection failure) would
propagate as an unhandled `500` with a default FastAPI error body, not a clean `4xx` with a
useful message. There's no dependency-level catch for a database being unreachable — every
endpoint would fail the same generic way. `insights.py` is the one place with deliberate error
handling (catches `APIError`, falls back to a fixed message) — it's the exception, not the norm.

**Blocking.** Unhandled `IntegrityError`s leaking as bare 500s (with whatever default detail
FastAPI/SQLAlchemy produce) is both a poor caller experience and a potential information
disclosure surface (stack traces, internal error strings).

**Effort.** Small-medium (3–5 days): add a global exception handler for `IntegrityError` (map to
`400`/`409` with a clean message), a handler for unexpected exceptions (log with correlation ID,
return a generic `500` with no internal detail), and confirm `DEBUG`-style tracebacks are never
returned in a non-dev environment.

---

## 6. Database migrations and pooling

**Gap.** No migration tool is set up. `app/db.py`'s `init_db()` calls
`Base.metadata.create_all(bind=engine)` on every startup, which creates missing tables but
**never alters existing ones** — any change to `app/models.py` after a table already exists in a
deployed database (a new column, a changed constraint) has no automated path to reach that
database; it would require a manual `ALTER TABLE` or a full rebuild. There's also no seed/rollback
story. On pooling: `create_engine` (`app/db.py:14`) is called with only
`connect_args={"check_same_thread": False}` — no `pool_size`, `max_overflow`, or `pool_timeout`
tuning, and no pooling story at all for a move off SQLite (SQLite itself is a single-writer
file, so "pooling" here mostly doesn't apply until the backing database changes).

**Blocking.** No migration path means the *next* schema change either requires downtime and a
manual `ALTER TABLE`, or a fresh database — neither is acceptable once there's real data in the
table.

**Effort.** Medium (1 week): introduce Alembic, generate an initial migration matching the
current `Expense` model, wire migration-on-deploy into the startup process (replacing/augmenting
`create_all`), and — if/when moving off SQLite — set explicit pool sizing appropriate to the
target database and expected concurrency.

---

## 7. Secrets management

**Gap.** Secrets are read from a `.env` file via `python-dotenv` (`app/main.py`, `app/db.py`,
`app/insights.py` all call `load_dotenv()`), which is fine for local development but is not a
secrets manager — there's no encryption at rest beyond filesystem permissions, no access
audit trail, no rotation support, and the `.env` file itself is a plaintext file sitting in the
project directory (it must never be committed — confirm it's `.gitignore`d, since no
`.gitignore` currently exists in this repo at all). There's exactly one secret today
(`ANTHROPIC_API_KEY`), which lowers urgency, but the pattern doesn't scale to a second one.

**Blocking** for the deployment environment specifically (a `.env` file should not be how
production reads `ANTHROPIC_API_KEY` — use the platform's secret injection). **Deferrable** for
adding a full secrets-manager integration (Vault, AWS/GCP secrets manager) if the deployment
platform already injects env vars securely, since the app already reads secrets from the
environment and doesn't need code changes either way.

**Effort.** Small (1–2 days) if the platform already provides secret injection as env vars
(no code change needed — just don't ship a `.env` file); medium (3–5 days) if a dedicated
secrets-manager integration with rotation needs to be built. Add a `.gitignore` entry for `.env`
either way — currently missing.

---

## 8. Tests and coverage

**Gap.** There is no test suite. `CLAUDE.md` documents `python -m pytest -q` as the test
command and lists `pytest` as part of the stack, but no test files exist anywhere in the repo,
and `pytest` isn't even installed in the project's virtualenv. Coverage is 0% by definition.
None of the business logic that most needs testing — the approve/reject race-condition handling,
the `CheckConstraint`-backed validation, the insights fallback-on-failure path — has any
automated verification today.

**Blocking.** Shipping an approval workflow that touches money with zero test coverage is not
an acceptable production bar on its own, independent of every other gap in this document.

**Effort.** Medium-large (1–2 weeks for a meaningful baseline): install `pytest` +
`httpx`/FastAPI `TestClient`, cover the five endpoints' happy paths and error paths (404, 409,
validation 422s), the approve/reject atomic-update race explicitly (concurrent requests, only
one should win), and mock the Anthropic client in `insights.py` tests so CI doesn't depend on a
live API key or incur cost. Wire coverage reporting and a minimum threshold into CI.

---

## 9. Deployment and health checks

**Gap.** No health-check endpoint exists — `app/routes.py` has exactly the 5 business endpoints
plus `/reports/insights`; there's no `/health` or `/ready` a load balancer or orchestrator could
poll. There's no Dockerfile, process manager config, or deployment manifest in the repo — running
it is `python -m uvicorn app.main:app --reload`, which is a development invocation
(`--reload` is not meant for production; no worker count, no graceful-shutdown handling
configured). SQLite as the backing store also means this cannot horizontally scale past one
writer process without hitting `database is locked` errors under concurrent writes.

**Blocking.** No health check means no orchestrator (k8s, ECS, etc.) or load balancer can safely
manage restarts/rollouts, and the `--reload` dev server flag must not run in production.

**Effort.** Small-medium (3–5 days): add a `/health` endpoint (checking DB connectivity at
minimum), a production-appropriate process invocation (`uvicorn` without `--reload`, behind
`gunicorn` with `uvicorn.workers.UvicornWorker` or run with multiple Uvicorn workers once the
database supports concurrent writers), a Dockerfile, and a decision on the SQLite-to-Postgres
question before scaling past one process.

---

## 10. Data privacy for expense data

**Gap.** Expense records include `description`, `category`, `submitted_by`, and
`rejection_reason` — free-text fields that can end up containing PII or sensitive business
information (e.g. "flight to client X for [deal name]", an employee's name in `submitted_by`).
This data is: (a) sent to a third-party (Anthropic) in `/reports/insights` — though only
`amount_base_minor`, `category`, and `status` are sent today, not `description` or
`submitted_by` (`app/routes.py`'s `expense_dicts` construction is narrow, which is good — but
this is easy to accidentally widen later without anyone noticing it's a privacy boundary); (b)
stored indefinitely with no retention policy or deletion mechanism — there's no endpoint or job
that purges old expenses; (c) returned in full via `GET /expenses` to any unauthenticated caller
(see gap #1) with no field-level access control, so anyone who can reach the API can read every
employee's full expense history.

**Blocking** the unauthenticated bulk-read (part of gap #1) and the lack of any retention
policy for what may be regulated financial data. **Deferrable**: the current Anthropic payload
is already appropriately minimal, so tightening that further is lower urgency than fixing who
can read the data at all.

**Effort.** Medium (1 week, beyond the auth work already counted in gap #1): define and
implement a retention/deletion policy for expense records, add a test or lint rule that fails if
`expense_dicts` in `app/routes.py` starts including more fields than the insight actually needs
(guarding against silent scope creep in what's sent to Anthropic), and confirm whether expense
data classification requires encryption at rest (SQLite file is currently unencrypted on disk).

---

## Summary

| # | Area | Blocking? | Effort |
|---|---|---|---|
| 1 | Auth & key rotation | Blocking | 1–3 weeks |
| 2 | Input validation | Partially blocking | 2–4 days |
| 3 | Rate limiting | Blocking (insights only) | 3–5 days |
| 4 | Observability & logging | Blocking | 1–2 weeks |
| 5 | Error handling | Blocking | 3–5 days |
| 6 | Migrations & pooling | Blocking | 1 week |
| 7 | Secrets management | Partially blocking | 1–5 days |
| 8 | Tests & coverage | Blocking | 1–2 weeks |
| 9 | Deployment & health checks | Blocking | 3–5 days |
| 10 | Data privacy | Partially blocking | 1 week |

Nearly everything above is blocking in some form — consistent with `CLAUDE.md`'s framing of this
repo as a PoC rather than a partially-hardened service. The fastest path to a defensible
production bar is roughly: auth (#1) → tests (#8) → error handling (#5) + migrations (#6) →
observability (#4) → health checks/deployment (#9) → rate limiting (#3) and remaining validation
(#2) → data privacy/retention (#10) → secrets-manager upgrade (#7) if not already covered by the
hosting platform.
