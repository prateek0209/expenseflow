# ExpenseFlow

A small expense submission and approval API. This is a proof of concept, not a production
service — there is no auth layer, and `submitted_by` / `reviewed_by` are plain caller-supplied
strings.

The one user journey it supports: submit an expense, have it normalised to a base currency
(INR), then approve or reject it.

An optional Streamlit UI (`ui/app.py`) is included as a thin client over the API.

## Stack

- Python 3.12, FastAPI, served by Uvicorn
- SQLAlchemy ORM on SQLite (`expenseflow.db`)
- pydantic v2 for request/response models
- python-dotenv for environment configuration
- [Anthropic Messages API](https://docs.claude.com) (`anthropic` SDK) for the `/reports/insights` endpoint
- Streamlit + httpx for the optional local UI

Money is always stored as integer minor units (e.g. paise), never as a float.

## Project layout

```
app/
  main.py      FastAPI app instance, lifespan hook that creates tables on startup
  db.py        SQLAlchemy engine, session factory, declarative Base, get_db dependency
  models.py    Expense ORM model
  schemas.py   pydantic request/response models
  routes.py    All API endpoints
  insights.py  Calls the Anthropic API to summarise expenses for /reports/insights
ui/
  app.py       Streamlit client for the API (submit, list, approve/reject, insights)
docs/
  ARCHITECTURE.md   Schema, endpoint, and design-decision notes
expenseflow.db       SQLite database file (created automatically on first run)
```

## Setup on Windows

These steps assume PowerShell and a Python 3.12 install already on `PATH`.

1. Create and activate a virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

   If activation is blocked by execution policy, run this once in an elevated PowerShell:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
   ```

2. Install dependencies:

   ```powershell
   pip install fastapi uvicorn[standard] sqlalchemy pydantic python-dotenv anthropic httpx streamlit
   ```

   There is no committed `requirements.txt` yet — do not add one (or any other new
   dependency) without confirming with the project owner first, per `CLAUDE.md`.

## Configure `.env`

The app loads environment variables from a `.env` file in the project root via
`python-dotenv`. Create one with:

```
ANTHROPIC_API_KEY=sk-ant-...
```

| Variable | Required | Used by | Purpose |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | Yes, for `/reports/insights` | `app/insights.py` | Auth for the Anthropic Messages API call that generates spending insights. If missing or invalid, the endpoint logs the error and returns a fallback message instead of failing. |
| `EXPENSEFLOW_DATABASE_URL` | No | `app/db.py` | SQLAlchemy database URL. Defaults to `sqlite:///./expenseflow.db` if unset. |
| `API_BASE` | No | `ui/app.py` | Base URL the Streamlit UI calls. Defaults to `http://127.0.0.1:8003`. |

Never commit `.env` or hardcode secrets in source — read them from the environment only.

## Run the server

```powershell
python -m uvicorn app.main:app --reload
```

By default this serves on `http://127.0.0.1:8000`. Database tables are created automatically
on startup if they don't already exist.

The bundled Streamlit UI defaults to calling `http://127.0.0.1:8003`, so either start the API
on that port or point the UI at yours:

```powershell
python -m uvicorn app.main:app --reload --port 8003
# in a second terminal
$env:API_BASE = "http://127.0.0.1:8000"   # only if the API isn't on 8003
streamlit run ui/app.py
```

## Run the tests

```powershell
python -m pytest -q
```

No test suite exists in this repo yet — this is the command to use once tests are added.

## Endpoint reference

All amounts are integers in minor units (e.g. paise). `original_currency` must be a 3-letter
alphabetic code (normalised to uppercase). Expense status is one of `PENDING`, `APPROVED`,
`REJECTED`.

### `POST /expenses`

Submit a new expense in its original currency. Stored with `status = PENDING`.

Request body (`ExpenseCreate`):

```json
{
  "description": "string",
  "original_amount_minor": 150000,
  "original_currency": "USD",
  "category": "string",
  "submitted_by": "string"
}
```

- `original_amount_minor` must be greater than 0.
- `original_currency` must be exactly 3 alphabetic characters.

Response: `201` with the full expense object (`ExpenseOut`, see below).

> Note: the FX conversion is currently a placeholder — `base_amount_minor` is set equal to
> `original_amount_minor` with `fx_rate_scaled = 1_000_000` (i.e. a fixed 1:1 rate). There is a
> `TODO` in `app/routes.py` to replace this with a live rate lookup.

### `GET /expenses`

List expenses, optionally filtered.

Query parameters (both optional):
- `status` — one of `PENDING`, `APPROVED`, `REJECTED`
- `category` — exact match on category

Response: `200` with a list of expense objects (`ExpenseOut`).

### `GET /expenses/{expense_id}`

Fetch a single expense by id.

Response: `200` with the expense object, or `404` if no expense with that id exists.

### `POST /expenses/{expense_id}/approve`

Approve a pending expense.

Request body (`ApproveRequest`):

```json
{ "reviewed_by": "string" }
```

Response:
- `200` with the updated expense (`status = APPROVED`, `reviewed_by`/`reviewed_at` set)
- `404` if the expense doesn't exist
- `409` if the expense is not currently `PENDING`

The status transition is applied as a single atomic `UPDATE ... WHERE status = 'PENDING'` to
avoid a race between two concurrent approve/reject calls.

### `POST /expenses/{expense_id}/reject`

Reject a pending expense.

Request body (`RejectRequest`):

```json
{ "reviewed_by": "string", "rejection_reason": "string (optional)" }
```

Response:
- `200` with the updated expense (`status = REJECTED`, `reviewed_by`/`reviewed_at`/`rejection_reason` set)
- `404` if the expense doesn't exist
- `409` if the expense is not currently `PENDING`

### `GET /reports/insights`

Summarise all expenses in the database and return three short AI-generated spending insights.

Response: `200` with:

```json
{ "insight": "string" }
```

If the Anthropic API call fails for any reason (missing/invalid key, network error, etc.), this
returns a fallback message instead of an error, so a bad key never breaks the endpoint.

### `ExpenseOut` (shape returned by all endpoints above except `/reports/insights`)

```json
{
  "id": 1,
  "description": "string",
  "category": "string",
  "original_amount_minor": 150000,
  "original_currency": "USD",
  "fx_rate_scaled": 1000000,
  "base_amount_minor": 150000,
  "status": "PENDING",
  "submitted_by": "string",
  "created_at": "2026-08-14T00:00:00",
  "reviewed_by": null,
  "reviewed_at": null,
  "rejection_reason": null
}
```

See `docs/ARCHITECTURE.md` for schema details and the reasoning behind these design decisions.
