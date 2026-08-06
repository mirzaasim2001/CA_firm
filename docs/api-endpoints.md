# API reference

The API **is** the product. This document is the orientation; the authoritative,
always-current spec is the generated OpenAPI at **http://localhost:8000/docs**
(raw JSON at `/openapi.json`). A UI team should code against that.

Base URL in development: `http://localhost:8000`.
The web app never calls it directly — it goes through `/api/*` on
`localhost:3000`, which forwards the session cookie. One origin, no CORS in the
browser, no token handling in client components.

---

## Authentication

Session cookie (`ca_session`, HttpOnly) or `Authorization: Bearer <token>`. The
login response returns the token for non-browser clients.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/auth/state` | `{"initialised": bool}` — tells the UI whether to show login or first-run setup |
| `POST` | `/auth/bootstrap` | Create the first user. **409 once one exists** |
| `POST` | `/auth/login` | Sets the session cookie, returns the token |
| `POST` | `/auth/logout` | Clears the cookie |
| `GET` | `/auth/me` | Current user |

Login is constant-time with respect to whether the email exists — a wrong email
and a wrong password are indistinguishable. Passwords are scrypt-hashed
(stdlib, no passlib/bcrypt dependency).

---

## Clients

A client's **compliance profile is what drives calendar generation**. Get these
flags right and the rest follows.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/clients` | List with per-client `overdue` / `due_soon` / `next_due_date` counters |
| `POST` | `/clients` | Create |
| `GET` | `/clients/{id}` | Single client |
| `PUT` | `/clients/{id}` | Update |
| `DELETE` | `/clients/{id}` | **Soft** delete — filing history is evidence and isn't destroyed |
| `GET` | `/clients/{id}/obligations` | Which obligations this profile attracts, dates aside |

Profile fields:

| Field | Effect |
| --- | --- |
| `entity` | `individual`, `huf`, `partnership`, `llp`, `private_limited`, `public_limited`, `trust`, `society`, `aop_boi`. Companies get ROC forms; LLPs get Form 8/11 |
| `gst_registered` + `gst_scheme` | `regular_monthly`, `qrmp`, `composition`, `unregistered` |
| `gst_state_group` | `X` or `Y` — QRMP GSTR-3B is due the 22nd or 24th by state group. Unknown defaults to the later date |
| `deducts_tds` | Monthly deposit, quarterly returns, Form 16/16A |
| `tax_audit` | Form 3CD, and pushes the ITR deadline to 31 Oct |
| `transfer_pricing` | Form 3CEB, and pushes the ITR deadline to 30 Nov |
| `has_payroll` | PF/ESI monthly |

Validation rejects `gst_registered: true` with `gst_scheme: unregistered` and
vice versa (**422**) — a contradictory profile silently generates the wrong
calendar, which is worse than an error.

---

## Filings — the compliance calendar

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/filings/generate` | Materialise the calendar for all active clients |
| `GET` | `/filings` | Query with `client_id`, `status`, `category`, `from_date`, `to_date`, `overdue_only`, `limit` |
| `PATCH` | `/filings/{id}` | Update status, filed date, acknowledgement, notes, or override the due date |
| `GET` | `/dashboard` | Counts + overdue + upcoming in one round trip |
| `GET` | `/obligations` | The full statutory catalogue this system tracks |

### Generation is idempotent

`POST /filings/generate` inserts only `(client, obligation, period)` combinations
that don't already exist. Re-run it freely — filings already marked filed, or
with an overridden due date, are untouched.

```json
{"created": 166, "skipped_existing": 0, "clients": 3,
 "from_date": "2026-08-01", "to_date": "2027-11-04"}
