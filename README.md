# CA Workbench

Practice tooling for an **individual Chartered Accountant** — the heavy-duty
compliance work, not firm/team management.

Two things: a **statutory compliance calendar** that knows what every client owes
and when, and a set of **AI workbenches** for the grind (bank statements, GST
reconciliation, knowledge lookup, working-paper review).

---

## Architecture

```
apps/web (Next.js)  ->  services/api (FastAPI)  ->  Postgres + pgvector
  replaceable skin         the actual product
                                 |
                        Ollama (local LLM) + Tesseract (OCR)
```

The AI runs **locally by default** — an open-source model via Ollama, so no API
key is needed and no client data leaves the machine. Set
`LLM_PROVIDER=anthropic` to use Claude instead; nothing else changes.

**All product logic lives in `services/api`.** The frontend is a thin client that
only calls HTTP — it holds no business rules, no due-date arithmetic, no matching
logic. Hand `apps/web` to a UI team and rebuild it however you like; the API
contract is what matters. `openapi.json` at http://localhost:8000/docs is the
spec they code against.

There is no Frappe/ERPNext, no n8n, and no team/HR/timesheet concept. Those were
deliberately dropped when the product became single-practitioner.

---

## Run it

**New machine? Use [`SETUP.md`](SETUP.md)** - a step-by-step guide that assumes
no prior experience, with a troubleshooting table. The short version is:

```powershell
git clone https://github.com/mirzaasim2001/CA_firm.git
cd CA_firm
.\setup.ps1          # checks prerequisites, generates config, starts everything
cd apps\web
npm run dev
```

Then open http://localhost:3000.

`setup.ps1` exists because the config files hold passwords and so are not stored
in the repo - every machine generates its own. Running it twice is safe.

<details>
<summary>Manual steps, if you prefer to do it by hand</summary>

Needs Docker Desktop running, plus Node 20+ for the frontend.

```powershell
# 1. Secrets
copy infra\.env.example infra\.env    # fill in POSTGRES_PASSWORD and AUTH_SECRET

# 2. API + database
cd infra
docker compose up -d --build

# 3. Frontend
cd ..\apps\web
copy .env.example .env.local
npm install
npm run dev
```

Then open http://localhost:3000 — the first visit asks you to create your
account, and after that it's the login screen.

| Service | URL |
| --- | --- |
| Web UI | http://localhost:3000 |
| API + interactive docs | http://localhost:8000/docs |
| Postgres | `localhost:5433` |

One-time after first start, download the local model (~2 GB):

```powershell
docker compose exec ollama ollama pull qwen2.5:3b-instruct
```

Without any model the calendar, clients and the reconciliation matcher still
work; the rest returns a clear 503.

</details>

**New here? Read [`docs/how-to-use.md`](docs/how-to-use.md)** — a plain-English
walkthrough of every feature with real observed output.

---

## What it does

### Compliance calendar — the core

Set a client's profile (entity type, GST scheme, deducts TDS, tax audit,
payroll) and the engine generates every filing they owe with its statutory due
date. Covers:

- **GST** — GSTR-1, GSTR-3B (monthly and QRMP, including the 22nd/24th state
  stagger), PMT-06, IFF, CMP-08, GSTR-4, GSTR-9, GSTR-9C
- **TDS** — monthly deposit (with the March/30-April exception), quarterly
  24Q/26Q/27Q, Form 16/16A
- **Income tax** — advance tax instalments, tax audit report, Form 3CEB, ITR
  (31 Jul / 31 Oct / 30 Nov by case), belated return
- **ROC** — AOC-4, MGT-7, ADT-1, DPT-3, DIR-3 KYC, LLP Form 8 and Form 11
- **Payroll** — PF/ESI

Generation is idempotent: re-run it as often as you like and filings you've
already marked filed, or whose date you overrode for an extension, are left
alone.

> **Due dates move.** CBIC and CBDT extend deadlines by circular several times a
> year, and ROC forms actually hang off the AGM date rather than a fixed
> calendar. Every filing stores `statutory_due_date` separately from the
> effective `due_date`, so recording an extension never loses what the law
> originally said. Treat generated dates as a baseline to verify, not gospel.

### The five tools

| Tool | Status | Notes |
| --- | --- | --- |
| Documents → Excel register | **Working** | Invoice batch → purchase/sales register .xlsx |
| GST reconciliation | **Working, no model needed** | Matching is fully deterministic |
| Bank statement parser | **Working** | PDF/CSV/XLSX **and scans/photos via OCR** |
| Knowledge assistant | **Working** | Answers from your SOPs, with citations |
| Working-paper review | **Working** | First-pass mechanical error check |

All five were tested end-to-end against the local 3B model. See
[`docs/how-to-use.md`](docs/how-to-use.md) for observed output and an honest
assessment of where the small model falls short.

