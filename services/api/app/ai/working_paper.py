"""Working-paper first-pass review.

Catches the mechanical errors before a senior spends time on judgement: casting
errors, schedules that don't agree to the trial balance, missing sign-offs,
stale period references. Deliberately narrow - it flags for attention, it does
not conclude, and the output is written to be read by a preparer who will check
each point.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import llm

SYSTEM = """You perform a first-pass review of audit/tax working papers prepared \
at an Indian CA practice. Your job is to catch mechanical and consistency errors \
BEFORE a senior reviews for judgement.

Look for:
- Casting/cross-casting errors: totals that don't add up, subtotals inconsistent \
with their components.
- Schedules that don't agree to the trial balance or to the linked lead schedule.
- Opening balances that don't match the prior period's closing.
- Missing preparer/reviewer sign-off or date.
- Stale references: prior-year dates, wrong assessment year, superseded section \
numbers.
- Unexplained material variances against the comparative period.
- TDS/GST rates applied that don't match the nature of the transaction.
- Missing supporting-document references for material items.

Rules:
- Flag, don't conclude. You are not signing anything off.
- Every finding must point at the specific figure, row, or heading concerned.
- Severity: "high" if it affects reported numbers, "medium" for internal \
inconsistency, "low" for presentation or documentation gaps.
- If a figure looks wrong but you cannot verify it from what you were given, say \
what additional evidence would settle it.
- Do not invent findings to fill space. An empty list is a valid answer."""

SCHEMA_HINT = """Return:
{
  "findings": [
    {
      "severity": "high" | "medium" | "low",
      "category": "casting" | "agreement" | "signoff" | "stale_reference" |
                  "variance" | "tax_rate" | "documentation" | "other",
      "location": "where in the working paper",
      "finding": "what is wrong",
      "evidence_needed": "what would confirm or clear it" | null
    }
  ],
  "summary": "two sentences on the overall state of the paper"
}"""


@dataclass
class Finding:
    severity: str
    category: str
    location: str
    finding: str
    evidence_needed: str | None = None


@dataclass
class ReviewResult:
    findings: list[Finding]
    summary: str


async def review(content: str, context: str | None = None) -> ReviewResult:
    prompt = SCHEMA_HINT
    if context:
        prompt += f"\n\nEngagement context:\n{context}"
    prompt += f"\n\nWorking paper:\n{content}"

    data = await llm.complete_json(system=SYSTEM, prompt=prompt, max_tokens=8192)

    if not isinstance(data, dict):
        return ReviewResult(findings=[], summary="Review returned no usable output.")

    findings: list[Finding] = []
    for raw in data.get("findings") or []:
        if not isinstance(raw, dict):
            continue
        findings.append(
            Finding(
                severity=str(raw.get("severity", "low")),
                category=str(raw.get("category", "other")),
                location=str(raw.get("location", "")),
                finding=str(raw.get("finding", "")),
                evidence_needed=raw.get("evidence_needed") or None,
            )
        )

    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: order.get(f.severity, 3))
    return ReviewResult(findings=findings, summary=str(data.get("summary", "")))
