"""Documents in, Excel out.

The workflow: upload a batch of invoices (PDF, scan, photo, spreadsheet), get
back a purchase or sales register as a formatted .xlsx - with the rows that
failed validation separated onto their own sheet.

Also hosts Excel export for data already in the system (bank statements and
reconciliation runs), since the same "give me a spreadsheet" need applies there.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response

from .. import db, security
from ..ai import documents, excel
from ..config import settings
from ..models import BatchOut, BatchDetail, ExtractedInvoiceOut

log = logging.getLogger(__name__)

router = APIRouter(prefix="/registers", tags=["registers"])

MAX_FILES = 40
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type=XLSX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _safe_name(text: str | None, fallback: str) -> str:
    """Filenames end up in Content-Disposition - keep them boring."""
    import re

    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip())[:60]
    return cleaned.strip("-") or fallback


async def _owned_client(client_id: UUID, user: dict) -> str:
    row = await db.fetchrow(
        "SELECT name, owner_id FROM client WHERE id = $1", client_id
    )
    if row is None or row["owner_id"] != user["id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")
    return row["name"]


# ------------------------------------------------------- batch upload


@router.post("", response_model=BatchDetail)
async def create_batch(
    client_id: UUID = Form(...),
    kind: str = Form("purchase"),
    files: list[UploadFile] = File(...),
    user: dict = security.CurrentUser,
) -> BatchDetail:
    """Extract every invoice in the uploaded files into one register.

    Processed sequentially rather than in parallel: on a local model, parallel
    requests compete for the same weights and make everything slower, not
    faster. One file at a time also means a single bad document can be recorded
    as failed without taking the batch down with it.
    """
    client_name = await _owned_client(client_id, user)
    if kind not in ("purchase", "sales"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "kind must be 'purchase' or 'sales'"
        )
    if not files:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No files uploaded.")
    if len(files) > MAX_FILES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Too many files ({len(files)}). Upload at most {MAX_FILES} at a time.",
        )

    batch_id = await db.fetchval(
        """
        INSERT INTO document_batch (client_id, kind, status)
        VALUES ($1,$2,'running') RETURNING id
        """,
        client_id, kind,
    )

    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[documents.ExtractedInvoice] = []
    row_index = 0

    for upload in files:
        content = await upload.read()
        name = upload.filename or "document"

        if not content:
            extracted.append(_failed(name, "File was empty"))
            continue
        if len(content) > MAX_UPLOAD_BYTES:
            extracted.append(
                _failed(name, f"Larger than {MAX_UPLOAD_BYTES // (1024*1024)} MB")
            )
            continue

        sha = hashlib.sha256(content).hexdigest()
        (settings.storage_dir / f"{sha}-{name}").write_bytes(content)
        document_id = await db.fetchval(
            """
            INSERT INTO document (client_id, kind, original_name, stored_path,
                                  mime_type, size_bytes, sha256)
            VALUES ($1,$2,$3,$4,$5,$6,$7)
            ON CONFLICT (client_id, sha256) WHERE sha256 IS NOT NULL
                DO UPDATE SET original_name = EXCLUDED.original_name
            RETURNING id
            """,
            client_id, f"{kind}_invoice", name,
            str(settings.storage_dir / f"{sha}-{name}"),
            upload.content_type, len(content), sha,
        )

        try:
            invoices = await documents.extract_invoices(name, content)
        except ValueError as exc:
            # Unreadable file - record it and keep going. Losing one document
            # must not cost the user the other thirty-nine.
            invoices = [_failed(name, str(exc))]
        except Exception as exc:  # noqa: BLE001 - one file must not kill the batch
            log.exception("Extraction failed for %s", name)
            invoices = [_failed(name, f"Extraction failed: {exc}")]

        for invoice in invoices:
            await _store_invoice(batch_id, document_id, invoice, row_index)
            extracted.append(invoice)
            row_index += 1

    summary = documents.summarise(extracted)
    await db.execute(
        """
        UPDATE document_batch
        SET status='parsed', summary=$2, completed_at=now()
        WHERE id=$1
        """,
        batch_id, summary,
    )
    return await get_batch(batch_id, user)


def _failed(name: str, reason: str) -> documents.ExtractedInvoice:
    invoice = documents.ExtractedInvoice(source_file=name)
    invoice.issues.append(reason)
    return invoice


async def _store_invoice(
    batch_id, document_id, invoice: documents.ExtractedInvoice, row_index: int
) -> None:
    await db.execute(
        """
        INSERT INTO extracted_invoice (
            batch_id, document_id, source_file, party_name, gstin, invoice_no,
            invoice_date, taxable_value, cgst, sgst, igst, cess, total_value,
            place_of_supply, hsn_sac, reverse_charge, confidence, used_ocr,
            issues, raw, row_index
        ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,
                  $18,$19,$20,$21)
        """,
        batch_id, document_id, invoice.source_file, invoice.party_name,
        invoice.gstin, invoice.invoice_no, invoice.invoice_date,
        invoice.taxable_value, invoice.cgst, invoice.sgst, invoice.igst,
        invoice.cess, invoice.total_value, invoice.place_of_supply,
        invoice.hsn_sac, invoice.reverse_charge, invoice.confidence,
        invoice.used_ocr, invoice.issues, invoice.raw, row_index,
    )


@router.get("", response_model=list[BatchOut])
async def list_batches(
    client_id: UUID | None = None, user: dict = security.CurrentUser
) -> list[BatchOut]:
    rows = await db.fetch(
        """
        SELECT b.id, b.client_id, c.name AS client_name, b.kind,
               b.status::text AS status, b.summary, b.error, b.created_at,
               count(i.id) AS invoice_count
        FROM document_batch b
        JOIN client c ON c.id = b.client_id
        LEFT JOIN extracted_invoice i ON i.batch_id = b.id
        WHERE c.owner_id = $1 AND ($2::uuid IS NULL OR b.client_id = $2)
        GROUP BY b.id, c.name ORDER BY b.created_at DESC LIMIT 100
        """,
        user["id"], client_id,
    )
    return [BatchOut(**dict(r)) for r in rows]


@router.get("/{batch_id}", response_model=BatchDetail)
async def get_batch(batch_id: UUID, user: dict = security.CurrentUser) -> BatchDetail:
    row = await db.fetchrow(
        """
        SELECT b.id, b.client_id, c.name AS client_name, b.kind,
               b.status::text AS status, b.summary, b.error, b.created_at
        FROM document_batch b JOIN client c ON c.id = b.client_id
        WHERE b.id = $1 AND c.owner_id = $2
        """,
        batch_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Batch not found")

    invoices = await _batch_invoices(batch_id)
    return BatchDetail(
        **dict(row),
        invoice_count=len(invoices),
        invoices=[ExtractedInvoiceOut(**i) for i in invoices],
    )


async def _batch_invoices(batch_id: UUID) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT source_file, party_name, gstin, invoice_no, invoice_date,
               taxable_value, cgst, sgst, igst, cess, total_value,
               place_of_supply, hsn_sac, reverse_charge, confidence, used_ocr,
               issues
        FROM extracted_invoice WHERE batch_id = $1 ORDER BY row_index
        """,
        batch_id,
    )
    out = []
    for r in rows:
        item = dict(r)
        item["issues"] = list(item.get("issues") or [])
        out.append(item)
    return out


