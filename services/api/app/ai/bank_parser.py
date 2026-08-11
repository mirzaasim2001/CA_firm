"""Bank statement parser: any bank's PDF/CSV/XLS -> one normalised schema.

Split deliberately in two:

  1. Deterministic extraction (pdfplumber / openpyxl / csv) pulls raw text and
     tables out of the file. No model involved.
  2. Claude maps that raw text onto our schema. This is the part worth a model -
     every Indian bank lays its statement out differently, and hand-written
     per-bank parsers rot constantly.

Then a deterministic *check*: the parsed rows must foot from opening to closing
balance. A statement that doesn't reconcile is flagged `needs_review` rather than
being trusted. That check is what makes the output safe to push into books.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import llm, ocr
from .recon import to_date, to_float

log = logging.getLogger(__name__)

MAX_CHARS = 120_000
"""Cap on extracted text sent to the model - a long statement is chunked instead."""

CHUNK_CHARS = 2_000
"""Roughly 15-20 transaction rows worth of text per model call.

Two problems drove this number down. First, sending a whole 100+ transaction
statement as one prompt made a single Ollama request run past 10 minutes and get
killed (observed: a real PDF hit Ollama's own request timeout, 500 after exactly
10m0s). Second - and less obvious - a small model given a 40-row chunk quietly
returns only the first ~15 rows and stops, producing output that looks complete
but silently drops most of the statement (observed: 25 of 70 rows extracted).

Small chunks fix both. `verify_completeness` then catches whatever still slips
through.
"""

MIN_EXTRACTION_RATIO = 0.8
"""Retry a chunk if the model returned fewer than this share of its visible rows."""

MAX_RETRY_DEPTH = 2

DATE_LINE_RE = re.compile(
    r"^\s*\|?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b"
)


def count_probable_rows(text: str) -> int:
    """How many transaction rows a human would see in this text.

    Every bank statement row starts with a date. Counting those gives a
    deterministic expectation to check the model against - the model cannot
    talk us out of a number we derived ourselves. This is what turns silent
    truncation into a detectable, retryable failure.
    """
    return sum(1 for line in text.splitlines() if DATE_LINE_RE.match(line))


@dataclass
class ParsedTransaction:
    row_index: int
    txn_date: date | None
    value_date: date | None
    description: str | None
    reference_no: str | None
    debit: float | None
    credit: float | None
    balance: float | None
    counterparty: str | None = None
    category: str | None = None
    confidence: float = 1.0
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedStatement:
    bank_name: str | None
    account_masked: str | None
    period_from: date | None
    period_to: date | None
    opening_balance: float | None
    closing_balance: float | None
    transactions: list[ParsedTransaction]
    balance_check_ok: bool | None
    balance_check_note: str | None
    used_ocr: bool = False
    extraction_note: str | None = None


# ------------------------------------------------------------- extraction


def extract_text(filename: str, content: bytes) -> tuple[str, bool]:
    """Raw text/table dump from the uploaded file. Format-aware, model-free.

    Returns (text, used_ocr). OCR output is lossy, so callers flag it.
    """
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return _extract_pdf(content)
    if lower.endswith((".xlsx", ".xlsm")):
        return _extract_xlsx(content), False
    if lower.endswith((".csv", ".txt")):
        return _decode(content)[:MAX_CHARS], False
    if lower.endswith(ocr.IMAGE_SUFFIXES):
        ok, reason = ocr.available()
        if not ok:
            raise ValueError(f"Image upload needs OCR, which is unavailable: {reason}")
        return ocr.ocr_image(content)[:MAX_CHARS], True
    if lower.endswith(".xls"):
        raise ValueError(
            "Legacy .xls is not supported. Re-save as .xlsx or export CSV."
        )
    raise ValueError(f"Unsupported file type: {filename}")


def _decode(content: bytes) -> str:
    for encoding in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _extract_pdf(content: bytes) -> tuple[str, bool]:
    """Text layer first (exact and free); OCR only if the PDF is a scan."""
    import pdfplumber

    parts: list[str] = []
    page_count = 0
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        page_count = len(pdf.pages)
        for page_no, page in enumerate(pdf.pages, start=1):
            parts.append(f"\n--- page {page_no} ---")
            # Tables first: bank statements are tabular, and pdfplumber's table
            # extraction preserves column alignment that raw text loses.
            tables = page.extract_tables() or []
            for table in tables:
                for row in table:
                    cells = [(c or "").strip().replace("\n", " ") for c in row]
                    if any(cells):
                        parts.append(" | ".join(cells))
            text = page.extract_text() or ""
            if text and not tables:
                parts.append(text)

    joined = "\n".join(parts)

    if not ocr.looks_scanned(joined, page_count):
        return joined[:MAX_CHARS], False

    ok, reason = ocr.available()
    if not ok:
        raise ValueError(
            f"This PDF has no text layer (it is a scan) and OCR is unavailable: {reason}"
        )

    ocr_text = ocr.ocr_pdf(content)
    if not ocr_text.strip():
        raise ValueError(
            "OCR produced no text. The scan may be too low-resolution or skewed."
        )
    return ocr_text[:MAX_CHARS], True


def _extract_xlsx(content: bytes) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    parts: list[str] = []
    for sheet in wb.worksheets:
        parts.append(f"\n--- sheet: {sheet.title} ---")
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if c is None else str(c).strip() for c in row]
            if any(cells):
                parts.append(" | ".join(cells))
    wb.close()
    return "\n".join(parts)[:MAX_CHARS]


# ------------------------------------------------------------ model pass

SYSTEM = """You extract transactions from Indian bank statements into a fixed \
schema. You will see raw text or table dumps from one statement - HDFC, ICICI, \
SBI, Axis, Kotak, or any other bank, in any layout.

