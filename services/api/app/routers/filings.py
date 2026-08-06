"""Filing calendar: generation, listing, and status updates.

Generation is idempotent. It inserts only (client, obligation, period) rows that
don't exist, so re-running never disturbs a filing you've already marked done or
whose due date you've overridden for an extension.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from .. import db, security
from ..domain import compliance as C
from ..models import (
    Dashboard,
    DashboardCounts,
    FilingOut,
    FilingUpdate,
    GenerateRequest,
    GenerateResult,
)
from .clients import profile_from_row

router = APIRouter(tags=["filings"])

OPEN = ("pending", "in_progress")


def _to_out(row) -> FilingOut:
    obligation = C.BY_CODE.get(row["obligation_code"])
    due: date = row["due_date"]
    today = date.today()
    return FilingOut(
        **dict(row),
        obligation_name=obligation.name if obligation else None,
        category=obligation.category.value if obligation else None,
        form=obligation.form if obligation else None,
        days_to_due=(due - today).days,
        overdue=due < today and row["status"] in OPEN,
    )


@router.post("/filings/generate", response_model=GenerateResult)
async def generate_filings(
    body: GenerateRequest, user: dict = security.CurrentUser
) -> GenerateResult:
    """Materialise the statutory calendar for every active client."""
    today = date.today()
    from_date = body.from_date or today.replace(day=1)
    # A rolling 15-month horizon covers the next annual return without flooding
    # the table with filings nobody will look at for two years.
    to_date = body.to_date or (from_date + timedelta(days=460))
    if from_date > to_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "from_date after to_date")

    clients = await db.fetch(
        """
        SELECT id, entity, gst_registered, gst_scheme, gst_state_group,
               deducts_tds, tax_audit, transfer_pricing, has_payroll
        FROM client WHERE owner_id = $1 AND active
        """,
        user["id"],
    )

    created = skipped = 0
    for client in clients:
        filings = C.generate(
            profile_from_row(client),
            from_date,
            to_date,
            include_optional=body.include_optional,
        )
        for f in filings:
            # ON CONFLICT DO NOTHING is what makes regeneration safe.
            result = await db.execute(
                """
                INSERT INTO filing (
                    client_id, obligation_code, period_key, period_label,
                    statutory_due_date, due_date
                ) VALUES ($1,$2,$3,$4,$5,$5)
                ON CONFLICT (client_id, obligation_code, period_key) DO NOTHING
                """,
                client["id"], f.code, f.period.key, f.period.label, f.due_date,
            )
            if result.endswith("1"):
                created += 1
            else:
                skipped += 1

    return GenerateResult(
        created=created,
        skipped_existing=skipped,
        clients=len(clients),
        from_date=from_date,
        to_date=to_date,
    )


@router.get("/filings", response_model=list[FilingOut])
async def list_filings(
    client_id: UUID | None = None,
    status_filter: str | None = Query(None, alias="status"),
    category: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    overdue_only: bool = False,
    limit: int = Query(200, le=1000),
    user: dict = security.CurrentUser,
) -> list[FilingOut]:
    conditions = ["c.owner_id = $1"]
    args: list = [user["id"]]

    def add(sql: str, value) -> None:
        args.append(value)
        conditions.append(sql.format(n=len(args)))

    if client_id:
        add("f.client_id = ${n}", client_id)
    if status_filter:
        add("f.status = ${n}", status_filter)
    if from_date:
        add("f.due_date >= ${n}", from_date)
    if to_date:
        add("f.due_date <= ${n}", to_date)
    if overdue_only:
        add("f.due_date < ${n}", date.today())
        conditions.append("f.status IN ('pending','in_progress')")

    if category:
        codes = [o.code for o in C.ALL_OBLIGATIONS if o.category.value == category]
        if not codes:
            return []
        add("f.obligation_code = ANY(${n})", codes)

    args.append(limit)
    rows = await db.fetch(
        f"""
        SELECT f.id, f.client_id, c.name AS client_name, f.obligation_code,
               f.period_key, f.period_label, f.statutory_due_date, f.due_date,
               f.status::text AS status, f.filed_on, f.acknowledgement_no, f.notes
        FROM filing f JOIN client c ON c.id = f.client_id
        WHERE {' AND '.join(conditions)}
        ORDER BY f.due_date, c.name
        LIMIT ${len(args)}
        """,
        *args,
    )
    return [_to_out(r) for r in rows]


@router.patch("/filings/{filing_id}", response_model=FilingOut)
async def update_filing(
    filing_id: UUID, body: FilingUpdate, user: dict = security.CurrentUser
) -> FilingOut:
    owner = await db.fetchval(
        "SELECT c.owner_id FROM filing f JOIN client c ON c.id = f.client_id WHERE f.id = $1",
        filing_id,
    )
    if owner != user["id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Filing not found")

    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to update")

    # Marking something filed without a date is the common case; fill it in.
    if updates.get("status") == "filed" and not updates.get("filed_on"):
        updates["filed_on"] = date.today()

    sets, args = [], []
    for i, (col, val) in enumerate(updates.items(), start=2):
        cast = "::filing_status" if col == "status" else ""
        sets.append(f"{col} = ${i}{cast}")
        args.append(val)

    row = await db.fetchrow(
        f"""
        UPDATE filing SET {', '.join(sets)}, updated_at = now()
        WHERE id = $1
        RETURNING id, client_id, obligation_code, period_key, period_label,
                  statutory_due_date, due_date, status::text AS status,
                  filed_on, acknowledgement_no, notes
        """,
        filing_id, *args,
    )
    return _to_out(row)


@router.get("/dashboard", response_model=Dashboard)
async def dashboard(user: dict = security.CurrentUser) -> Dashboard:
    """Everything the landing page needs, in one round trip."""
    today = date.today()
    base = """
        SELECT f.id, f.client_id, c.name AS client_name, f.obligation_code,
               f.period_key, f.period_label, f.statutory_due_date, f.due_date,
               f.status::text AS status, f.filed_on, f.acknowledgement_no, f.notes
        FROM filing f JOIN client c ON c.id = f.client_id
        WHERE c.owner_id = $1 AND c.active AND f.status IN ('pending','in_progress')
    """

    overdue = await db.fetch(
        base + " AND f.due_date < $2 ORDER BY f.due_date LIMIT 50", user["id"], today
    )
    upcoming = await db.fetch(
        base + " AND f.due_date >= $2 ORDER BY f.due_date LIMIT 50", user["id"], today
    )

    counts = await db.fetchrow(
        """
        SELECT
            count(*) FILTER (WHERE f.due_date < $2) AS overdue,
            count(*) FILTER (WHERE f.due_date BETWEEN $2 AND $3) AS due_this_week,
            count(*) FILTER (WHERE f.due_date BETWEEN $2 AND $4) AS due_this_month
        FROM filing f JOIN client c ON c.id = f.client_id
        WHERE c.owner_id = $1 AND c.active AND f.status IN ('pending','in_progress')
        """,
        user["id"], today, today + timedelta(days=7), today + timedelta(days=30),
    )

    active_clients = await db.fetchval(
        "SELECT count(*) FROM client WHERE owner_id = $1 AND active", user["id"]
    )
    unreviewed = await db.fetchval(
        """
        SELECT count(*) FROM bank_statement b JOIN client c ON c.id = b.client_id
        WHERE c.owner_id = $1 AND b.status IN ('needs_review','failed')
        """,
        user["id"],
    )

    return Dashboard(
        counts=DashboardCounts(
            overdue=counts["overdue"],
            due_this_week=counts["due_this_week"],
            due_this_month=counts["due_this_month"],
            active_clients=active_clients,
            unreviewed_statements=unreviewed,
        ),
        overdue=[_to_out(r) for r in overdue],
        upcoming=[_to_out(r) for r in upcoming],
        generated_at=datetime.now(timezone.utc),
    )


@router.get("/obligations", response_model=list[dict])
async def obligation_catalogue() -> list[dict]:
    """The full statutory catalogue. Useful for UI filters and for auditing
    what this system does and does not track."""
    return [
        {
            "code": o.code, "name": o.name, "category": o.category.value,
            "frequency": o.frequency.value, "form": o.form,
            "optional": o.optional, "note": o.note,
        }
        for o in C.ALL_OBLIGATIONS
    ]
