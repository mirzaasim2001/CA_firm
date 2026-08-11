# How everything works, and how to use it

Written for the person operating this, not for a developer. Every number and
behaviour below was observed on the running system, not assumed.

---

## The mental model

Three moving parts:

```
Browser (localhost:3000)  →  API (localhost:8000)  →  Postgres  (your data)
                                    ↓
                             Ollama (local AI model)  +  Tesseract (OCR)
```

- **The API is the actual product.** All the logic lives there. The web page is
  just a window onto it and can be replaced entirely.
- **Postgres** holds your clients, filings, parsed statements, and knowledge base.
- **Ollama** runs an open-source AI model *on your machine*. Nothing is sent to
  any company. No API key, no per-use cost.
- **Tesseract** reads scanned documents that have no text in them.

The most important design idea: **anything that can be checked by arithmetic is
checked by arithmetic, not by AI.** The AI reads messy documents and writes
explanations. It is never trusted with a number that can be verified.

---

## Starting and stopping

```powershell
cd infra
docker compose up -d          # start
docker compose ps             # check
docker compose logs -f api    # watch what it's doing
docker compose down           # stop (your data is kept)
```

The web page:

```powershell
cd apps\web
npm run dev
```

Then open **http://localhost:3000**. First ever visit asks you to create your
account; after that it's a login screen.

Current login: `ca@practice.in` / `workbench-dev-pass`.

**One-time setup after a fresh install** — download the AI model (~2 GB):

```powershell
docker compose exec ollama ollama pull qwen2.5:3b-instruct
```

---

## Part 1 — Clients and the compliance calendar

This is the part you'll use every day, and it involves no AI at all.

### Adding a client

**Clients → New client.** The tick-boxes are the important bit — they decide
what the system thinks this client owes:

| Setting | What it turns on |
| --- | --- |
| GST registered + scheme | GSTR-1, GSTR-3B, and the QRMP-specific forms |
| State group X or Y | QRMP GSTR-3B is due the 22nd (X) or 24th (Y) |
| Deducts TDS | Monthly deposits, quarterly returns, Form 16/16A |
| Tax audit | Form 3CD — and moves the ITR deadline from 31 Jul to 31 Oct |
| Transfer pricing | Form 3CEB — moves ITR to 30 Nov |
| PF/ESI payroll | Monthly PF/ESI |
| Entity type | Companies get AOC-4/MGT-7/etc; LLPs get Form 8 and Form 11 |

Get these right and everything downstream is right. Get them wrong and the
calendar quietly generates the wrong obligations — this is the one place worth
being careful.

### The calendar

Press **Refresh calendar** on the Today page. It works out every filing every
active client owes for roughly the next 15 months.

On the live system: 3 clients → **166 filings**.

Pressing it again is completely safe. It only adds what's missing — filings
you've marked done, or whose date you changed, are never touched. Re-run it
after adding a client or changing a profile.

### Working the day

- **Today** — what's overdue, what's due this week, what's coming.
- **Calendar** — everything, filterable by client and by category (GST / TDS /
  Income tax / ROC / Payroll), grouped by month.
- **Mark filed** on any row when it's done.

### When the government extends a deadline

This happens several times a year. The system stores **two** dates:

- the **statutory date** — what the law says, never changes
- the **effective date** — what actually applies now

Change the effective date and the row shows "·extended" with the original date
on hover. You keep both facts, which matters if anyone ever asks why something
was filed after the original due date.

> **Treat generated dates as a starting point, not gospel.** They're the
> statutory baseline. Circulars move them, and ROC forms actually depend on your
> AGM date rather than a fixed calendar. Always confirm against the current
> notification.

---

## Part 2 — The five tools

Open **Tools**. Every tool that produces data has a green **Download Excel** button. The header tells you what's running: *"Local model ·
qwen2.5:3b-instruct · OCR ready"*.

### Tool 1 — Documents to Excel register (the biggest time-saver)

**The problem it solves:** a client sends 40 vendor invoices as PDFs, scans and
WhatsApp photos. Someone has to key each one into a purchase register before
GSTR-3B can be filed. That is hours per client per month, and it is where
transcription errors get into the books.

**How to use it:** Tools —> "Documents to Excel register". Pick the client,
choose **Purchase (ITC)** or **Sales (GSTR-1)**, select all the files at once
(up to 40), press **Build register**. When it finishes, press **Download Excel**.

**What you get** — a formatted .xlsx with three sheets:

| Sheet | What's on it |
| --- | --- |
| **Summary** | Totals that must agree to GSTR-3B: taxable value, CGST, SGST, IGST, cess, invoice total |
| **Register** | Every invoice, one row each, ready to paste into your working file |
| **Needs review** | Only the invoices that failed a check — your actual to-do list |

