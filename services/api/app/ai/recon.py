"""Reconciliation engine (GSTR-2B vs purchase register, Tally vs GST, etc).

The matching itself is deterministic and testable - no model involved. That
matters: a CA has to defend these numbers, and "the AI decided they matched" is
not a defensible position. Claude is used only for the *explanation* of a
mismatch that the engine has already found and quantified.

Matching runs in three passes, strictest first, so a clean exact match is never
stolen by a fuzzy one.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable

# Tolerances for "same amount". Rounding differences of a rupee or two are
# endemic in Indian purchase registers and shouldn't be flagged as mismatches.
ABS_TOLERANCE = 1.0
REL_TOLERANCE = 0.005  # 0.5%

DATE_TOLERANCE_DAYS = 5

log = logging.getLogger(__name__)

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z][Z][0-9A-Z]$")


def normalise_invoice_no(value: Any) -> str:
    """Invoice numbers are written a dozen ways for the same document.

    'INV/2026-27/001', 'inv-2026-27-001' and 'INV 2026 27 001' all collapse to
    the same key. Leading zeros in the final group are kept - they distinguish
    real invoices.
    """
    if value is None:
        return ""
    return re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()


def normalise_gstin(value: Any) -> str:
    return re.sub(r"\s", "", str(value or "")).upper()


def to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = re.sub(r"[^0-9.\-]", "", str(value))
    try:
        return float(cleaned)
    except ValueError:
        return None


def to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def amounts_match(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a == b
    diff = abs(a - b)
    return diff <= ABS_TOLERANCE or diff <= REL_TOLERANCE * max(abs(a), abs(b))


@dataclass
class FieldMap:
    """Which keys in the incoming dicts hold which concept.

    Defaults suit a GSTR-2B export; a purchase register usually needs overrides.
    """

    gstin: str = "gstin"
    invoice_no: str = "invoice_no"
    invoice_date: str = "invoice_date"
    taxable_value: str = "taxable_value"
    total_tax: str = "total_tax"

    def read(self, row: dict) -> dict:
        return {
            "gstin": normalise_gstin(_pick(row, self.gstin)),
            "invoice_no": normalise_invoice_no(_pick(row, self.invoice_no)),
            "invoice_date": to_date(_pick(row, self.invoice_date)),
            "taxable_value": to_float(_pick(row, self.taxable_value)),
            "total_tax": to_float(_pick(row, self.total_tax)),
        }


def _pick(row: dict, key: str) -> Any:
    """Case/space-insensitive lookup - spreadsheet headers are never consistent."""
    if key in row:
        return row[key]
    wanted = re.sub(r"[^a-z0-9]", "", key.lower())
    for k, v in row.items():
        if re.sub(r"[^a-z0-9]", "", str(k).lower()) == wanted:
            return v
    return None


@dataclass
class MatchItem:
    outcome: str
    source_row: dict | None = None
    target_row: dict | None = None
    field_diffs: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    likely_reason: str | None = None


@dataclass
class ReconResult:
    items: list[MatchItem]
    summary: dict[str, Any]


def reconcile(
    source: list[dict],
    target: list[dict],
    source_map: FieldMap | None = None,
    target_map: FieldMap | None = None,
) -> ReconResult:
    """Match `source` (e.g. GSTR-2B) against `target` (e.g. purchase register)."""
    smap = source_map or FieldMap()
    tmap = target_map or FieldMap()

    s_keys = [smap.read(r) for r in source]
    t_keys = [tmap.read(r) for r in target]

    items: list[MatchItem] = []
    matched_targets: set[int] = set()
    unmatched_sources: list[int] = []

    # Pass 1 - exact: same supplier GSTIN and same normalised invoice number.
    target_index: dict[tuple[str, str], list[int]] = {}
    for j, tk in enumerate(t_keys):
        target_index.setdefault((tk["gstin"], tk["invoice_no"]), []).append(j)

    for i, sk in enumerate(s_keys):
        candidates = [
            j for j in target_index.get((sk["gstin"], sk["invoice_no"]), [])
            if j not in matched_targets
        ]
        if not candidates:
            unmatched_sources.append(i)
            continue
        j = candidates[0]
        matched_targets.add(j)
        items.append(_compare(source[i], target[j], sk, t_keys[j], confidence=1.0))

    # Pass 2 - probable: invoice number differs (typo, prefix dropped) but the
    # supplier, date and amount all line up. Flagged separately so a human can
    # confirm rather than having it silently treated as a match.
    still_unmatched: list[int] = []
    for i in unmatched_sources:
        sk = s_keys[i]
        best = None
        for j, tk in enumerate(t_keys):
            if j in matched_targets or tk["gstin"] != sk["gstin"]:
                continue
            if not amounts_match(sk["taxable_value"], tk["taxable_value"]):
                continue
            if sk["invoice_date"] and tk["invoice_date"]:
                gap = abs((sk["invoice_date"] - tk["invoice_date"]).days)
                if gap > DATE_TOLERANCE_DAYS:
                    continue
            best = j
            break
        if best is None:
            still_unmatched.append(i)
            continue
        matched_targets.add(best)
        item = _compare(source[i], target[best], sk, t_keys[best], confidence=0.6)
        item.outcome = "probable_match"
        item.field_diffs["invoice_no"] = {
            "source": sk["invoice_no"], "target": t_keys[best]["invoice_no"]
        }
        items.append(item)

    # Pass 3 - whatever is left exists on only one side.
    for i in still_unmatched:
        items.append(MatchItem(outcome="missing_in_target", source_row=source[i]))
    for j, row in enumerate(target):
        if j not in matched_targets:
            items.append(MatchItem(outcome="missing_in_source", target_row=row))

    return ReconResult(items=items, summary=_summarise(items, s_keys, t_keys))


def _compare(
    s_row: dict, t_row: dict, sk: dict, tk: dict, confidence: float
) -> MatchItem:
    diffs: dict[str, Any] = {}
    for f in ("taxable_value", "total_tax"):
        if not amounts_match(sk[f], tk[f]):
            diffs[f] = {
                "source": sk[f],
                "target": tk[f],
                "difference": round((sk[f] or 0) - (tk[f] or 0), 2),
            }
    if sk["invoice_date"] and tk["invoice_date"] and sk["invoice_date"] != tk["invoice_date"]:
        diffs["invoice_date"] = {
            "source": sk["invoice_date"].isoformat(),
            "target": tk["invoice_date"].isoformat(),
        }

    return MatchItem(
        outcome="matched" if not diffs else "mismatch",
        source_row=s_row,
        target_row=t_row,
        field_diffs=diffs,
        confidence=confidence,
        likely_reason=_heuristic_reason(diffs) if diffs else None,
    )


def _heuristic_reason(diffs: dict) -> str | None:
    """Cheap explanations for the patterns that account for most mismatches.

    Saves a model call on the obvious cases; Claude handles the rest.
    """
    tv = diffs.get("taxable_value")
    if tv and tv["source"] and tv["target"]:
        ratio = tv["target"] / tv["source"] if tv["source"] else 0
        # Purchase registers often record the tax-inclusive figure as taxable value.
        for rate, label in ((1.18, "18%"), (1.12, "12%"), (1.05, "5%"), (1.28, "28%")):
            if abs(ratio - rate) < 0.005:
                return (
                    f"Target value is {label} higher - the purchase register likely "
                    f"records the invoice inclusive of GST while GSTR-2B shows the "
                    f"taxable value."
                )
        if abs(tv["difference"]) < 5:
            return "Rounding difference only."
    if "invoice_date" in diffs and len(diffs) == 1:
        return (
            "Amounts agree but invoice dates differ - usually a posting-date vs "
            "invoice-date entry error, or an invoice recorded in the wrong period."
        )
    return None


def _summarise(items: list[MatchItem], s_keys: list[dict], t_keys: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for item in items:
        counts[item.outcome] = counts.get(item.outcome, 0) + 1

    def total(keys: Iterable[dict], f: str) -> float:
        return round(sum(k[f] or 0 for k in keys), 2)

    # Tax at stake: what sits in rows that don't cleanly match - the ITC a
    # practitioner actually has to chase.
    at_risk = round(
        sum(
            (item.source_row or {}).get("total_tax", 0) or 0
            for item in items
            if item.outcome in ("mismatch", "missing_in_target")
            and isinstance((item.source_row or {}).get("total_tax", 0), (int, float))
        ),
        2,
    )

    return {
        "counts": counts,
        "source_rows": len(s_keys),
        "target_rows": len(t_keys),
        "source_taxable_value": total(s_keys, "taxable_value"),
        "target_taxable_value": total(t_keys, "taxable_value"),
        "source_total_tax": total(s_keys, "total_tax"),
        "target_total_tax": total(t_keys, "total_tax"),
        "tax_at_risk": at_risk,
    }


EXPLAIN_SYSTEM = """You are assisting a Chartered Accountant in India reconciling \
GST data. For each discrepancy you are given, state the single most likely reason \
in one sentence, in the vocabulary an Indian CA uses (ITC, GSTR-2B, purchase \
register, reverse charge, credit note, amendment, place of supply).

