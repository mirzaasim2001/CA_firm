"""Tests for invoice validation.

These are the checks that make model-extracted invoice data safe to build a
purchase register from. They catch both a misread by the model and a genuine
error on the supplier's invoice - a CA needs to know about either before
claiming ITC.
"""

import pytest

from app.ai.documents import (
    ExtractedInvoice,
    state_of,
    summarise,
    validate,
    validate_gstin,
)

# Real-format GSTINs with correct check digits.
VALID_GSTIN = "27AAPFU0939F1ZV"
VALID_GSTIN_KA = "29AAGCB7383J1Z4"


# --------------------------------------------------------- GSTIN checks


def test_valid_gstin_passes():
    ok, reason = validate_gstin(VALID_GSTIN)
    assert ok and reason is None


def test_gstin_with_wrong_check_digit_is_rejected():
    # Last character is the checksum; changing it must be detected.
    bad = VALID_GSTIN[:-1] + ("A" if VALID_GSTIN[-1] != "A" else "B")
    ok, reason = validate_gstin(bad)
    assert not ok
    assert "check digit" in reason


def test_gstin_with_a_typo_in_the_pan_is_rejected():
    # A single transposed character invalidates the checksum - which is exactly
    # the class of error we need caught before filing.
    bad = "27AAPFU0939F1ZX"
    ok, _ = validate_gstin(bad)
    assert not ok


@pytest.mark.parametrize(
    "value,fragment",
    [
        (None, "missing"),
        ("", "missing"),
        ("27AAPFU0939F1Z", "wrong length"),
        ("27AAPFU0939F1ZVX", "wrong length"),
        ("2XAAPFU0939F1ZV", "pattern"),
        ("99AAPFU0939F1ZV", "state code"),
    ],
)
def test_malformed_gstins_are_rejected_with_a_reason(value, fragment):
    ok, reason = validate_gstin(value)
    assert not ok
    assert fragment in reason


def test_gstin_is_case_and_space_insensitive():
    assert validate_gstin(f" {VALID_GSTIN.lower()} ")[0]


def test_state_is_derived_from_the_gstin_prefix():
    assert state_of(VALID_GSTIN) == "Maharashtra"
    assert state_of(VALID_GSTIN_KA) == "Karnataka"
    assert state_of(None) is None


# ------------------------------------------------------ invoice checks


def clean_invoice(**kw) -> ExtractedInvoice:
    """An intra-state invoice that foots exactly: 100000 + 9000 + 9000."""
    base = dict(
        source_file="inv.pdf",
        gstin=VALID_GSTIN,
        invoice_no="INV/2026-27/001",
        invoice_date="2026-07-05",
        taxable_value=100000.0,
        cgst=9000.0,
        sgst=9000.0,
        total_value=118000.0,
        place_of_supply="Maharashtra",
    )
    base.update(kw)
    from datetime import date

    if isinstance(base["invoice_date"], str):
        base["invoice_date"] = date.fromisoformat(base["invoice_date"])
    return ExtractedInvoice(**base)


def test_a_correct_invoice_has_no_issues():
    invoice = clean_invoice()
    validate(invoice)
    assert invoice.issues == []
    assert invoice.ok


def test_invoice_that_does_not_foot_is_flagged():
    # Tax-inclusive value wrongly recorded as taxable value - the single most
    # common real-world error in a purchase register.
    invoice = clean_invoice(taxable_value=118000.0)
    validate(invoice)
    assert any("does not foot" in i.lower() for i in invoice.issues)


def test_footing_tolerates_a_rupee_of_rounding():
    invoice = clean_invoice(total_value=118001.0)
    validate(invoice)
    assert not any("foot" in i.lower() for i in invoice.issues)


def test_both_cgst_and_igst_is_flagged():
    invoice = clean_invoice(igst=18000.0, total_value=136000.0)
    validate(invoice)
    assert any("not both" in i for i in invoice.issues)


def test_unequal_cgst_and_sgst_is_flagged():
    invoice = clean_invoice(cgst=9000.0, sgst=8000.0, total_value=117000.0)
    validate(invoice)
    assert any("should be equal" in i for i in invoice.issues)


def test_missing_gstin_is_flagged_as_blocking_itc():
    invoice = clean_invoice(gstin=None)
    validate(invoice)
    assert any("ITC" in i for i in invoice.issues)