@router.get("/{batch_id}/excel")
async def batch_excel(batch_id: UUID, user: dict = security.CurrentUser) -> Response:
    """Download the register as a formatted .xlsx."""
    row = await db.fetchrow(
        """
        SELECT b.kind, b.summary, c.name AS client_name
        FROM document_batch b JOIN client c ON c.id = b.client_id
        WHERE b.id = $1 AND c.owner_id = $2
        """,
        batch_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Batch not found")

    invoices = await _batch_invoices(batch_id)
    rows = []
    for item in invoices:
        total_tax = sum(
            float(item.get(k) or 0) for k in ("cgst", "sgst", "igst", "cess")
        )
        rows.append(
            {
                **item,
                "state": documents.state_of(item.get("gstin")),
                "total_tax": total_tax or None,
                "reverse_charge": "Yes" if item.get("reverse_charge") else "No",
                "issues": "; ".join(item.get("issues") or []) or None,
                "_flag": bool(item.get("issues"))
                or (item.get("confidence") or 1) < 0.8,
            }
        )

    content = excel.register_workbook(
        rows, row["summary"] or {}, kind=row["kind"], client=row["client_name"]
    )
    name = _safe_name(row["client_name"], "client")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return _xlsx(content, f"{name}-{row['kind']}-register-{stamp}.xlsx")


# ----------------------------------------- Excel for existing records


@router.get("/bank-statements/{statement_id}/excel")
async def bank_statement_excel(
    statement_id: UUID, user: dict = security.CurrentUser
) -> Response:
    """Cashbook-style Excel for a parsed bank statement."""
    row = await db.fetchrow(
        """
        SELECT b.bank_name, b.account_masked, b.period_from, b.period_to,
               b.opening_balance, b.closing_balance, b.balance_check_ok,
               b.used_ocr, b.extraction_note, b.error, c.name AS client_name
        FROM bank_statement b JOIN client c ON c.id = b.client_id
        WHERE b.id = $1 AND c.owner_id = $2
        """,
        statement_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")

    txns = await db.fetch(
        """
        SELECT txn_date, description, reference_no, counterparty, category,
               debit, credit, balance, confidence
        FROM bank_transaction WHERE statement_id = $1 ORDER BY row_index
        """,
        statement_id,
    )
    statement = {k: v for k, v in dict(row).items() if k != "client_name"}
    content = excel.bank_statement_workbook(
        statement, [dict(t) for t in txns]
    )
    name = _safe_name(row["client_name"], "client")
    bank = _safe_name(row["bank_name"], "bank")
    return _xlsx(content, f"{name}-{bank}-statement.xlsx")


@router.get("/reconciliations/{run_id}/excel")
async def reconciliation_excel(
    run_id: UUID, user: dict = security.CurrentUser
) -> Response:
    """Working-paper Excel for a reconciliation run."""
    row = await db.fetchrow(
        """
        SELECT r.kind, r.period_key, r.summary, c.name AS client_name
        FROM recon_run r JOIN client c ON c.id = r.client_id
        WHERE r.id = $1 AND c.owner_id = $2
        """,
        run_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")

    items = await db.fetch(
        """
        SELECT outcome::text AS outcome, source_row, target_row, field_diffs,
               likely_reason
        FROM recon_item WHERE run_id = $1
        """,
        run_id,
    )
    content = excel.reconciliation_workbook(dict(row), [dict(i) for i in items])
    name = _safe_name(row["client_name"], "client")
    period = _safe_name(row["period_key"], "period")
    return _xlsx(content, f"{name}-reconciliation-{period}.xlsx")