Be concrete and diagnostic. Prefer common causes: supplier filed in a later \
period, invoice booked to the wrong GSTIN, credit note not accounted, \
tax-inclusive vs taxable value confusion, rounding, RCM entries, or an amendment \
in a subsequent GSTR-1. Do not hedge and do not suggest contacting support."""


async def explain(items: list[MatchItem], limit: int = 40) -> None:
    """Fill in `likely_reason` on discrepancies the heuristics didn't cover.

    Mutates in place. Best-effort: an explanation failure must never invalidate
    the reconciliation itself, which stands on its own.
    """
    from . import llm

    if not llm.available():
        return

    pending = [
        item for item in items
        if item.outcome in ("mismatch", "missing_in_target", "missing_in_source")
        and not item.likely_reason
    ][:limit]
    if not pending:
        return

    payload = [
        {
            "index": i,
            "outcome": item.outcome,
            "source": item.source_row,
            "target": item.target_row,
            "differences": item.field_diffs,
        }
        for i, item in enumerate(pending)
    ]

    try:
        result = await llm.complete_json(
            system=EXPLAIN_SYSTEM,
            prompt=(
                "Discrepancies:\n"
                f"{json.dumps(payload, default=str)}\n\n"
                'Return a JSON array, one entry per discrepancy:\n'
                '[{"index": <int>, "likely_reason": "<one sentence>"}]\n'
                "Return the array even when there is only one discrepancy."
            ),
        )
    except Exception as exc:
        # Best-effort by design: the reconciliation itself stands without this.
        # Logged rather than silent, so a broken provider is diagnosable.
        log.warning("Reconciliation explanations unavailable: %s", exc)
        return

    for entry in _as_entries(result):
        try:
            index = int(entry["index"])
            reason = str(entry["likely_reason"]).strip()
        except (KeyError, ValueError, TypeError):
            continue
        if reason and 0 <= index < len(pending):
            pending[index].likely_reason = reason


def _as_entries(result: Any) -> list[dict]:
    """Normalise what the model actually returns.

    Smaller models routinely reply with a bare object when there is one item, or
    wrap the array in a key like {"discrepancies": [...]}. Accept all three
    rather than dropping the explanations.
    """
    if isinstance(result, list):
        return [e for e in result if isinstance(e, dict)]
    if isinstance(result, dict):
        if "index" in result:
            return [result]
        for value in result.values():
            if isinstance(value, list):
                return [e for e in value if isinstance(e, dict)]
    return []