def test_missing_invoice_number_and_date_are_flagged():
    invoice = clean_invoice(invoice_no=None, invoice_date=None)
    validate(invoice)
    assert any("Invoice number missing" in i for i in invoice.issues)
    assert any("Invoice date missing" in i for i in invoice.issues)


def test_intra_state_tax_with_out_of_state_supply_is_flagged():
    # Supplier in Maharashtra (27) charging CGST/SGST on a Karnataka supply
    # should have charged IGST - an ITC problem worth catching.
    invoice = clean_invoice(place_of_supply="Karnataka")
    validate(invoice)
    assert any("IGST may apply" in i for i in invoice.issues)


def test_valid_inter_state_invoice_passes():
    invoice = clean_invoice(
        cgst=None, sgst=None, igst=18000.0, place_of_supply="Karnataka"
    )
    validate(invoice)
    assert invoice.issues == []


def test_total_tax_sums_all_heads():
    invoice = clean_invoice(cgst=9000.0, sgst=9000.0, cess=500.0)
    assert invoice.total_tax == 18500.0


# ----------------------------------------------------------- summary


def test_summary_totals_and_splits_clean_from_flagged():
    good = clean_invoice()
    validate(good)
    bad = clean_invoice(taxable_value=118000.0)
    validate(bad)

    result = summarise([good, bad])
    assert result["invoices"] == 2
    assert result["clean"] == 1
    assert result["with_issues"] == 1
    assert result["taxable_value"] == 218000.0
    assert result["total_tax"] == 36000.0


def test_summary_of_empty_batch_is_zeroed_not_an_error():
    result = summarise([])
    assert result["invoices"] == 0
    assert result["taxable_value"] == 0


def test_as_row_flags_rows_needing_review():
    invoice = clean_invoice(taxable_value=118000.0)
    validate(invoice)
    row = invoice.as_row()
    assert row["_flag"] is True
    assert row["issues"]
    assert row["state"] == "Maharashtra"
    assert row["reverse_charge"] == "No"


def test_as_row_of_a_clean_invoice_is_not_flagged():
    invoice = clean_invoice()
    validate(invoice)
    assert invoice.as_row()["_flag"] is False


# ------------------------------------------------- checksum conformance


GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def official_check_digit(first14: str) -> str:
    """The GSTN-documented algorithm, written independently.

    Iterates right-to-left with the factor starting at 2, which is how the spec
    describes it. `validate_gstin` walks left-to-right instead - equivalent only
    because the string is an even length and a sum is order-independent. This
    test is what proves that equivalence rather than assuming it.
    """
    factor, total, mod = 2, 0, 36
    for i in range(len(first14) - 1, -1, -1):
        digit = factor * GSTIN_CHARSET.index(first14[i])
        factor = 1 if factor == 2 else 2
        total += digit // mod + digit % mod
    return GSTIN_CHARSET[(mod - total % mod) % mod]


def test_both_valid_reference_gstins_pass():
    assert validate_gstin(VALID_GSTIN)[0]
    assert validate_gstin(VALID_GSTIN_KA)[0]


def test_validator_matches_the_official_algorithm_on_many_inputs():
    import random

    random.seed(11)
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    checked = 0
    for _ in range(500):
        state = f"{random.randint(1, 24):02d}"
        pan = (
            "".join(random.choice(letters) for _ in range(5))
            + f"{random.randint(0, 9999):04d}"
            + random.choice(letters)
        )
        prefix = state + pan + random.choice("123456789ABC") + "Z"
        gstin = prefix + official_check_digit(prefix)
        ok, reason = validate_gstin(gstin)
        assert ok, f"{gstin} should be valid, got: {reason}"
        checked += 1
    assert checked == 500


def test_any_single_character_change_breaks_the_checksum():
    # The whole point of a check digit: a one-character typo must not slip past.
    survived = []
    for pos in range(14):
        for replacement in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            if replacement == VALID_GSTIN[pos]:
                continue
            candidate = VALID_GSTIN[:pos] + replacement + VALID_GSTIN[pos + 1:]
            if validate_gstin(candidate)[0]:
                survived.append(candidate)
    assert survived == [], f"typos not detected: {survived[:5]}"