**Reconciliation deserves a note.** Matching runs in three deterministic passes
(exact → probable → unmatched) with no model involved, because a CA has to defend
these numbers and "the AI decided they matched" is not defensible. Invoice
numbers are normalised (`INV/2026-27/001` matches `inv-2026-27-001`), amounts
compare within a rupee or 0.5%, and common causes are explained by heuristic —
it correctly identifies a purchase register recording tax-inclusive values as an
18% variance without any AI. Claude is used only to explain the mismatches the
engine already found and quantified.

**Bank parsing has two hard guards.** Parsed rows must foot from opening to
closing balance, and debit/credit direction is corrected deterministically from
the running balance column. Both earned their keep: the local model put every
amount in the debit column, the balance check caught it, and the repair fixed it
exactly — a scanned PDF then parsed to the rupee (debits 117,236.00, credits
118,042.00, footing true). Anything that still doesn't reconcile is flagged
`needs_review` rather than presented as clean.

**OCR is built in.** Scanned PDFs and phone photos go through Tesseract when no
text layer is found; the text-layer path is always tried first because it is
exact and free. OCR'd statements are flagged as such, because OCR is lossy.

**Registers are validated, not just extracted.** Every invoice in a batch is
checked by arithmetic: the GSTIN's check digit (verified against the GSTN
algorithm — a property test confirms no single-character typo survives), whether
the invoice foots, whether the tax split is internally consistent, and whether
place of supply agrees with the supplier's state. Failures go on their own
"Needs review" sheet. These catch the *supplier's* errors as much as the
model's.

---

## Layout

```
services/api/            The product
  app/domain/            Compliance calendar engine - pure, no I/O
    periods.py           Indian FY arithmetic (Apr-Mar, quarters, AY)
    compliance.py        Obligation catalogue + due-date rules
  app/ai/                llm (provider switch), ocr, bank_parser, recon,
                         documents (invoices), excel (workbooks), ask,
                         working_paper
  app/routers/           auth, clients, filings, tools, registers
  app/schema.sql         Postgres schema, applied on startup
  tests/                 91 tests; make_fixtures.py builds sample statements
apps/web/                Next.js client - replaceable
infra/                   docker-compose + .env
setup.ps1                One-command setup for a new machine
SETUP.md                 Step-by-step setup guide, no experience assumed
docs/                    Usage guide, API reference, licensing
```

### Tests

```powershell
docker run --rm -v "${PWD}\services\api:/work" -w /work ca-workbench-api `
  sh -c "pip install -q pytest && python -m pytest tests -q"
```

91 tests, all passing (run them with the `ca-workbench-api` image, which has the
dependencies). They cover the rules that are easy to get wrong - FY boundaries,
TDS Q4 falling on 31 May, March TDS getting until 30 April, advance tax falling
*inside* its own FY, QRMP's state stagger - plus the guards that make model
output safe: the bank balance check, the debit/credit direction repair, the
statement chunking, and GSTIN checksum conformance against the official
algorithm.

---

## Licensing

Much simpler than the previous architecture. Everything in this stack is
permissively licensed — FastAPI (MIT), Next.js/React (MIT), Postgres
(PostgreSQL licence), pgvector (PostgreSQL licence), asyncpg (Apache 2.0),
pdfplumber (MIT), openpyxl (MIT), Ollama (MIT), Tesseract (Apache 2.0),
pypdfium2 (Apache 2.0/BSD). Qwen2.5 3B is Apache 2.0 — commercial use allowed.

**No GPL, no AGPL, no source-available restrictions.** Dropping Frappe/ERPNext
(GPLv3) and n8n (Sustainable Use Licence — which forbids hosting as a paid
service) removed every copyleft and commercial-use constraint. You can sell,
host, or ship this without licence obligations on your own code. See
[`docs/licensing.md`](docs/licensing.md).

---

## Known gaps

- **No handwriting OCR.** Printed scans only.
- **A 3B local model makes real mistakes.** The deterministic guards catch the
  arithmetic ones; reasoning errors (e.g. mis-stating which months a quarter
  covers) get through. Switch to Claude when accuracy matters more than privacy.
- **Local parsing is slow** — 3-4 minutes per statement on CPU.
- **Knowledge retrieval is full-text, not semantic.** Anthropic has no
  embeddings API, so vector search means a second provider. The
  `kb_chunk.embedding` column already exists — switching is an indexing job, not
  a migration.
- **Schema is applied, not migrated.** `apply_schema()` is idempotent and fine at
  this size, but adopt Alembic before there is production data worth losing.
- **Single user.** `client.owner_id` exists as the seam for multi-user, but
  nothing enforces tenancy beyond it.
- **No deadline notifications.** The calendar knows what's overdue; nothing
  emails or messages you yet.