Amounts are real numbers with Indian digit grouping (12,34,567.89), totals are
**live SUM formulas** so they stay correct if you add or delete rows, and the
header row is frozen with filters on.

**The checks that make it trustworthy.** Every invoice is validated by
arithmetic, not by the AI:

- **GSTIN check digit.** The 15th character of a GSTIN is a checksum over the
  first 14. A typo or a misread fails it — caught here rather than by the GST
  portal rejecting your return.
- **Does the invoice foot?** taxable value + all taxes must equal the invoice
  total. This catches the most common real error: a tax-inclusive figure
  recorded as the taxable value.
- **Is the tax split consistent?** CGST+SGST for intra-state, IGST for
  inter-state, never both. CGST and SGST must be equal halves.
- **Place of supply vs supplier state.** A Maharashtra supplier charging
  CGST/SGST on a Karnataka supply should have charged IGST — an ITC problem.
- **Missing GSTIN, invoice number or date** — all block an ITC claim.

Anything that fails lands on the "Needs review" sheet with the reason spelled
out. These catch *the supplier's* errors as well as the AI's — both are things
you need to know before claiming input credit.

**Everything else exports too.** The bank statement parser and the GST
reconciliation each have a green **Excel** button on their results.

### Tool 2 — GST reconciliation (needs no AI at all)

**What it does:** compares GSTR-2B against your purchase register and tells you
exactly what doesn't line up.

**How to use it:** pick a client, paste two JSON arrays (2B on the left, purchase
register on the right), press Reconcile. Sample data is pre-filled so you can
see it work immediately.

**Why you can trust it:** the matching is pure arithmetic and text-matching — no
AI decides whether two invoices match. It runs three passes:

1. **Exact** — same supplier GSTIN and same invoice number.
2. **Probable** — GSTIN, amount and date all agree but the invoice number
   differs. Flagged separately for you to confirm; never silently treated as
   matched.
3. **Unmatched** — what's left, split into "missing in 2B" and "missing in your
   books".

It handles the real-world messiness: `INV/2026-27/001`, `inv-2026-27-001` and
`INV 2026 27 001` all match. Amounts agree within ₹1 or 0.5%, so rounding
differences don't get flagged. Column headings can be capitalised or spaced any
way — it finds them.

**Observed on the live system**, from 4 invoices each side:

```
matched            2
mismatch           1
missing_in_source  1
missing_in_target  1
tax_at_risk        ₹11,160
```

And on the mismatch it said, with no AI involved:

> *Target value is 18% higher — the purchase register likely records the invoice
> inclusive of GST while GSTR-2B shows the taxable value.*

**`tax_at_risk`** is the number to look at: the tax sitting in rows that don't
cleanly match — the ITC actually worth chasing.

The AI only writes plain-English reasons for the discrepancies the engine has
already found and measured. If the AI is off, you still get the full
reconciliation.

### Tool 3 — Bank statement parser

**What it does:** turns any bank's statement — PDF, CSV, Excel, **a scan, or a
photo from your phone** — into clean transaction rows.

**How to use it:** pick a client, choose the file, press Parse.

**How it works, in order:**

1. Read the text inside the file (exact, instant, free).
2. If there's no text — it's a scan — **OCR the pages**.
3. The AI maps whatever layout that bank uses onto standard columns.
4. **Arithmetic check:** opening balance + credits − debits must equal the stated
   closing balance.
5. **Direction repair:** if an amount is in the wrong column, the running balance
   is used to move it to the right one.

Steps 4 and 5 are what make this safe, and they earned their keep in testing.

**Observed on the live system**, parsing a *scanned* PDF with the local 3B model:

```
used_ocr : True
rows     : 8   (expected 8)
opening  : 125,000.00      closing : 125,806.00
debits   : 117,236.00      (expected 117,236.00)
credits  : 118,042.00      (expected 118,042.00)
foots    : True
note     : 3 row(s) had their debit/credit direction corrected from the
           running balance column.
```

Perfectly correct — *after* the repair. On the first attempt the small model put
**every** amount in the debit column. The balance check caught it (`foots:
False`, held for review), and the balance-based repair then fixed it exactly.

**What to look at in the result:**

- **"Rows foot to the stated closing balance"** in green — the arithmetic agrees;
  this is your assurance.
- **"Held for review"** in amber — the rows don't add up. Something was missed or
  misread. Do not use these numbers without checking.
- **"read by OCR — check figures"** — it came from a scan. OCR confuses `0`/`O`
  and `1`/`l`; give the amounts a look.
- **Amber-highlighted rows** — the model was unsure. Check these first.

Account numbers are always masked to the last four digits before anything is
stored.

**Limits:** ~25 MB per file, up to 30 pages OCR'd. Old `.xls` isn't supported —
re-save as `.xlsx`.

### Tool 4 — Knowledge assistant