Rules:
- Extract EVERY transaction row. Do not summarise, sample, or truncate.
- Amounts: plain numbers, no currency symbols, commas, or "Cr"/"Dr" suffixes.
- A row is either a debit (money out) or a credit (money in), never both. Put \
the amount in the correct field and leave the other null.
- Indian statements are usually DD/MM/YYYY. Output ISO YYYY-MM-DD.
- Some banks use a single signed "amount" column, or a "Withdrawal"/"Deposit" \
pair, or "Dr/Cr" indicator column. Normalise all of these to debit/credit.
- Mask the account number: keep the last 4 digits only.
- `counterparty` is the other party where it can be read from the narration \
(UPI handles, NEFT beneficiary, cheque payee). Null if unclear.
- `category` is a short bucket you infer: bank_charges, interest, salary, \
transfer, upi, cash, tax_payment, vendor_payment, customer_receipt, other.
- `confidence` 0-1 per row. Below 0.8 for rows you had to guess at - those get \
shown to a human first.
- If opening or closing balance is not stated, use null. Do NOT compute it."""

SCHEMA_HINT = """Return exactly this JSON shape:
{
  "bank_name": "HDFC Bank" | null,
  "account_masked": "XXXX1234" | null,
  "period_from": "YYYY-MM-DD" | null,
  "period_to": "YYYY-MM-DD" | null,
  "opening_balance": 12345.67 | null,
  "closing_balance": 23456.78 | null,
  "transactions": [
    {
      "txn_date": "YYYY-MM-DD",
      "value_date": "YYYY-MM-DD" | null,
      "description": "string",
      "reference_no": "string" | null,
      "debit": 1000.00 | null,
      "credit": null,
      "balance": 5000.00 | null,
      "counterparty": "string" | null,
      "category": "string",
      "confidence": 0.95
    }
  ]
}"""


def split_into_chunks(text: str, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Split extracted statement text into model-sized pieces.

    Splits on page/sheet boundaries first (the "--- page N ---" markers left by
    extract_text), since a page break is always a safe place to cut. A single
    page longer than max_chars - a dense table with no page breaks - is then
    hard-split by line, never mid-line, so a transaction row is never sliced in
    half between two chunks.
    """
    if len(text) <= max_chars:
        return [text]

    pages = re.split(r"(?=\n--- (?:page|sheet)[^\n]*---)", text)
    pages = [p for p in pages if p.strip()]

    chunks: list[str] = []
    current = ""
    for page in pages:
        if len(page) > max_chars:
            # One oversized page on its own - flush what we have, then hard-split
            # this page by line so no row is cut mid-line.
            if current:
                chunks.append(current)
                current = ""
            lines = page.splitlines(keepends=True)
            piece = ""
            for line in lines:
                if len(piece) + len(line) > max_chars and piece:
                    chunks.append(piece)
                    piece = ""
                # A single line longer than max_chars (an unbroken table dump
                # with no row breaks) has no line boundary to respect - fall
                # back to a hard character split rather than leave one
                # oversized chunk.
                if len(line) > max_chars:
                    for i in range(0, len(line), max_chars):
                        chunks.append(line[i : i + max_chars])
                    continue
                piece += line
            if piece:
                current = piece
            continue

        if len(current) + len(page) > max_chars and current:
            chunks.append(current)
            current = page
        else:
            current += page

    if current:
        chunks.append(current)
    return chunks or [text]


