"""Statutory compliance calendar for Indian practice.

Given a client profile, emit every filing obligation and its statutory due date
across a date window. This is the engine the whole workbench is built around: a
solo practitioner's day is driven by what falls due, for whom, when.

IMPORTANT - due dates move. CBIC and CBDT extend deadlines by circular several
times a year, and some dates (ROC forms) hang off the actual AGM date rather off
a fixed calendar. The dates here are the *statutory* baseline. Every generated
filing stores `statutory_due_date` separately from the effective `due_date` so an
extension can be recorded without losing what the law originally said.

Nothing here reads the database or the network - it is pure functions over a
profile, which is what makes it testable and what makes it the piece worth
getting right.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Callable

from .periods import (
    Frequency,
    Period,
    annual_period,
    assessment_year_start,
    fy_range,
    months_in_fy,
    nth_of_following_month,
    quarters_in_fy,
)


class Category(str, Enum):
    GST = "gst"
    TDS = "tds"
    INCOME_TAX = "income_tax"
    ROC = "roc"
    PAYROLL = "payroll"


class GstScheme(str, Enum):
    REGULAR_MONTHLY = "regular_monthly"
    QRMP = "qrmp"
    COMPOSITION = "composition"
    UNREGISTERED = "unregistered"


class Entity(str, Enum):
    INDIVIDUAL = "individual"
    HUF = "huf"
    PARTNERSHIP = "partnership"
    LLP = "llp"
    PRIVATE_LIMITED = "private_limited"
    PUBLIC_LIMITED = "public_limited"
    TRUST = "trust"
    SOCIETY = "society"
    AOP_BOI = "aop_boi"


COMPANIES = {Entity.PRIVATE_LIMITED, Entity.PUBLIC_LIMITED}


@dataclass(frozen=True)
class ClientProfile:
    """Everything the calendar needs to decide what a client must file."""

    entity: Entity = Entity.INDIVIDUAL
    gst_registered: bool = False
    gst_scheme: GstScheme = GstScheme.UNREGISTERED
    gst_state_group: str | None = None
    """'X' or 'Y'. QRMP GSTR-3B is staggered: group X on the 22nd, Y on the 24th."""
    deducts_tds: bool = False
    tax_audit: bool = False
    transfer_pricing: bool = False
    has_payroll: bool = False

    @property
    def is_company(self) -> bool:
        return self.entity in COMPANIES

    @property
    def is_llp(self) -> bool:
        return self.entity is Entity.LLP


@dataclass(frozen=True)
class Obligation:
    code: str
    name: str
    category: Category
    frequency: Frequency
    form: str
    """The statutory form or challan, e.g. 'GSTR-3B', 'ITR', 'AOC-4'."""
    applies: Callable[[ClientProfile], bool]
    due_date: Callable[[Period, ClientProfile], date]
    optional: bool = False
    """True for filings that are available but not mandatory (e.g. IFF)."""
    note: str = ""


@dataclass(frozen=True)
class GeneratedFiling:
    obligation: Obligation
    period: Period
    due_date: date

    @property
    def code(self) -> str:
        return self.obligation.code


# --------------------------------------------------------------------- GST

def _qrmp_3b_day(profile: ClientProfile) -> int:
    # Group X (mostly southern/western states) files on the 22nd, group Y on the
    # 24th. Default to the later date when the group is unknown - being early is
    # harmless, being late is a penalty.
    return 22 if (profile.gst_state_group or "").upper() == "X" else 24


GST_OBLIGATIONS: list[Obligation] = [
    Obligation(
        code="GSTR1_M",
        name="GSTR-1 (outward supplies)",
        category=Category.GST,
        frequency=Frequency.MONTHLY,
        form="GSTR-1",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.REGULAR_MONTHLY,
        due_date=lambda period, p: nth_of_following_month(period.end, 11),
    ),
    Obligation(
        code="GSTR3B_M",
        name="GSTR-3B (summary return & tax payment)",
        category=Category.GST,
        frequency=Frequency.MONTHLY,
        form="GSTR-3B",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.REGULAR_MONTHLY,
        due_date=lambda period, p: nth_of_following_month(period.end, 20),
    ),
    Obligation(
        code="GSTR1_Q",
        name="GSTR-1 (quarterly, QRMP)",
        category=Category.GST,
        frequency=Frequency.QUARTERLY,
        form="GSTR-1",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.QRMP,
        due_date=lambda period, p: nth_of_following_month(period.end, 13),
    ),
    Obligation(
        code="GSTR3B_Q",
        name="GSTR-3B (quarterly, QRMP)",
        category=Category.GST,
        frequency=Frequency.QUARTERLY,
        form="GSTR-3B",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.QRMP,
        due_date=lambda period, p: nth_of_following_month(period.end, _qrmp_3b_day(p)),
        note="Due date staggered by state group: X = 22nd, Y = 24th.",
    ),
    Obligation(
        code="GST_PMT06",
        name="PMT-06 (QRMP monthly tax payment)",
        category=Category.GST,
        frequency=Frequency.MONTHLY,
        form="PMT-06",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.QRMP,
        due_date=lambda period, p: nth_of_following_month(period.end, 25),
        note="Payable for the first two months of each quarter.",
    ),
    Obligation(
        code="GST_IFF",
        name="IFF (invoice furnishing facility)",
        category=Category.GST,
        frequency=Frequency.MONTHLY,
        form="IFF",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.QRMP,
        due_date=lambda period, p: nth_of_following_month(period.end, 13),
        optional=True,
        note="Optional; only for B2B invoices in months 1 and 2 of a quarter.",
    ),
    Obligation(
        code="GST_CMP08",
        name="CMP-08 (composition quarterly statement)",
        category=Category.GST,
        frequency=Frequency.QUARTERLY,
        form="CMP-08",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.COMPOSITION,
        due_date=lambda period, p: nth_of_following_month(period.end, 18),
    ),
    Obligation(
        code="GSTR4",
        name="GSTR-4 (composition annual return)",
        category=Category.GST,
        frequency=Frequency.ANNUAL,
        form="GSTR-4",
        applies=lambda p: p.gst_registered and p.gst_scheme is GstScheme.COMPOSITION,
        due_date=lambda period, p: date(period.fy + 1, 6, 30),
    ),
    Obligation(
        code="GSTR9",
        name="GSTR-9 (annual return)",
        category=Category.GST,
        frequency=Frequency.ANNUAL,
        form="GSTR-9",
        applies=lambda p: p.gst_registered
        and p.gst_scheme in (GstScheme.REGULAR_MONTHLY, GstScheme.QRMP),
        due_date=lambda period, p: date(period.fy + 1, 12, 31),
        note="Turnover thresholds apply; verify applicability per client.",
    ),
    Obligation(
        code="GSTR9C",
        name="GSTR-9C (reconciliation statement)",
        category=Category.GST,
        frequency=Frequency.ANNUAL,
        form="GSTR-9C",
        applies=lambda p: p.gst_registered
        and p.tax_audit
        and p.gst_scheme in (GstScheme.REGULAR_MONTHLY, GstScheme.QRMP),
        due_date=lambda period, p: date(period.fy + 1, 12, 31),
        note="Required above the turnover threshold (currently Rs 5 crore).",
    ),
]

# --------------------------------------------------------------------- TDS

_TDS_RETURN_DUE = {1: (7, 31), 2: (10, 31), 3: (1, 31), 4: (5, 31)}
"""Quarter -> (month, day) of the TDS return due date. Q3 and Q4 fall in the
next calendar year; Q4 is 31 May, not the 31st of the following month."""


def _tds_return_due(period: Period, _p: ClientProfile) -> date:
    month, day = _TDS_RETURN_DUE[period.index]
    # Q1 (Jul) and Q2 (Oct) land in the FY's own calendar year; Q3 (Jan) and
    # Q4 (May) land in the next one.
    year = period.fy if period.index <= 2 else period.fy + 1
    return date(year, month, day)


def _tds_payment_due(period: Period, _p: ClientProfile) -> date:
    # March TDS gets until 30 April; every other month is the 7th of the next.
    if period.end.month == 3:
        return date(period.end.year, 4, 30)
    return nth_of_following_month(period.end, 7)


TDS_OBLIGATIONS: list[Obligation] = [
    Obligation(
        code="TDS_PAYMENT",
        name="TDS/TCS deposit",
        category=Category.TDS,
        frequency=Frequency.MONTHLY,
        form="Challan 281",
        applies=lambda p: p.deducts_tds,
        due_date=_tds_payment_due,
        note="7th of the following month; March deductions get until 30 April.",
    ),
    Obligation(
        code="TDS_RETURN",
        name="TDS return (24Q/26Q/27Q)",
        category=Category.TDS,
        frequency=Frequency.QUARTERLY,
        form="24Q / 26Q / 27Q",
        applies=lambda p: p.deducts_tds,
        due_date=_tds_return_due,
    ),
    Obligation(
        code="TDS_CERT_16A",
        name="Form 16A issue",
        category=Category.TDS,
        frequency=Frequency.QUARTERLY,
        form="Form 16A",
        applies=lambda p: p.deducts_tds,
        # 15 days after the return due date.
        due_date=lambda period, p: _add_days(_tds_return_due(period, p), 15),
    ),
    Obligation(
        code="TDS_CERT_16",
        name="Form 16 issue (salary)",
        category=Category.TDS,
        frequency=Frequency.ANNUAL,
        form="Form 16",
        applies=lambda p: p.deducts_tds and p.has_payroll,
        due_date=lambda period, p: date(period.fy + 1, 6, 15),
    ),
]


def _add_days(d: date, n: int) -> date:
    from datetime import timedelta

    return d + timedelta(days=n)


# -------------------------------------------------------------- income tax

_ADVANCE_TAX_MONTH = {1: 6, 2: 9, 3: 12, 4: 3}
"""Quarter -> month of the instalment. Note these fall *within* the FY."""


def _advance_tax_due(period: Period, _p: ClientProfile) -> date:
    month = _ADVANCE_TAX_MONTH[period.index]
    year = period.fy if month >= 4 else period.fy + 1
    return date(year, month, 15)


_ADVANCE_TAX_PCT = {1: 15, 2: 45, 3: 75, 4: 100}


INCOME_TAX_OBLIGATIONS: list[Obligation] = [
    Obligation(
        code="ADVANCE_TAX",
        name="Advance tax instalment",
        category=Category.INCOME_TAX,
        frequency=Frequency.QUARTERLY,
        form="Challan 280",
        applies=lambda p: True,
        due_date=_advance_tax_due,
        note="Cumulative: 15% by 15 Jun, 45% by 15 Sep, 75% by 15 Dec, 100% by 15 Mar.",
    ),
    Obligation(
        code="TAX_AUDIT",
        name="Tax audit report (3CA/3CB-3CD)",
        category=Category.INCOME_TAX,
        frequency=Frequency.ANNUAL,
        form="Form 3CD",
        applies=lambda p: p.tax_audit,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 9, 30),
    ),
    Obligation(
        code="FORM_3CEB",
        name="Transfer pricing report",
        category=Category.INCOME_TAX,
        frequency=Frequency.ANNUAL,
        form="Form 3CEB",
        applies=lambda p: p.transfer_pricing,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 10, 31),
    ),
    Obligation(
        code="ITR",
        name="Income tax return",
        category=Category.INCOME_TAX,
        frequency=Frequency.ANNUAL,
        form="ITR",
        applies=lambda p: True,
        due_date=lambda period, p: date(
            assessment_year_start(period.fy),
            11 if p.transfer_pricing else (10 if p.tax_audit else 7),
            30 if p.transfer_pricing else 31,
        ),
        note="31 Jul non-audit, 31 Oct audit cases, 30 Nov with transfer pricing.",
    ),
    Obligation(
        code="ITR_BELATED",
        name="Belated / revised return deadline",
        category=Category.INCOME_TAX,
        frequency=Frequency.ANNUAL,
        form="ITR",
        applies=lambda p: True,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 12, 31),
        optional=True,
        note="Last date to file belated or revise; not an obligation by itself.",
    ),
]

# --------------------------------------------------------------------- ROC

ROC_OBLIGATIONS: list[Obligation] = [
    Obligation(
        code="ROC_AOC4",
        name="AOC-4 (financial statements)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="AOC-4",
        applies=lambda p: p.is_company,
        # 30 days from the AGM; assumes the AGM is held on its own 30 Sep deadline.
        due_date=lambda period, p: date(assessment_year_start(period.fy), 10, 30),
        note="Actually 30 days from the AGM. Adjust if the AGM was held earlier.",
    ),
    Obligation(
        code="ROC_MGT7",
        name="MGT-7/7A (annual return)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="MGT-7",
        applies=lambda p: p.is_company,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 11, 29),
        note="60 days from the AGM. Adjust if the AGM was held earlier.",
    ),
    Obligation(
        code="ROC_ADT1",
        name="ADT-1 (auditor appointment)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="ADT-1",
        applies=lambda p: p.is_company,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 10, 15),
        optional=True,
        note="Only in years an auditor is appointed or reappointed.",
    ),
    Obligation(
        code="ROC_DPT3",
        name="DPT-3 (return of deposits)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="DPT-3",
        applies=lambda p: p.is_company,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 6, 30),
    ),
    Obligation(
        code="ROC_DIR3KYC",
        name="DIR-3 KYC (director KYC)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="DIR-3 KYC",
        applies=lambda p: p.is_company or p.is_llp,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 9, 30),
    ),
    Obligation(
        code="LLP_FORM11",
        name="LLP Form 11 (annual return)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="Form 11",
        applies=lambda p: p.is_llp,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 5, 30),
    ),
    Obligation(
        code="LLP_FORM8",
        name="LLP Form 8 (statement of account & solvency)",
        category=Category.ROC,
        frequency=Frequency.ANNUAL,
        form="Form 8",
        applies=lambda p: p.is_llp,
        due_date=lambda period, p: date(assessment_year_start(period.fy), 10, 30),
    ),
]

# ----------------------------------------------------------------- payroll

PAYROLL_OBLIGATIONS: list[Obligation] = [
    Obligation(
        code="PF_ESI",
        name="PF & ESI contribution",
        category=Category.PAYROLL,
        frequency=Frequency.MONTHLY,
        form="ECR / ESIC challan",
        applies=lambda p: p.has_payroll,
        due_date=lambda period, p: nth_of_following_month(period.end, 15),
    ),
]


ALL_OBLIGATIONS: list[Obligation] = [
    *GST_OBLIGATIONS,
    *TDS_OBLIGATIONS,
    *INCOME_TAX_OBLIGATIONS,
    *ROC_OBLIGATIONS,
    *PAYROLL_OBLIGATIONS,
]

BY_CODE: dict[str, Obligation] = {o.code: o for o in ALL_OBLIGATIONS}


# -------------------------------------------------------------- generation

_PERIODS_FOR = {
    Frequency.MONTHLY: months_in_fy,
    Frequency.QUARTERLY: quarters_in_fy,
    Frequency.ANNUAL: lambda fy: [annual_period(fy)],
}


def generate(
    profile: ClientProfile,
    from_date: date,
    to_date: date,
    *,
    include_optional: bool = True,
) -> list[GeneratedFiling]:
    """Every filing due between ``from_date`` and ``to_date`` inclusive.

    The window filters on the *due* date, not the period, because that is what a
    practitioner plans around. An FY 2025-26 annual return due in Dec 2026 shows
    up in a Dec 2026 window even though its period is long past.
    """
    if from_date > to_date:
        raise ValueError("from_date must not be after to_date")

    out: list[GeneratedFiling] = []

    # Widen the FY sweep either side: annual returns fall due up to ~21 months
    # after their period starts, and advance tax falls due inside its own FY.
    years = fy_range(from_date, to_date)
    candidate_years = range(min(years) - 2, max(years) + 1)

    for obligation in ALL_OBLIGATIONS:
        if obligation.optional and not include_optional:
            continue
        if not obligation.applies(profile):
            continue

        for fy in candidate_years:
            for period in _PERIODS_FOR[obligation.frequency](fy):
                if not _period_applies(obligation, period, profile):
                    continue
                due = obligation.due_date(period, profile)
                if from_date <= due <= to_date:
                    out.append(GeneratedFiling(obligation, period, due))

    out.sort(key=lambda f: (f.due_date, f.obligation.category.value, f.obligation.code))
    return out


def _period_applies(obligation: Obligation, period: Period, _p: ClientProfile) -> bool:
    """Filter periods an obligation doesn't cover despite matching frequency."""
    # PMT-06 and IFF only exist for the first two months of a QRMP quarter; the
    # third month is settled by the quarterly GSTR-3B instead.
    if obligation.code in ("GST_PMT06", "GST_IFF"):
        return period.end.month % 3 != 0
    return True


def describe(profile: ClientProfile) -> list[Obligation]:
    """Which obligations a client is subject to, ignoring dates."""
    return [o for o in ALL_OBLIGATIONS if o.applies(profile)]


def advance_tax_percentage(quarter_index: int) -> int:
    """Cumulative percentage of estimated liability due by each instalment."""
    return _ADVANCE_TAX_PCT[quarter_index]
