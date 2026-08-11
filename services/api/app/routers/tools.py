"""The four AI workbenches, exposed as endpoints."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from .. import db, security
from ..ai import ask as ask_mod
from ..ai import bank_parser, llm, ocr, recon, working_paper
from ..config import settings
from ..models import (
    AskRequest,
    AskResponse,
    BankStatementDetail,
    BankStatementOut,
    Citation,
    ReconItemOut,
    ReconRequest,
    ReconRunDetail,
    ReconRunOut,
)

router = APIRouter(prefix="/tools", tags=["tools"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@router.get("/status")
async def tools_status() -> dict:
    """Which tools are usable right now. The UI greys out the rest."""
    health = await llm.health()
    ai = bool(health.get("available"))
    ocr_ok, ocr_reason = ocr.available()
    need = (
        "a pulled Ollama model"
        if llm.provider() == "ollama"
        else "ANTHROPIC_API_KEY"
    )

    return {
        "ai_enabled": ai,
        "provider": llm.provider(),
        "model": llm.model_name() if ai else None,
        "provider_detail": health,
        "ocr": {"available": ocr_ok, "reason": ocr_reason},
        "tools": {
            "bank_parser": {
                "available": ai,
                "requires": need,
                # Scanned PDFs and photos need OCR on top of the model.
                "scanned_documents": ocr_ok,
            },
            # Matching is deterministic, so this works with no model at all;
            # only the plain-English mismatch explanations need one.
            "reconciliation": {"available": True, "explanations_available": ai},
            "ask": {"available": ai, "requires": f"{need} + indexed material"},
            "working_paper_review": {"available": ai, "requires": need},
        },
    }


# ---------------------------------------------------------- bank parser


async def _assert_owned(client_id: UUID, user: dict) -> None:
    owner = await db.fetchval("SELECT owner_id FROM client WHERE id = $1", client_id)
    if owner != user["id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")


@router.post("/bank-statements", response_model=BankStatementDetail)
async def parse_bank_statement(
    client_id: UUID = Form(...),
    file: UploadFile = File(...),
    user: dict = security.CurrentUser,
) -> BankStatementDetail:
    await _assert_owned(client_id, user)

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )
    if not content:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Empty file.")

    sha = hashlib.sha256(content).hexdigest()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    stored = settings.storage_dir / f"{sha}-{file.filename}"
    stored.write_bytes(content)

    document_id = await db.fetchval(
        """
        INSERT INTO document (client_id, kind, original_name, stored_path,
                              mime_type, size_bytes, sha256)
        VALUES ($1,'bank_statement',$2,$3,$4,$5,$6)
        -- document_dedupe_idx is a partial index, so the predicate has to be
        -- repeated here for Postgres to infer it as the arbiter.
        ON CONFLICT (client_id, sha256) WHERE sha256 IS NOT NULL
            DO UPDATE SET original_name = EXCLUDED.original_name
        RETURNING id
        """,
        client_id, file.filename, str(stored), file.content_type, len(content), sha,
    )

    statement_id = await db.fetchval(
        """
        INSERT INTO bank_statement (client_id, document_id, status)
        VALUES ($1,$2,'running') RETURNING id
        """,
        client_id, document_id,
    )

    try:
        parsed = await bank_parser.parse(file.filename or "statement", content)
    except ValueError as exc:
        await db.execute(
            "UPDATE bank_statement SET status='failed', error=$2 WHERE id=$1",
            statement_id, str(exc),
        )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except HTTPException:
        await db.execute(
            "UPDATE bank_statement SET status='failed', error='AI request failed' WHERE id=$1",
            statement_id,
        )
        raise

    # A statement whose rows don't foot to the closing balance is held for review
    # rather than being presented as clean data.
    incomplete = parsed.extraction_note is not None
    final_status = (
        "needs_review"
        if parsed.balance_check_ok is False or incomplete
        else "parsed"
    )

    await db.execute(
        """
        UPDATE bank_statement SET
            bank_name=$2, account_masked=$3, period_from=$4, period_to=$5,
            opening_balance=$6, closing_balance=$7, status=$8::parse_status,
            model_used=$9, balance_check_ok=$10, error=$11, used_ocr=$12,
            extraction_note=$13, parsed_at=now()
        WHERE id=$1
        """,
        statement_id, parsed.bank_name, parsed.account_masked, parsed.period_from,
        parsed.period_to, parsed.opening_balance, parsed.closing_balance,
        final_status, llm.model_name(), parsed.balance_check_ok,
        parsed.balance_check_note, parsed.used_ocr, parsed.extraction_note,
    )

    for t in parsed.transactions:
        await db.execute(
            """
            INSERT INTO bank_transaction (
                statement_id, row_index, txn_date, value_date, description,
                reference_no, debit, credit, balance, counterparty, category,
                confidence, raw
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
            ON CONFLICT (statement_id, row_index) DO NOTHING
            """,
            statement_id, t.row_index, t.txn_date, t.value_date, t.description,
            t.reference_no, t.debit, t.credit, t.balance, t.counterparty,
            t.category, t.confidence, t.raw,
        )

    return await get_bank_statement(statement_id, user)


@router.get("/bank-statements", response_model=list[BankStatementOut])
async def list_bank_statements(
    client_id: UUID | None = None, user: dict = security.CurrentUser
) -> list[BankStatementOut]:
    rows = await db.fetch(
        """
        SELECT b.id, b.client_id, b.bank_name, b.account_masked, b.period_from,
               b.period_to, b.opening_balance, b.closing_balance,
               b.status::text AS status, b.balance_check_ok, b.error, b.used_ocr,
               b.extraction_note, b.created_at, count(t.id) AS transaction_count
        FROM bank_statement b
        JOIN client c ON c.id = b.client_id
        LEFT JOIN bank_transaction t ON t.statement_id = b.id
        WHERE c.owner_id = $1 AND ($2::uuid IS NULL OR b.client_id = $2)
        GROUP BY b.id ORDER BY b.created_at DESC LIMIT 100
        """,
        user["id"], client_id,
    )
    return [BankStatementOut(**dict(r)) for r in rows]


@router.get("/bank-statements/{statement_id}", response_model=BankStatementDetail)
async def get_bank_statement(
    statement_id: UUID, user: dict = security.CurrentUser
) -> BankStatementDetail:
    row = await db.fetchrow(
        """
        SELECT b.id, b.client_id, b.bank_name, b.account_masked, b.period_from,
               b.period_to, b.opening_balance, b.closing_balance,
               b.status::text AS status, b.balance_check_ok, b.error, b.used_ocr,
               b.extraction_note, b.created_at
        FROM bank_statement b JOIN client c ON c.id = b.client_id
        WHERE b.id = $1 AND c.owner_id = $2
        """,
        statement_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Statement not found")

    txns = await db.fetch(
        """
        SELECT row_index, txn_date, value_date, description, reference_no,
               debit, credit, balance, counterparty, category, confidence
        FROM bank_transaction WHERE statement_id = $1 ORDER BY row_index
        """,
        statement_id,
    )
    return BankStatementDetail(
        **dict(row),
        transaction_count=len(txns),
        transactions=[dict(t) for t in txns],
    )


# -------------------------------------------------------- reconciliation


@router.post("/reconcile", response_model=ReconRunDetail)
async def run_reconciliation(
    body: ReconRequest, user: dict = security.CurrentUser
) -> ReconRunDetail:
    await _assert_owned(body.client_id, user)
    if not body.source and not body.target:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Both datasets empty.")

    run_id = await db.fetchval(
        """
        INSERT INTO recon_run (client_id, kind, period_key, status)
        VALUES ($1,$2,$3,'running') RETURNING id
        """,
        body.client_id, body.kind, body.period_key,
    )

    result = recon.reconcile(body.source, body.target)
    if body.explain:
        await recon.explain(result.items)

    for item in result.items:
        await db.execute(
            """
            INSERT INTO recon_item (run_id, outcome, source_row, target_row,
                                    field_diffs, likely_reason, confidence)
            VALUES ($1,$2::recon_outcome,$3,$4,$5,$6,$7)
            """,
            run_id, item.outcome, item.source_row, item.target_row,
            item.field_diffs or None, item.likely_reason, item.confidence,
        )

    await db.execute(
        "UPDATE recon_run SET status='parsed', summary=$2, completed_at=now() WHERE id=$1",
        run_id, result.summary,
    )
    return await get_reconciliation(run_id, user)


@router.get("/reconcile/{run_id}", response_model=ReconRunDetail)
async def get_reconciliation(
    run_id: UUID, user: dict = security.CurrentUser
) -> ReconRunDetail:
    row = await db.fetchrow(
        """
        SELECT r.id, r.client_id, r.kind, r.period_key, r.status::text AS status,
               r.summary, r.error, r.created_at
        FROM recon_run r JOIN client c ON c.id = r.client_id
        WHERE r.id = $1 AND c.owner_id = $2
        """,
        run_id, user["id"],
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")

    items = await db.fetch(
        """
        SELECT id, outcome::text AS outcome, source_row, target_row, field_diffs,
               likely_reason, confidence, resolved
        FROM recon_item WHERE run_id = $1
        ORDER BY CASE outcome
                     WHEN 'mismatch' THEN 0
                     WHEN 'missing_in_target' THEN 1
                     WHEN 'missing_in_source' THEN 2
                     WHEN 'probable_match' THEN 3
                     ELSE 4 END
        """,
        run_id,
    )
    return ReconRunDetail(
        **dict(row), items=[ReconItemOut(**dict(i)) for i in items]
    )


# ------------------------------------------------------------------ ask


@router.post("/ask", response_model=AskResponse)
async def ask(body: AskRequest, user: dict = security.CurrentUser) -> AskResponse:
    if not body.question.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Question is empty.")

    text, passages, grounded = await ask_mod.answer(body.question.strip())
    return AskResponse(
        answer=text,
        grounded=grounded,
        citations=[
            Citation(title=p.title, citation=p.citation, snippet=p.content[:280])
            for p in passages
        ],
    )


class KbDocumentIn(BaseModel):
    title: str
    body: str
    source: str | None = None
    citation: str | None = None


@router.post("/knowledge", status_code=status.HTTP_201_CREATED)
async def add_knowledge(
    body: KbDocumentIn, user: dict = security.CurrentUser
) -> dict:
    """Index an SOP or reference document for the assistant to answer from."""
    doc_id = await ask_mod.index_document(
        body.title.strip(), body.body, body.source, body.citation
    )
    chunks = await db.fetchval(
        "SELECT count(*) FROM kb_chunk WHERE document_id = $1", doc_id
    )
    return {"id": doc_id, "chunks": chunks}


@router.get("/knowledge")
async def list_knowledge(user: dict = security.CurrentUser) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT d.id, d.title, d.source, d.citation, d.created_at,
               count(c.id) AS chunks
        FROM kb_document d LEFT JOIN kb_chunk c ON c.document_id = d.id
        GROUP BY d.id ORDER BY d.created_at DESC
        """
    )
    return [dict(r) for r in rows]


# -------------------------------------------------- working paper review


class WorkingPaperIn(BaseModel):
    content: str
    context: str | None = None


@router.post("/working-paper-review")
async def review_working_paper(
    body: WorkingPaperIn, user: dict = security.CurrentUser
) -> dict:
    if not body.content.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No content supplied.")

    result = await working_paper.review(body.content, body.context)
    return {
        "summary": result.summary,
        "findings": [vars(f) for f in result.findings],
        "counts": {
            level: sum(1 for f in result.findings if f.severity == level)
            for level in ("high", "medium", "low")
        },
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }
