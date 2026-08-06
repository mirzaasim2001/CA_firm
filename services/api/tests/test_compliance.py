"""Tests for the statutory calendar.

Focused on the rules that are easy to get wrong: financial-year boundaries,
the TDS quarters that don't follow the obvious pattern, advance tax falling
inside its own FY, and QRMP's state-staggered due date.
"""

from datetime import date

import pytest

from app.domain import compliance as C
from app.domain.periods import (
    Frequency,
    annual_period,
    fy_key,
    fy_start_year,
    months_in_fy,
    nth_of_following_month,
    quarter_period,
    quarters_in_fy,
)

# --------------------------------------------------------------- periods


def test_fy_boundary():
    assert fy_start_year(date(2026, 3, 31)) == 2025
    assert fy_start_year(date(2026, 4, 1)) == 2026
    assert fy_key(2026) == "FY2026-27"


def test_fy_has_twelve_months_starting_april():
    months = months_in_fy(2026)
    assert len(months) == 12
    assert months[0].start == date(2026, 4, 1)
    assert months[-1].start == date(2027, 3, 1)
    assert months[-1].end == date(2027, 3, 31)


def test_quarters_are_fy_aligned():
    q1 = quarter_period(2026, 1)
    assert (q1.start, q1.end) == (date(2026, 4, 1), date(2026, 6, 30))
    q4 = quarter_period(2026, 4)
    # Q4 spans into the next calendar year.
    assert (q4.start, q4.end) == (date(2027, 1, 1), date(2027, 3, 31))


def test_annual_period_spans_april_to_march():
    p = annual_period(2026)
    assert (p.start, p.end) == (date(2026, 4, 1), date(2027, 3, 31))


def test_nth_of_following_month_crosses_year_end():
    assert nth_of_following_month(date(2026, 12, 31), 11) == date(2027, 1, 11)


def test_nth_of_following_month_from_short_month():
    assert nth_of_following_month(date(2027, 2, 28), 20) == date(2027, 3, 20)


# ------------------------------------------------------------------- GST

REGULAR = C.ClientProfile(
    gst_registered=True, gst_scheme=C.GstScheme.REGULAR_MONTHLY
)


def _due(profile, code, start, end):
    """All due dates for one obligation code in a window."""
    return [
        f.due_date
        for f in C.generate(profile, start, end)
        if f.code == code
    ]


def test_gstr1_monthly_is_11th_of_following_month():
    # August 2026 return -> 11 September 2026
    due = _due(REGULAR, "GSTR1_M", date(2026, 9, 1), date(2026, 9, 30))
    assert due == [date(2026, 9, 11)]


def test_gstr3b_monthly_is_20th_of_following_month():
    due = _due(REGULAR, "GSTR3B_M", date(2026, 9, 1), date(2026, 9, 30))
    assert due == [date(2026, 9, 20)]


@pytest.mark.parametrize(
    "group,expected_day",
    [("X", 22), ("Y", 24), (None, 24)],  # unknown group defaults to the later date
)
def test_qrmp_gstr3b_is_staggered_by_state_group(group, expected_day):
    profile = C.ClientProfile(
        gst_registered=True, gst_scheme=C.GstScheme.QRMP, gst_state_group=group
    )
    # Q2 FY2026-27 = Jul-Sep 2026, due in October.
    due = _due(profile, "GSTR3B_Q", date(2026, 10, 1), date(2026, 10, 31))
    assert due == [date(2026, 10, expected_day)]


def test_qrmp_pmt06_skips_the_third_month_of_each_quarter():
    profile = C.ClientProfile(gst_registered=True, gst_scheme=C.GstScheme.QRMP)
    # FY2026-27's eight PMT-06 payments fall due 25 May 2026 - 25 Mar 2027.
    # Eight, not twelve: quarter-end months settle via the quarterly GSTR-3B.
    due = _due(profile, "GST_PMT06", date(2026, 4, 1), date(2027, 3, 31))
    assert len(due) == 8
    # September is a quarter end, so there is no PMT-06 due in October.
    assert date(2026, 10, 25) not in due