```

Defaults to a rolling ~15-month horizon, which covers the next annual return
without flooding the table.

### Statutory vs effective due date

Every filing carries both:

- `statutory_due_date` — what the law says, from the engine. Never changes.
- `due_date` — what actually applies. `PATCH` this with
  `due_date_override_reason` when CBIC/CBDT extends.

The UI marks a filing "·extended" when they differ. This separation matters:
extensions are common, and you need to know both what was granted and what the
baseline was.

### Coverage

**GST** — GSTR-1 (monthly/QRMP), GSTR-3B (monthly/QRMP with state stagger),
PMT-06, IFF, CMP-08, GSTR-4, GSTR-9, GSTR-9C
**TDS** — deposit (7th, but 30 April for March), returns 24Q/26Q/27Q
(31 Jul / 31 Oct / 31 Jan / **31 May**), Form 16, Form 16A
**Income tax** — advance tax (15 Jun/Sep/Dec/Mar, cumulative 15/45/75/100%),
Form 3CD, Form 3CEB, ITR, belated return
**ROC** — AOC-4, MGT-7, ADT-1, DPT-3, DIR-3 KYC, LLP Form 8, LLP Form 11
**Payroll** — PF/ESI

> Due dates shift by circular several times a year, and ROC forms actually hang
> off the AGM date rather than a fixed calendar (the engine assumes an AGM on its
> own 30 Sep deadline). Verify against the current notification.

---

## Tools

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/tools/status` | Which tools are usable right now — the UI greys out the rest |
| `POST` | `/tools/reconcile` | Run a reconciliation |
| `GET` | `/tools/reconcile/{id}` | Fetch a run with its items |
| `POST` | `/tools/bank-statements` | Upload and parse (multipart: `client_id`, `file`) |
| `GET` | `/tools/bank-statements` | List parsed statements |
| `GET` | `/tools/bank-statements/{id}` | One statement with transactions |
| `POST` | `/tools/ask` | Ask the knowledge assistant |
| `POST` | `/tools/knowledge` | Index an SOP or reference document |
| `GET` | `/tools/knowledge` | List indexed documents |
| `POST` | `/tools/working-paper-review` | First-pass working-paper review |

Anything needing a model returns **503** with a clear, actionable message when
none is available (for Ollama: which model to pull), rather than failing
obscurely. `GET /tools/status` reports the active provider, model, and whether
OCR is usable.

### Reconciliation

**Works without an API key** — the matching is deterministic. Three passes,
strictest first:

1. **Exact** — same supplier GSTIN + same normalised invoice number.
2. **Probable** — GSTIN, amount and date agree but the invoice number differs.
   Flagged `probable_match` for human confirmation, never silently treated as
   matched.
3. **Unmatched** — `missing_in_source` / `missing_in_target`.

Invoice numbers normalise to alphanumerics (`INV/2026-27/001` ≡
`inv-2026-27-001` ≡ `INV 2026 27 001`). Amounts match within ₹1 or 0.5%.
Column lookup is case- and punctuation-insensitive, so spreadsheet headers don't
need cleaning first.

Heuristics catch the common causes with no model call — a purchase register
holding tax-inclusive values is correctly reported as *"target value is 18%
higher… likely records the invoice inclusive of GST"*. Claude only explains what
the engine already found and quantified, and an explanation failure never
invalidates the reconciliation.

The summary includes `tax_at_risk` — tax sitting in rows that don't cleanly
match, i.e. the ITC actually worth chasing.

```json
{"kind": "gstr2b_vs_purchase", "client_id": "...", "explain": true,
 "source": [{"gstin": "27AAACS1234K1Z5", "invoice_no": "INV/001",
             "invoice_date": "2026-07-05", "taxable_value": 100000,
             "total_tax": 18000}],
 "target": [...]}
```

### Bank statement parser

PDF/CSV/XLSX **plus scans and photos** → normalised transactions.

Pipeline, in order:

1. **Text layer** via pdfplumber/openpyxl — exact, instant, free. Always tried first.
2. **OCR fallback** (Tesseract via pypdfium2) when a PDF has no usable text
   layer, or the upload is an image. Sets `used_ocr: true`.
3. **Model** maps the bank's layout onto the schema — the part worth a model,
   since hand-written per-bank parsers rot constantly.
4. **Direction repair** — debit/credit direction is recomputed from the running
   balance column. This never invents or alters a figure; it only moves an
   amount already extracted, and only when its magnitude already agrees with the
   balance movement.
5. **Balance check** — opening + credits − debits must equal the stated closing
   balance. Failure means `status: needs_review` with the discrepancy quantified.

Steps 4 and 5 are what make weak-model output safe. Observed with a local 3B
model on a *scanned* PDF: the model initially put every amount in `debit`; the
balance check caught it, the repair corrected 3 rows, and the statement then
footed exactly (debits 117,236.00, credits 118,042.00 — both matching ground
truth).

Rows with `confidence < 0.8` are highlighted. Account numbers are masked to the
last four digits regardless of what the model returns.

Scanned PDFs raise a clear error only when OCR is unavailable. Handwriting is not
supported.

### Knowledge assistant

Retrieval is Postgres full-text search, not vectors (the `kb_chunk.embedding`
column exists for when you add an embedding provider). Question terms are OR'd
into a `tsquery` and ranked — `plainto_tsquery` ANDs every term, which meant a
whole question almost never matched a chunk.

Answers are grounded: **if nothing is retrieved, the model is not asked to
freelance** — the caller gets `grounded: false` and a message saying so. A
confidently wrong answer about a statutory deadline is worse than no answer.

---

## Health

`GET /health` — unauthenticated. Returns database connectivity and whether AI is
enabled.

```json
{"status": "ok", "database": "up", "ai_enabled": false, "environment": "development"}
```