async def parse(filename: str, content: bytes) -> ParsedStatement:
    text, used_ocr = extract_text(filename, content)
    system = SYSTEM
    if used_ocr:
        # OCR mangles digits and column alignment; tell the model to expect it
        # rather than silently inventing tidy-looking numbers.
        system += (
            "\n\nThis text came from OCR of a scanned document. Expect broken "
            "column alignment, stray characters, and O/0 and I/1/l confusion in "
            "numbers. Where a value is genuinely unclear, lower `confidence` for "
            "that row rather than guessing at a clean figure."
        )

    chunks = split_into_chunks(text)
    results: list[dict] = []
    for chunk in chunks:
        results.extend(await _parse_chunk(system, chunk))

    if not results:
        raise ValueError("Model did not return a statement object")

    statement = _build(results, used_ocr=used_ocr)

    # Final completeness check across the whole document, so a shortfall the
    # per-chunk retries couldn't recover is still surfaced rather than hidden.
    expected = count_probable_rows(text)
    got = len(statement.transactions)
    if expected and got < expected * MIN_EXTRACTION_RATIO:
        statement.extraction_note = (
            f"Only {got} of about {expected} visible transaction rows were "
            f"extracted. Treat this statement as incomplete and check it against "
            f"the original before using the figures."
        )
    return statement