def test_monthly_filer_gets_no_quarterly_gst_returns():
    codes = {f.code for f in C.generate(REGULAR, date(2026, 4, 1), date(2027, 3, 31))}
    assert "GSTR3B_Q" not in codes
    assert "GST_CMP08" not in codes


def test_composition_dealer_files_cmp08_not_gstr3b():
    profile = C.ClientProfile(
        gst_registered=True, gst_scheme=C.GstScheme.COMPOSITION
    )
    codes = {f.code for f in C.generate(profile, date(2026, 4, 1), date(2027, 3, 31))}
    assert "GST_CMP08" in codes
    assert "GSTR3B_M" not in codes and "GSTR3B_Q" not in codes


def test_gstr9_is_31_december_after_fy_end():
    # FY 2026-27 annual return -> 31 Dec 2027
    due = _due(REGULAR, "GSTR9", date(2027, 12, 1), date(2027, 12, 31))
    assert due == [date(2027, 12, 31)]


def test_unregistered_client_has_no_gst_obligations():
    profile = C.ClientProfile(gst_registered=False)
    cats = {f.obligation.category for f in C.generate(profile, date(2026, 4, 1), date(2027, 3, 31))}
    assert C.Category.GST not in cats


# ------------------------------------------------------------------- TDS

DEDUCTOR = C.ClientProfile(deducts_tds=True)


def test_tds_payment_is_7th_of_following_month():
    due = _due(DEDUCTOR, "TDS_PAYMENT", date(2026, 9, 1), date(2026, 9, 30))
    assert due == [date(2026, 9, 7)]


def test_march_tds_payment_gets_until_30_april():
    # The exception that catches people out.
    due = _due(DEDUCTOR, "TDS_PAYMENT", date(2027, 4, 1), date(2027, 4, 30))
    assert due == [date(2027, 4, 30)]


def test_tds_return_quarter_due_dates():
    # FY2026-27: Q1 31 Jul 26, Q2 31 Oct 26, Q3 31 Jan 27, Q4 31 May 27.
    due = _due(DEDUCTOR, "TDS_RETURN", date(2026, 7, 1), date(2027, 5, 31))
    assert due == [
        date(2026, 7, 31),
        date(2026, 10, 31),
        date(2027, 1, 31),
        date(2027, 5, 31),
    ]


def test_form_16a_is_15_days_after_the_return():
    due = _due(DEDUCTOR, "TDS_CERT_16A", date(2026, 8, 1), date(2026, 8, 31))
    assert due == [date(2026, 8, 15)]


# ------------------------------------------------------------ income tax

def test_advance_tax_instalments_fall_inside_their_own_fy():
    profile = C.ClientProfile()
    due = _due(profile, "ADVANCE_TAX", date(2026, 4, 1), date(2027, 3, 31))
    assert due == [
        date(2026, 6, 15),
        date(2026, 9, 15),
        date(2026, 12, 15),
        date(2027, 3, 15),
    ]


def test_advance_tax_cumulative_percentages():
    assert [C.advance_tax_percentage(q) for q in (1, 2, 3, 4)] == [15, 45, 75, 100]


@pytest.mark.parametrize(
    "profile,expected",
    [
        (C.ClientProfile(), date(2027, 7, 31)),
        (C.ClientProfile(tax_audit=True), date(2027, 10, 31)),
        (C.ClientProfile(transfer_pricing=True), date(2027, 11, 30)),
    ],
)
def test_itr_due_date_depends_on_audit_and_tp(profile, expected):
    # All for FY 2026-27, i.e. AY 2027-28.
    due = _due(profile, "ITR", date(2027, 4, 1), date(2028, 3, 31))
    assert due == [expected]


