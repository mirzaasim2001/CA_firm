"""Excel workbook generation.

Turns extracted data into the spreadsheets a CA practice actually works in.
Everything here is deterministic - no model involved - because the model's job
finished when the data was extracted.

Design decisions that matter to a practitioner:

- **Totals are live formulas, not baked values.** A CA will add or delete rows;
  a hard-coded total would silently go stale and be wrong in a working paper.
- **Amounts use the Indian digit grouping** (##,##,##0.00 - lakhs/crores), not
  the Western thousands grouping, so figures read correctly at a glance.
- **Low-confidence and repaired cells are highlighted**, so the rows needing a
  human eye are visible without reading a separate report.
- **A Summary sheet leads**, carrying the balance check and any extraction
  warning, so the person opening the file sees the caveats before the numbers.
"""

from __future__ import annotations

import io
from datetime import date, datetime
from typing import Any, Iterable, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

# Indian grouping: 12,34,567.89 rather than 1,234,567.89.
MONEY_FORMAT = "#,##,##0.00"
DATE_FORMAT = "DD-MM-YYYY"

HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(bold=True, size=13)
WARN_FILL = PatternFill("solid", fgColor="FEF3C7")
BAD_FILL = PatternFill("solid", fgColor="FEE2E2")
OK_FONT = Font(color="047857", bold=True)
BAD_FONT = Font(color="B91C1C", bold=True)
MUTED = Font(color="6B7280", size=9)

THIN = Side(style="thin", color="D1D5DB")
CELL_BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


class Column:
    """One output column: header text, the key to read, and how to format it."""

    def __init__(
        self,
        header: str,
        key: str,
        *,
        kind: str = "text",
        width: int | None = None,
        total: bool = False,
    ):
        self.header = header
        self.key = key
        self.kind = kind  # text | money | date | number
        self.width = width
        self.total = total  # include a SUM() in the totals row


def _fmt_for(kind: str) -> str | None:
    if kind == "money":
        return MONEY_FORMAT
    if kind == "date":
        return DATE_FORMAT
    if kind == "number":
        return "0"
    return None


def _coerce(value: Any, kind: str) -> Any:
    """Write real typed values, never strings that look like numbers.

    A number stored as text can't be summed, filtered or charted - the single
    most common complaint about machine-generated spreadsheets.
    """
    if value is None or value == "":
        return None
    if kind == "money" or kind == "number":
        try:
            return float(value)
        except (TypeError, ValueError):
            return value
    if kind == "date":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
        except ValueError:
            return value
    return str(value)


