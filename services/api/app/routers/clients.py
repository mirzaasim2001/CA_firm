from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from .. import db, security
from ..domain import compliance as C
from ..models import ClientIn, ClientOut, ClientSummary, ObligationOut

router = APIRouter(prefix="/clients", tags=["clients"])

_FIELDS = """
    id, name, entity, pan, tan, cin, gst_registered, gst_scheme,
    gst_state_group, deducts_tds, tax_audit, transfer_pricing,
    has_payroll, active, notes, created_at
"""


def profile_from_row(row) -> C.ClientProfile:
    """Row -> the pure profile the calendar engine consumes."""
    return C.ClientProfile(
        entity=C.Entity(row["entity"]),
        gst_registered=row["gst_registered"],
        gst_scheme=C.GstScheme(row["gst_scheme"]),
        gst_state_group=row["gst_state_group"],
        deducts_tds=row["deducts_tds"],
        tax_audit=row["tax_audit"],
        transfer_pricing=row["transfer_pricing"],
        has_payroll=row["has_payroll"],
    )


@router.get("", response_model=list[ClientSummary])
async def list_clients(
    include_inactive: bool = False, user: dict = security.CurrentUser
) -> list[ClientSummary]:
    """Clients with their compliance pressure, for the main list view."""
    today = date.today()
    rows = await db.fetch(
        """
        SELECT c.id, c.name, c.entity, c.gst_registered, c.gst_scheme,
               count(f.id) FILTER (
                   WHERE f.due_date < $2 AND f.status IN ('pending','in_progress')
               ) AS overdue,
               count(f.id) FILTER (
                   WHERE f.due_date BETWEEN $2 AND $3
                     AND f.status IN ('pending','in_progress')
               ) AS due_soon,
               min(f.due_date) FILTER (
                   WHERE f.due_date >= $2 AND f.status IN ('pending','in_progress')
               ) AS next_due_date
        FROM client c
        LEFT JOIN filing f ON f.client_id = c.id
        WHERE c.owner_id = $1 AND (c.active OR $4)
        GROUP BY c.id
        ORDER BY overdue DESC, next_due_date NULLS LAST, c.name
        """,
        user["id"],
        today,
        today + timedelta(days=14),
        include_inactive,
    )

    out: list[ClientSummary] = []
    for row in rows:
        summary = ClientSummary(**dict(row))
        if summary.next_due_date:
            label = await db.fetchval(
                """
                SELECT obligation_code FROM filing
                WHERE client_id = $1 AND due_date = $2
                  AND status IN ('pending','in_progress')
                ORDER BY obligation_code LIMIT 1
                """,
                row["id"],
                summary.next_due_date,
            )
            obligation = C.BY_CODE.get(label)
            summary.next_due_label = obligation.form if obligation else label
        out.append(summary)
    return out


@router.post("", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
async def create_client(body: ClientIn, user: dict = security.CurrentUser) -> ClientOut:
    _validate(body)
    row = await db.fetchrow(
        f"""
        INSERT INTO client (
            owner_id, name, entity, pan, tan, cin, gst_registered, gst_scheme,
            gst_state_group, deducts_tds, tax_audit, transfer_pricing,
            has_payroll, notes
        ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
        RETURNING {_FIELDS}
        """,
        user["id"], body.name.strip(), body.entity.value, body.pan, body.tan,
        body.cin, body.gst_registered, body.gst_scheme.value, body.gst_state_group,
        body.deducts_tds, body.tax_audit, body.transfer_pricing, body.has_payroll,
        body.notes,
    )
    return ClientOut(**dict(row))


@router.get("/{client_id}", response_model=ClientOut)
async def get_client(client_id: UUID, user: dict = security.CurrentUser) -> ClientOut:
    row = await _owned(client_id, user)
    return ClientOut(**dict(row))


@router.put("/{client_id}", response_model=ClientOut)
async def update_client(
    client_id: UUID, body: ClientIn, user: dict = security.CurrentUser
) -> ClientOut:
    await _owned(client_id, user)
    _validate(body)
    row = await db.fetchrow(
        f"""
        UPDATE client SET
            name=$2, entity=$3, pan=$4, tan=$5, cin=$6, gst_registered=$7,
            gst_scheme=$8, gst_state_group=$9, deducts_tds=$10, tax_audit=$11,
            transfer_pricing=$12, has_payroll=$13, notes=$14, updated_at=now()
        WHERE id=$1
        RETURNING {_FIELDS}
        """,
        client_id, body.name.strip(), body.entity.value, body.pan, body.tan,
        body.cin, body.gst_registered, body.gst_scheme.value, body.gst_state_group,
        body.deducts_tds, body.tax_audit, body.transfer_pricing, body.has_payroll,
        body.notes,
    )
    return ClientOut(**dict(row))


@router.delete("/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_client(client_id: UUID, user: dict = security.CurrentUser) -> None:
    """Soft delete - filing history is evidence and shouldn't vanish."""
    await _owned(client_id, user)
    await db.execute("UPDATE client SET active = FALSE WHERE id = $1", client_id)


@router.get("/{client_id}/obligations", response_model=list[ObligationOut])
async def client_obligations(
    client_id: UUID, user: dict = security.CurrentUser
) -> list[ObligationOut]:
    """Which statutory obligations this client's profile attracts, dates aside."""
    row = await _owned(client_id, user)
    return [
        ObligationOut(
            code=o.code, name=o.name, category=o.category.value,
            frequency=o.frequency.value, form=o.form,
            optional=o.optional, note=o.note,
        )
        for o in C.describe(profile_from_row(row))
    ]


async def _owned(client_id: UUID, user: dict):
    row = await db.fetchrow(
        f"SELECT {_FIELDS}, owner_id FROM client WHERE id = $1", client_id
    )
    if row is None or row["owner_id"] != user["id"]:
        # Same response either way so ids can't be probed for existence.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")
    return row


def _validate(body: ClientIn) -> None:
    if body.gst_registered and body.gst_scheme is C.GstScheme.UNREGISTERED:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A GST-registered client needs a scheme other than 'unregistered'.",
        )
    if not body.gst_registered and body.gst_scheme is not C.GstScheme.UNREGISTERED:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Set gst_registered before choosing a GST scheme.",
        )
