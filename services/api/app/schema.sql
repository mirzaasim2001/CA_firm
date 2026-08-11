-- CA workbench schema. Applied idempotently on API startup.
--
-- Scoping note: every client row carries owner_id. Today there is exactly one
-- user, so this is effectively a no-op — but it is the single seam that makes
-- multi-user possible later without a table rewrite.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------- users

CREATE TABLE IF NOT EXISTS app_user (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email         TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    membership_no TEXT,                      -- ICAI membership number
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- clients

DO $$ BEGIN
    CREATE TYPE entity_type AS ENUM (
        'individual', 'huf', 'partnership', 'llp',
        'private_limited', 'public_limited', 'trust', 'society', 'aop_boi'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE gst_scheme AS ENUM ('regular_monthly', 'qrmp', 'composition', 'unregistered');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS client (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id       UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,
    entity         entity_type NOT NULL DEFAULT 'individual',
    pan            TEXT,
    tan            TEXT,
    cin            TEXT,

    -- Drives which obligations the calendar engine emits.
    gst_registered BOOLEAN NOT NULL DEFAULT FALSE,
    gst_scheme     gst_scheme NOT NULL DEFAULT 'unregistered',
    -- GSTR-3B QRMP due date is staggered by state group: X = 22nd, Y = 24th.
    gst_state_group CHAR(1),
    deducts_tds    BOOLEAN NOT NULL DEFAULT FALSE,
    tax_audit      BOOLEAN NOT NULL DEFAULT FALSE,
    transfer_pricing BOOLEAN NOT NULL DEFAULT FALSE,
    has_payroll    BOOLEAN NOT NULL DEFAULT FALSE,   -- PF/ESI monthly

    active         BOOLEAN NOT NULL DEFAULT TRUE,
    notes          TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS client_owner_idx ON client(owner_id) WHERE active;

CREATE TABLE IF NOT EXISTS client_gstin (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id  UUID NOT NULL REFERENCES client(id) ON DELETE CASCADE,
    gstin      TEXT NOT NULL,
    state_code TEXT,
    state_name TEXT,
    primary_registration BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (client_id, gstin)
);

-- ---------------------------------------------------------------- filings

DO $$ BEGIN
    CREATE TYPE filing_status AS ENUM ('pending', 'in_progress', 'filed', 'not_applicable');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- One row per (client, obligation, period). Generated idempotently by the
-- compliance calendar engine; user edits are preserved across regeneration.
CREATE TABLE IF NOT EXISTS filing (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id          UUID NOT NULL REFERENCES client(id) ON DELETE CASCADE,
    obligation_code    TEXT NOT NULL,        -- e.g. 'GSTR3B', 'TDS_PAYMENT'
    period_key         TEXT NOT NULL,        -- '2026-08' | '2026-27-Q2' | 'FY2026-27'
    period_label       TEXT NOT NULL,        -- human form, e.g. 'Aug 2026'

    -- Statutory date from the engine, kept separate from the effective date so
    -- a CBDT/CBIC extension can be recorded without losing the original.
    statutory_due_date DATE NOT NULL,
    due_date           DATE NOT NULL,
    due_date_override_reason TEXT,

    status             filing_status NOT NULL DEFAULT 'pending',
    filed_on           DATE,
    acknowledgement_no TEXT,
    notes              TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (client_id, obligation_code, period_key)
);

CREATE INDEX IF NOT EXISTS filing_due_idx ON filing(due_date) WHERE status IN ('pending', 'in_progress');
CREATE INDEX IF NOT EXISTS filing_client_idx ON filing(client_id, due_date);

-- ---------------------------------------------------------------- documents

CREATE TABLE IF NOT EXISTS document (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id     UUID REFERENCES client(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL DEFAULT 'other',  -- bank_statement | gstr2b | purchase_register | working_paper | other
    original_name TEXT NOT NULL,
    stored_path   TEXT NOT NULL,
    mime_type     TEXT,
    size_bytes    BIGINT,
    sha256        TEXT,
    uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS document_client_idx ON document(client_id, uploaded_at DESC);
-- Same file uploaded twice for the same client is almost always a mistake.
CREATE UNIQUE INDEX IF NOT EXISTS document_dedupe_idx ON document(client_id, sha256)
    WHERE sha256 IS NOT NULL;

-- ---------------------------------------------------------------- bank parsing

DO $$ BEGIN
    CREATE TYPE parse_status AS ENUM ('pending', 'running', 'parsed', 'failed', 'needs_review');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS bank_statement (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id       UUID NOT NULL REFERENCES client(id) ON DELETE CASCADE,
    document_id     UUID REFERENCES document(id) ON DELETE SET NULL,
    bank_name       TEXT,
    account_masked  TEXT,
    period_from     DATE,
    period_to       DATE,
    opening_balance NUMERIC(18,2),
    closing_balance NUMERIC(18,2),
    status          parse_status NOT NULL DEFAULT 'pending',
    model_used      TEXT,
    -- Set when the parsed rows don't foot to the stated closing balance.
    balance_check_ok BOOLEAN,
    -- OCR output is lossy, so downstream review should weigh it differently.
    used_ocr        BOOLEAN NOT NULL DEFAULT FALSE,
    -- Set when fewer rows came back than the document visibly contains.
    extraction_note TEXT,
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    parsed_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS bank_transaction (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    statement_id UUID NOT NULL REFERENCES bank_statement(id) ON DELETE CASCADE,
    row_index    INTEGER NOT NULL,
    txn_date     DATE,
    value_date   DATE,
    description  TEXT,
    reference_no TEXT,
    debit        NUMERIC(18,2),
    credit       NUMERIC(18,2),
    balance      NUMERIC(18,2),
    counterparty TEXT,
    category     TEXT,
    -- Rows the model was unsure about get surfaced for human review first.
    confidence   REAL,
    raw          JSONB,
    UNIQUE (statement_id, row_index)
);

CREATE INDEX IF NOT EXISTS bank_txn_stmt_idx ON bank_transaction(statement_id, txn_date);

-- ---------------------------------------------------------------- reconciliation

CREATE TABLE IF NOT EXISTS recon_run (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id   UUID NOT NULL REFERENCES client(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,         -- gstr2b_vs_purchase | gstr1_vs_books | tally_vs_gst
    period_key  TEXT,
    status      parse_status NOT NULL DEFAULT 'pending',
    summary     JSONB,                 -- counts by outcome, totals, tax at stake
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

DO $$ BEGIN
    CREATE TYPE recon_outcome AS ENUM (
        'matched', 'mismatch', 'missing_in_source', 'missing_in_target', 'probable_match'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS recon_item (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id        UUID NOT NULL REFERENCES recon_run(id) ON DELETE CASCADE,
    outcome       recon_outcome NOT NULL,
    source_row    JSONB,               -- e.g. the GSTR-2B line
    target_row    JSONB,               -- e.g. the purchase-register line
    field_diffs   JSONB,               -- {"taxable_value": {"source": 1000, "target": 1180}}
    likely_reason TEXT,                -- model-generated explanation
    confidence    REAL,
    resolved      BOOLEAN NOT NULL DEFAULT FALSE,
    resolution_note TEXT
);

CREATE INDEX IF NOT EXISTS recon_item_run_idx ON recon_item(run_id, outcome);

-- ---------------------------------------------------------------- knowledge base (RAG)

CREATE TABLE IF NOT EXISTS kb_document (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title       TEXT NOT NULL,
    source      TEXT,                  -- 'sop' | 'icai' | 'gst_act' | 'income_tax_act' | url
    citation    TEXT,                  -- section/circular reference for grounding answers
    body        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS kb_chunk (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES kb_document(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content     TEXT NOT NULL,
    -- 1024 dims suits most current embedding models; change here if you pick another.
    embedding   vector(1024),
    UNIQUE (document_id, chunk_index)
);

-- ---------------------------------------------------------------- audit trail

CREATE TABLE IF NOT EXISTS activity (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id  UUID REFERENCES client(id) ON DELETE CASCADE,
    actor_id   UUID REFERENCES app_user(id) ON DELETE SET NULL,
    verb       TEXT NOT NULL,
    detail     JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS activity_client_idx ON activity(client_id, created_at DESC);

-- Added after first release; harmless on a fresh database.
ALTER TABLE bank_statement ADD COLUMN IF NOT EXISTS used_ocr BOOLEAN NOT NULL DEFAULT FALSE;

-- Full-text retrieval for the knowledge assistant.
CREATE INDEX IF NOT EXISTS kb_chunk_fts_idx ON kb_chunk
    USING GIN (to_tsvector('english', content));

ALTER TABLE bank_statement ADD COLUMN IF NOT EXISTS extraction_note TEXT;

-- ------------------------------------------------- document batches

-- A batch of uploaded invoices/vouchers turned into a register.
CREATE TABLE IF NOT EXISTS document_batch (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id   UUID NOT NULL REFERENCES client(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL DEFAULT 'purchase',  -- purchase | sales
    status      parse_status NOT NULL DEFAULT 'pending',
    summary     JSONB,
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS document_batch_client_idx
    ON document_batch(client_id, created_at DESC);

-- One row per invoice found. A single uploaded file may yield several.
CREATE TABLE IF NOT EXISTS extracted_invoice (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id      UUID NOT NULL REFERENCES document_batch(id) ON DELETE CASCADE,
    document_id   UUID REFERENCES document(id) ON DELETE SET NULL,
    source_file   TEXT NOT NULL,
    party_name    TEXT,
    gstin         TEXT,
    invoice_no    TEXT,
    invoice_date  DATE,
    taxable_value NUMERIC(18,2),
    cgst          NUMERIC(18,2),
    sgst          NUMERIC(18,2),
    igst          NUMERIC(18,2),
    cess          NUMERIC(18,2),
    total_value   NUMERIC(18,2),
    place_of_supply TEXT,
    hsn_sac       TEXT,
    reverse_charge BOOLEAN NOT NULL DEFAULT FALSE,
    confidence    REAL,
    used_ocr      BOOLEAN NOT NULL DEFAULT FALSE,
    -- Deterministic validation failures: footing, GSTIN checksum, tax split.
    issues        TEXT[],
    raw           JSONB,
    row_index     INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS extracted_invoice_batch_idx
    ON extracted_invoice(batch_id, row_index);