async def _parse_chunk(
    system: str, chunk: str, depth: int = 0
) -> list[dict]:
    """Parse one chunk, splitting and retrying if the model under-extracts.

    A small model handed too many rows returns a well-formed object containing
    only the first handful - no error, nothing obviously wrong. Comparing
    against the deterministic row count catches that; halving the chunk and
    retrying usually recovers it.
    """
    data = await llm.complete_json(
        system=system,
        prompt=f"{SCHEMA_HINT}\n\nStatement:\n{chunk}",
        max_tokens=16384,
    )
    if not isinstance(data, dict):
        return []

    expected = count_probable_rows(chunk)
    got = len(data.get("transactions") or [])

    if depth >= MAX_RETRY_DEPTH or not expected or got >= expected * MIN_EXTRACTION_RATIO:
        return [data]

    halves = split_into_chunks(chunk, max_chars=max(len(chunk) // 2, 400))
    if len(halves) < 2:
        # Can't subdivide further - keep what we got rather than lose it.
        return [data]

    log.info(
        "Chunk under-extracted (%s of ~%s rows); retrying as %s pieces",
        got, expected, len(halves),
    )
    recovered: list[dict] = []
    for half in halves:
        recovered.extend(await _parse_chunk(system, half, depth + 1))

    # Only prefer the retry if it actually found more.
    if sum(len(r.get("transactions") or []) for r in recovered) > got:
        return recovered
    return [data]


def _build(chunk_results: list[dict], used_ocr: bool = False) -> ParsedStatement:
    transactions: list[ParsedTransaction] = []
    for chunk in chunk_results:
        for row in chunk.get("transactions") or []:
            if not isinstance(row, dict):
                continue
            debit, credit = to_float(row.get("debit")), to_float(row.get("credit"))
            # Guard against the model filling both sides; trust the larger one.
            if debit and credit:
                if debit >= credit:
                    credit = None
                else:
                    debit = None
            transactions.append(
                ParsedTransaction(
                    row_index=len(transactions),
                    txn_date=to_date(row.get("txn_date")),
                    value_date=to_date(row.get("value_date")),
                    description=(row.get("description") or None),
                    reference_no=(row.get("reference_no") or None),
                    debit=debit,
                    credit=credit,
                    balance=to_float(row.get("balance")),
                    counterparty=(row.get("counterparty") or None),
                    category=(row.get("category") or None),
                    confidence=float(row.get("confidence") or 1.0),
                    raw=row,
                )
            )

    # Header fields (bank name, account, dates, opening balance) typically only
    # appear once, on the first chunk. Closing balance is on the last. Take the
    # first non-null value for each rather than assuming a fixed chunk index, in
    # case a bank repeats its header on every page.
    def first_non_null(key: str):
        for chunk in chunk_results:
            if chunk.get(key) not in (None, ""):
                return chunk[key]
        return None

    def last_non_null(key: str):
        for chunk in reversed(chunk_results):
            if chunk.get(key) not in (None, ""):
                return chunk[key]
        return None

    opening = to_float(first_non_null("opening_balance"))
    closing = to_float(last_non_null("closing_balance"))

    repaired = repair_direction_from_balances(opening, transactions)
    ok, note = check_balances(opening, closing, transactions)
    if repaired and note is None:
        note = (
            f"{repaired} row(s) had their debit/credit direction corrected from "
            f"the running balance column."
        )

    return ParsedStatement(
        bank_name=first_non_null("bank_name"),
        account_masked=_mask(first_non_null("account_masked")),
        period_from=to_date(first_non_null("period_from")),
        period_to=to_date(last_non_null("period_to")),
        opening_balance=opening,
        closing_balance=closing,
        transactions=transactions,
        balance_check_ok=ok,
        balance_check_note=note,
        used_ocr=used_ocr,
    )


def _mask(value: Any) -> str | None:
    """Belt and braces - never persist a full account number even if the model
    echoes one back."""
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) <= 4:
        return str(value)
    return f"XXXX{digits[-4:]}"


def repair_direction_from_balances(
    opening: float | None, transactions: list[ParsedTransaction]
) -> int:
    """Fix debit/credit direction using the statement's own running balance.

    Weaker models very reliably extract the *amounts* and the *balance* column
    correctly, then put every amount in one column - usually debit. The running
    balance is unambiguous about direction, so we can repair that
    deterministically.

    This never invents or alters a figure. It only moves an amount we already
    extracted from one column to the other, and only when the amount's magnitude
    already agrees with the balance movement. If they disagree, the row is left
    alone so the balance check still catches a genuine extraction error.

    Returns the number of rows corrected.
    """
    previous = opening
    fixed = 0

    for txn in transactions:
        if txn.balance is None:
            previous = None
            continue
        if previous is None:
            previous = txn.balance
            continue

        delta = round(txn.balance - previous, 2)
        amount = txn.debit if txn.debit is not None else txn.credit
        previous = txn.balance

        # Only correct direction when magnitude already matches; anything else
        # is a real discrepancy and must survive to the balance check.
        if amount is None or delta == 0 or abs(abs(delta) - amount) > 1.0:
            continue

        if delta > 0 and txn.credit is None:
            txn.debit, txn.credit = None, amount
        elif delta < 0 and txn.debit is None:
            txn.debit, txn.credit = amount, None
        else:
            continue

        txn.raw["_repaired"] = "direction inferred from running balance"
        fixed += 1

    return fixed


def check_balances(
    opening: float | None,
    closing: float | None,
    transactions: list[ParsedTransaction],
) -> tuple[bool | None, str | None]:
    """Does opening + credits - debits equal the stated closing balance?

    The single most valuable check in the whole module: it catches dropped rows,
    misread amounts, and debit/credit inversions without a human reading the PDF.
    Returns (None, reason) when the statement didn't state enough to check.
    """
    if opening is None or closing is None:
        return None, "Statement did not state both opening and closing balance."
    if not transactions:
        return None, "No transactions extracted."

    credits = sum(t.credit or 0 for t in transactions)
    debits = sum(t.debit or 0 for t in transactions)
    computed = opening + credits - debits
    delta = round(computed - closing, 2)

    if abs(delta) <= 1.0:
        return True, None
    return False, (
        f"Rows do not foot: opening {opening:,.2f} + credits {credits:,.2f} "
        f"- debits {debits:,.2f} = {computed:,.2f}, but the statement shows "
        f"{closing:,.2f} (out by {delta:,.2f}). Likely a missed or misread row."
    )
