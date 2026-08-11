"""Request/response shapes. These are the contract the frontend codes against."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .domain.compliance import Entity, GstScheme


class LoginRequest(BaseModel):
    email: str
    password: str


class BootstrapRequest(BaseModel):
    """Creates the first (and, today, only) user. Refused once one exists."""

    email: str
    password: str = Field(min_length=8)
    full_name: str
    membership_no: str | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    full_name: str
    membership_no: str | None = None


# ------------------------------------------------------------------ clients


class ClientIn(BaseModel):
    name: str = Field(min_length=1)
    entity: Entity = Entity.INDIVIDUAL
    pan: str | None = None
    tan: str | None = None
    cin: str | None = None
    gst_registered: bool = False
    gst_scheme: GstScheme = GstScheme.UNREGISTERED
    gst_state_group: Literal["X", "Y"] | None = None
    deducts_tds: bool = False
    tax_audit: bool = False
    transfer_pricing: bool = False
    has_payroll: bool = False
    notes: str | None = None


class ClientOut(ClientIn):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    active: bool = True
    created_at: datetime | None = None


class ClientSummary(BaseModel):
    """Client plus the compliance counters the dashboard shows per row."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    entity: Entity
    gst_registered: bool
    gst_scheme: GstScheme
    overdue: int = 0
    due_soon: int = 0
    next_due_date: date | None = None
    next_due_label: str | None = None


# ------------------------------------------------------------------ filings


class FilingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID
    client_name: str | None = None
    obligation_code: str
    obligation_name: str | None = None
    category: str | None = None
    form: str | None = None
    period_key: str
    period_label: str
    statutory_due_date: date
    due_date: date
    status: str
    filed_on: date | None = None
    acknowledgement_no: str | None = None
    notes: str | None = None
    days_to_due: int | None = None
    overdue: bool = False


class FilingUpdate(BaseModel):
    status: Literal["pending", "in_progress", "filed", "not_applicable"] | None = None
    filed_on: date | None = None
    acknowledgement_no: str | None = None
    notes: str | None = None
    due_date: date | None = None
    due_date_override_reason: str | None = None


class GenerateRequest(BaseModel):
    from_date: date | None = None
    to_date: date | None = None
    include_optional: bool = True


class GenerateResult(BaseModel):
    created: int
    skipped_existing: int
    clients: int
    from_date: date
    to_date: date


class ObligationOut(BaseModel):
    code: str
    name: str
    category: str
    frequency: str
    form: str
    optional: bool
    note: str


# ---------------------------------------------------------------- dashboard


class DashboardCounts(BaseModel):
    overdue: int
    due_this_week: int
    due_this_month: int
    active_clients: int
    unreviewed_statements: int


class Dashboard(BaseModel):
    counts: DashboardCounts
    overdue: list[FilingOut]
    upcoming: list[FilingOut]
    generated_at: datetime


# ---------------------------------------------------------------- documents


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID | None
    kind: str
    original_name: str
    mime_type: str | None
    size_bytes: int | None
    uploaded_at: datetime


# ------------------------------------------------------------ bank parsing


class BankTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    row_index: int
    txn_date: date | None
    value_date: date | None
    description: str | None
    reference_no: str | None
    debit: float | None
    credit: float | None
    balance: float | None
    counterparty: str | None
    category: str | None
    confidence: float | None


class BankStatementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID
    bank_name: str | None
    account_masked: str | None
    period_from: date | None
    period_to: date | None
    opening_balance: float | None
    closing_balance: float | None
    status: str
    balance_check_ok: bool | None
    used_ocr: bool = False
    extraction_note: str | None = None
    error: str | None
    created_at: datetime
    transaction_count: int = 0


class BankStatementDetail(BankStatementOut):
    transactions: list[BankTransactionOut] = []


# -------------------------------------------------------- reconciliation


class ReconRequest(BaseModel):
    client_id: UUID
    kind: Literal["gstr2b_vs_purchase", "gstr1_vs_books", "tally_vs_gst"]
    period_key: str | None = None
    source: list[dict[str, Any]]
    target: list[dict[str, Any]]
    explain: bool = True
    """Ask Claude for a likely-reason on each mismatch. Needs an API key."""


class ReconItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    outcome: str
    source_row: dict[str, Any] | None
    target_row: dict[str, Any] | None
    field_diffs: dict[str, Any] | None
    likely_reason: str | None
    confidence: float | None
    resolved: bool


class ReconRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID
    kind: str
    period_key: str | None
    status: str
    summary: dict[str, Any] | None
    error: str | None
    created_at: datetime


class ReconRunDetail(ReconRunOut):
    items: list[ReconItemOut] = []


# ------------------------------------------------------------------- ask


class AskRequest(BaseModel):
    question: str
    client_id: UUID | None = None


class Citation(BaseModel):
    title: str
    citation: str | None = None
    snippet: str | None = None


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation] = []
    grounded: bool
    """False when no knowledge-base material matched - treat the answer as weak."""


# --------------------------------------------------- document batches


class ExtractedInvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    source_file: str
    party_name: str | None = None
    gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    taxable_value: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    cess: float | None = None
    total_value: float | None = None
    place_of_supply: str | None = None
    hsn_sac: str | None = None
    reverse_charge: bool = False
    confidence: float | None = None
    used_ocr: bool = False
    issues: list[str] = []


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_id: UUID
    client_name: str | None = None
    kind: str
    status: str
    summary: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    invoice_count: int = 0


class BatchDetail(BatchOut):
    invoices: list[ExtractedInvoiceOut] = []