**What it does:** answers questions from *your own* SOPs and reference material,
with citations.

**How to use it:** you must add material first — nothing is pre-loaded. It only
answers from what you give it.

```powershell
curl -X POST http://localhost:8000/tools/knowledge `
  -H "Content-Type: application/json" `
  -d '{\"title\":\"SOP: TDS filing\",\"source\":\"sop\",\"body\":\"...your procedure...\"}'
```

Then ask via **POST /tools/ask**.

**Observed on the live system**, after indexing two SOPs:

> **Q:** When is the Q4 TDS return due and what is the penalty for filing late?
> **A:** The quarterly TDS return for Q4 … is due by 31 May. *[SOP: TDS deposit
> and return filing]* … interest at 1.5 percent per month under section 201(1A).

Correct date, correctly cited. **But it also said Q4 "includes April, May, June,
July"**, which is wrong — Q4 is January to March. That's the small local model
reasoning badly, and it's exactly why this tool cites its sources: you can check.

**The safety behaviour that matters:** if nothing in your material covers the
question, it says so and stops. It will not guess at a deadline from general
knowledge. A confidently wrong answer about a statutory date is worse than no
answer.

### Tool 5 — Working-paper review

**What it does:** a first-pass mechanical check before a senior spends time on
judgement. Casting errors, schedules that don't agree to the trial balance,
missing sign-offs, stale dates.

**How to use it:** POST the working paper's text to
`/tools/working-paper-review`, optionally with engagement context.

**Observed on the live system**, on a receivables ageing paper with four planted
errors:

```
[high  ] casting        Total (1,500,000) does not match the trial balance
                        (1,412,000). The difference is 88,000.
[medium] documentation  Prepared by / Reviewed by sections are blank.
```

It found **2 of the 4**. It missed a cross-casting error (the columns add to
1,400,000, not the stated 1,500,000) and a stale comparative date (31-03-2025
where it should be 31-03-2026).

**So: treat this as a helper that catches some obvious things, not a review.** It
flags, it never concludes, and it does not replace anyone's eyes.

---

## Part 3 — The AI: local vs Claude

Right now you're running **qwen2.5:3b-instruct** locally.

|  | Local (Ollama) — current | Claude |
| --- | --- | --- |
| Cost | Free | Paid per use |
| Client data | Never leaves your machine | Sent to Anthropic |
| Internet | Not needed | Required |
| Speed | 3–4 min per statement (CPU) | Seconds |
| Accuracy | Makes real mistakes | Substantially better |

**For a CA practice the privacy column may matter more than the accuracy
column.** Client bank statements and financials never leaving your machine is a
genuine advantage, and it's why the system defaults to local.

**Honest assessment of the 3B model, from these tests:**

- Bank statements: extracts rows, dates and balances reliably; frequently gets
  debit/credit direction wrong. **The arithmetic guards catch and fix this.**
- Reconciliation explanations: sensible and useful.
- Knowledge answers: correct facts, cited — but sloppy reasoning around them.
- Working papers: finds the obvious, misses the subtle.

**To switch to Claude**, in `infra/.env`:

```
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

then `docker compose up -d api`. Nothing else changes.

**If it's too slow or your machine struggles**, use a smaller model:

```powershell
docker compose exec ollama ollama pull qwen2.5:1.5b-instruct
# then set OLLAMA_MODEL=qwen2.5:1.5b-instruct in infra/.env and restart the api
```

Current memory use: Ollama 1.3 GB, Postgres 43 MB, API 103 MB — comfortable on
your 8 GB.

---

## Part 4 — When something looks wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| Tools page says "no model" | Model not downloaded | `docker compose exec ollama ollama pull qwen2.5:3b-instruct` |
| Parsing takes minutes | Normal — 3B model on CPU | Be patient, or switch to Claude |
| "Held for review" on a statement | Rows don't add up | Check against the original; don't use the numbers yet |
| Assistant says it has nothing | Nothing indexed matches | Add the SOP covering it |
| Calendar is empty | Never generated | Press **Refresh calendar** on Today |
| Wrong filings for a client | Profile tick-boxes wrong | Fix the client, then refresh the calendar |
| Web page won't load | Port 3000 held by an old server | Kill it, `npm run dev` again |

Check overall health any time:

```powershell
curl http://localhost:8000/health
```

Everything the API can do is browsable and testable at
**http://localhost:8000/docs**.

---

## What this system does not do

- **No OCR of handwriting.** Printed scans only.
- **No automatic reminders.** It knows what's overdue; it won't email you.
- **No filing.** It tracks and prepares; it does not submit anything anywhere.
- **No GST portal connection.** You export 2B yourself.
- **No Tally integration** yet — the reconciliation engine handles the data, but
  you feed it.
- **One user.** No staff logins or permissions.