def test_tax_audit_report_precedes_the_return():
    profile = C.ClientProfile(tax_audit=True)
    filings = {
        f.code: f.due_date
        for f in C.generate(profile, date(2027, 4, 1), date(2028, 3, 31))
        if f.code in ("TAX_AUDIT", "ITR")
    }
    assert filings["TAX_AUDIT"] == date(2027, 9, 30)
    assert filings["TAX_AUDIT"] < filings["ITR"]


# ------------------------------------------------------------------- ROC

def test_company_gets_roc_forms_and_llp_does_not():
    company = C.ClientProfile(entity=C.Entity.PRIVATE_LIMITED)
    codes = {f.code for f in C.generate(company, date(2027, 4, 1), date(2028, 3, 31))}
    assert {"ROC_AOC4", "ROC_MGT7", "ROC_DPT3"} <= codes
    assert "LLP_FORM11" not in codes


def test_llp_gets_form_8_and_11():
    llp = C.ClientProfile(entity=C.Entity.LLP)
    due = {
        f.code: f.due_date
        for f in C.generate(llp, date(2027, 4, 1), date(2028, 3, 31))
        if f.code in ("LLP_FORM11", "LLP_FORM8")
    }
    assert due["LLP_FORM11"] == date(2027, 5, 30)
    assert due["LLP_FORM8"] == date(2027, 10, 30)


def test_individual_gets_no_roc_forms():
    codes = {
        f.obligation.category
        for f in C.generate(C.ClientProfile(), date(2026, 4, 1), date(2028, 3, 31))
    }
    assert C.Category.ROC not in codes


# ------------------------------------------------------------- generation

def test_window_filters_on_due_date_not_period():
    # A window containing only Dec 2027 still surfaces the FY2026-27 annual return.
    filings = C.generate(REGULAR, date(2027, 12, 1), date(2027, 12, 31))
    codes = {f.code for f in filings}
    assert "GSTR9" in codes
    assert all(date(2027, 12, 1) <= f.due_date <= date(2027, 12, 31) for f in filings)


def test_results_are_sorted_by_due_date():
    filings = C.generate(REGULAR, date(2026, 4, 1), date(2027, 3, 31))
    assert filings == sorted(filings, key=lambda f: f.due_date)


def test_optional_filings_can_be_excluded():
    profile = C.ClientProfile(gst_registered=True, gst_scheme=C.GstScheme.QRMP)
    window = (date(2026, 4, 1), date(2027, 3, 31))
    with_opt = {f.code for f in C.generate(profile, *window, include_optional=True)}
    without = {f.code for f in C.generate(profile, *window, include_optional=False)}
    assert "GST_IFF" in with_opt
    assert "GST_IFF" not in without


def test_period_keys_are_unique_per_obligation():
    # The DB has a UNIQUE(client, obligation, period_key) constraint, so a
    # collision here would mean silently dropped filings.
    profile = C.ClientProfile(
        entity=C.Entity.PRIVATE_LIMITED,
        gst_registered=True,
        gst_scheme=C.GstScheme.REGULAR_MONTHLY,
        deducts_tds=True,
        tax_audit=True,
        has_payroll=True,
    )
    filings = C.generate(profile, date(2026, 1, 1), date(2029, 12, 31))
    keys = [(f.code, f.period.key) for f in filings]
    assert len(keys) == len(set(keys))


def test_backwards_window_is_rejected():
    with pytest.raises(ValueError):
        C.generate(C.ClientProfile(), date(2027, 1, 1), date(2026, 1, 1))


def test_describe_lists_applicable_obligations_only():
    profile = C.ClientProfile(gst_registered=True, gst_scheme=C.GstScheme.REGULAR_MONTHLY)
    codes = {o.code for o in C.describe(profile)}
    assert "GSTR3B_M" in codes
    assert "TDS_RETURN" not in codes  # not a deductor