def write_table(
    ws: Worksheet,
    columns: Sequence[Column],
    rows: Iterable[dict],
    *,
    start_row: int = 1,
    highlight: str | None = None,
    totals: bool = True,
) -> int:
    """Write a formatted table. Returns the row index after the table.

    `highlight` names a boolean-ish key on each row; truthy means the row gets a
    warning fill (used for low-confidence extractions).
    """
    header_row = start_row
    for c, col in enumerate(columns, start=1):
        cell = ws.cell(row=header_row, column=c, value=col.header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = col.width or max(
            12, min(40, len(col.header) + 4)
        )

    r = header_row
    count = 0
    for item in rows:
        r += 1
        count += 1
        flag = bool(item.get(highlight)) if highlight else False
        for c, col in enumerate(columns, start=1):
            cell = ws.cell(row=r, column=c, value=_coerce(item.get(col.key), col.kind))
            fmt = _fmt_for(col.kind)
            if fmt:
                cell.number_format = fmt
            cell.border = CELL_BORDER
            if flag:
                cell.fill = WARN_FILL

    if totals and count:
        r += 1
        ws.cell(row=r, column=1, value="TOTAL").font = Font(bold=True)
        for c, col in enumerate(columns, start=1):
            cell = ws.cell(row=r, column=c)
            cell.font = Font(bold=True)
            cell.border = CELL_BORDER
            if col.total:
                letter = get_column_letter(c)
                # Live formula so the total stays correct if rows are edited.
                cell.value = f"=SUM({letter}{header_row + 1}:{letter}{header_row + count})"
                cell.number_format = MONEY_FORMAT

    # Freeze the header so long registers stay readable while scrolling.
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    if count:
        ws.auto_filter.ref = (
            f"A{header_row}:{get_column_letter(len(columns))}{header_row + count}"
        )
    return r + 1


def write_summary(ws: Worksheet, title: str, pairs: Sequence[tuple[str, Any]]) -> None:
    """Key/value summary block - the first thing the reader sees."""
    ws.cell(row=1, column=1, value=title).font = TITLE_FONT
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 60

    r = 3
    for label, value in pairs:
        ws.cell(row=r, column=1, value=label).font = Font(bold=True, size=10)
        cell = ws.cell(row=r, column=2)
        if isinstance(value, tuple):
            # (text, status) - status drives the colour.
            text, status = value
            cell.value = text
            if status == "ok":
                cell.font = OK_FONT
            elif status == "bad":
                cell.font = BAD_FONT
                cell.fill = BAD_FILL
            elif status == "warn":
                cell.fill = WARN_FILL
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            cell.value = float(value)
            cell.number_format = MONEY_FORMAT
        else:
            cell.value = value
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        r += 1

    r += 1
    ws.cell(
        row=r,
        column=1,
        value=(
            f"Generated {datetime.now():%d-%m-%Y %H:%M} by CA Workbench. "
            "Machine-extracted - verify against source documents before filing."
        ),
    ).font = MUTED


def to_bytes(wb: Workbook) -> bytes:
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def new_workbook() -> Workbook:
    wb = Workbook()
    # Drop the default sheet; callers create named ones.
    wb.remove(wb.active)
    return wb


# ------------------------------------------------------- bank statement


BANK_COLUMNS = [
    Column("Date", "txn_date", kind="date", width=12),
    Column("Narration", "description", width=48),
    Column("Reference", "reference_no", width=18),
    Column("Counterparty", "counterparty", width=24),
    Column("Category", "category", width=16),
    Column("Debit", "debit", kind="money", width=14, total=True),
    Column("Credit", "credit", kind="money", width=14, total=True),
    Column("Balance", "balance", kind="money", width=16),
]


def bank_statement_workbook(statement: dict, transactions: list[dict]) -> bytes:
    """Cashbook-style workbook for one parsed bank statement."""
    wb = new_workbook()

    debits = sum(t.get("debit") or 0 for t in transactions)
    credits = sum(t.get("credit") or 0 for t in transactions)

    check = statement.get("balance_check_ok")
    if check is True:
        check_value = ("Rows foot to the stated closing balance.", "ok")
    elif check is False:
        check_value = (statement.get("error") or "Rows do not foot.", "bad")
    else:
        check_value = (statement.get("error") or "Not verifiable.", "warn")

    pairs: list[tuple[str, Any]] = [
        ("Bank", statement.get("bank_name") or "Not identified"),
        ("Account", statement.get("account_masked") or "-"),
        ("Period", _period(statement)),
        ("Opening balance", statement.get("opening_balance")),
        ("Closing balance", statement.get("closing_balance")),
        ("Total debits", debits),
        ("Total credits", credits),
        ("Transactions", len(transactions)),
        ("Balance check", check_value),
    ]
    if statement.get("used_ocr"):
        pairs.append(
            ("Source", ("Read by OCR from a scan - verify amounts.", "warn"))
        )
    if statement.get("extraction_note"):
        pairs.append(("Extraction warning", (statement["extraction_note"], "bad")))

    write_summary(wb.create_sheet("Summary"), "Bank Statement", pairs)

    ws = wb.create_sheet("Transactions")
    rows = [dict(t, _flag=(t.get("confidence") or 1) < 0.8) for t in transactions]
    write_table(ws, BANK_COLUMNS, rows, highlight="_flag")
    return to_bytes(wb)


def _period(statement: dict) -> str:
    start, end = statement.get("period_from"), statement.get("period_to")
    if not start and not end:
        return "-"
    return f"{start or '?'} to {end or '?'}"


# ------------------------------------------------------- reconciliation


RECON_COLUMNS = [
    Column("Outcome", "outcome", width=18),
    Column("Supplier GSTIN", "gstin", width=20),
    Column("Invoice no", "invoice_no", width=20),
    Column("Invoice date", "invoice_date", kind="date", width=13),
    Column("2B taxable", "source_taxable", kind="money", width=15, total=True),
    Column("Books taxable", "target_taxable", kind="money", width=15, total=True),
    Column("Difference", "difference", kind="money", width=14, total=True),
    Column("2B tax", "source_tax", kind="money", width=13, total=True),
    Column("Books tax", "target_tax", kind="money", width=13, total=True),
    Column("Likely reason", "likely_reason", width=60),
]


def reconciliation_workbook(run: dict, items: list[dict]) -> bytes:
    """Working-paper workbook for a GST reconciliation run.

    Discrepancies come first and get their own sheet - that is the actionable
    output. Matched rows are kept on a separate sheet as evidence that the
    match was performed, without cluttering the follow-up list.
    """
    wb = new_workbook()
    summary = run.get("summary") or {}
    counts = summary.get("counts") or {}

    pairs: list[tuple[str, Any]] = [
        ("Reconciliation", run.get("kind", "").replace("_", " ")),
        ("Period", run.get("period_key") or "-"),
        ("Rows in GSTR-2B", summary.get("source_rows")),
        ("Rows in books", summary.get("target_rows")),
    ]
    for outcome in (
        "matched", "probable_match", "mismatch",
        "missing_in_target", "missing_in_source",
    ):
        if outcome in counts:
            label = outcome.replace("_", " ").capitalize()
            status = "ok" if outcome == "matched" else "warn"
            pairs.append((label, (str(counts[outcome]), status)))

    at_risk = summary.get("tax_at_risk")
    if at_risk is not None:
        pairs.append(
            ("Tax at risk", (f"{at_risk:,.2f}", "bad" if at_risk else "ok"))
        )

    write_summary(wb.create_sheet("Summary"), "GST Reconciliation", pairs)

    flat = [_flatten_recon(i) for i in items]
    discrepancies = [r for r in flat if r["outcome"] != "matched"]
    matched = [r for r in flat if r["outcome"] == "matched"]

    write_table(
        wb.create_sheet("Discrepancies"), RECON_COLUMNS, discrepancies,
        highlight="_flag",
    )
    write_table(wb.create_sheet("Matched"), RECON_COLUMNS, matched, totals=True)
    return to_bytes(wb)


def _flatten_recon(item: dict) -> dict:
    """Flatten a recon item's nested source/target rows into spreadsheet columns."""
    src = item.get("source_row") or {}
    tgt = item.get("target_row") or {}
    diffs = item.get("field_diffs") or {}

    taxable_diff = diffs.get("taxable_value") or {}
    return {
        "outcome": (item.get("outcome") or "").replace("_", " "),
        "gstin": src.get("gstin") or tgt.get("gstin"),
        "invoice_no": src.get("invoice_no") or tgt.get("invoice_no"),
        "invoice_date": src.get("invoice_date") or tgt.get("invoice_date"),
        "source_taxable": src.get("taxable_value"),
        "target_taxable": tgt.get("taxable_value"),
        "difference": taxable_diff.get("difference"),
        "source_tax": src.get("total_tax"),
        "target_tax": tgt.get("total_tax"),
        "likely_reason": item.get("likely_reason"),
        "_flag": item.get("outcome") in ("mismatch", "probable_match"),
    }


# ------------------------------------------------- purchase/sales register


REGISTER_COLUMNS = [
    Column("Source file", "source_file", width=28),
    Column("Party name", "party_name", width=30),
    Column("GSTIN", "gstin", width=20),
    Column("State", "state", width=18),
    Column("Invoice no", "invoice_no", width=20),
    Column("Invoice date", "invoice_date", kind="date", width=13),
    Column("Taxable value", "taxable_value", kind="money", width=15, total=True),
    Column("CGST", "cgst", kind="money", width=13, total=True),
    Column("SGST", "sgst", kind="money", width=13, total=True),
    Column("IGST", "igst", kind="money", width=13, total=True),
    Column("Cess", "cess", kind="money", width=12, total=True),
    Column("Total tax", "total_tax", kind="money", width=14, total=True),
    Column("Invoice total", "total_value", kind="money", width=15, total=True),
    Column("Place of supply", "place_of_supply", width=18),
    Column("HSN/SAC", "hsn_sac", width=14),
    Column("Reverse charge", "reverse_charge", width=14),
    Column("Issues", "issues", width=60),
]


def register_workbook(
    rows: list[dict], summary: dict, *, kind: str = "purchase", client: str | None = None
) -> bytes:
    """Purchase or sales register from a batch of extracted invoices.

    Three sheets by design. "Register" is the full list a CA pastes into their
    working file. "Needs review" repeats only the rows that failed validation,
    because that is the actual to-do list. "Summary" carries the totals that
    have to agree to GSTR-3B.
    """
    wb = new_workbook()
    label = "Purchase" if kind == "purchase" else "Sales"

    flagged = [r for r in rows if r.get("issues")]
    pairs: list[tuple[str, Any]] = [
        ("Client", client or "-"),
        ("Register type", f"{label} register"),
        ("Invoices extracted", summary.get("invoices")),
        (
            "Clean",
            (f"{summary.get('clean', 0)}", "ok"),
        ),
        (
            "Needing review",
            (
                f"{summary.get('with_issues', 0)}",
                "bad" if summary.get("with_issues") else "ok",
            ),
        ),
        ("Total taxable value", summary.get("taxable_value")),
        ("CGST", summary.get("cgst")),
        ("SGST", summary.get("sgst")),
        ("IGST", summary.get("igst")),
        ("Cess", summary.get("cess")),
        ("Total tax", summary.get("total_tax")),
        ("Total invoice value", summary.get("total_value")),
    ]
    if summary.get("with_issues"):
        pairs.append(
            (
                "Action",
                (
                    "Rows on the 'Needs review' sheet failed a validation check. "
                    "Verify each against the original invoice before claiming ITC.",
                    "warn",
                ),
            )
        )

    write_summary(wb.create_sheet("Summary"), f"{label} Register", pairs)
    write_table(wb.create_sheet("Register"), REGISTER_COLUMNS, rows, highlight="_flag")
    write_table(
        wb.create_sheet("Needs review"), REGISTER_COLUMNS, flagged, highlight="_flag"
    )
    return to_bytes(wb)
