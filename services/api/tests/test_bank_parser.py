"""Tests for the deterministic parts of the bank parser.

No model involved - these cover the balance check and the direction repair,
which are exactly the guards that make model output safe to rely on.
"""

from datetime import date

import pytest

from app.ai.bank_parser import (
    ParsedTransaction,
    check_balances,
    repair_direction_from_balances,
    _mask,
)


def txn(i, debit=None, credit=None, balance=None):
    return ParsedTransaction(
        row_index=i,
        txn_date=date(2026, 7, i + 1),
        value_date=None,
        description=f"row {i}",
        reference_no=None,
        debit=debit,
        credit=credit,
        balance=balance,
    )


# ------------------------------------------------------- direction repair


def test_repairs_credits_misfiled_as_debits():
    # The exact failure a small local model produces: every amount in `debit`,
    # but the balance column still rising and falling correctly.
    rows = [
        txn(0, debit=2500, balance=122500),   # genuine debit
        txn(1, debit=75000, balance=197500),  # actually a credit
        txn(2, debit=18000, balance=179500),  # genuine debit
        txn(3, debit=42000, balance=221500),  # actually a credit
    ]
    fixed = repair_direction_from_balances(125000.0, rows)

    assert fixed == 2
    assert (rows[0].debit, rows[0].credit) == (2500, None)
    assert (rows[1].debit, rows[1].credit) == (None, 75000)
    assert (rows[2].debit, rows[2].credit) == (18000, None)
    assert (rows[3].debit, rows[3].credit) == (None, 42000)


def test_repair_makes_the_statement_foot():
    rows = [
        txn(0, debit=2500, balance=122500),
        txn(1, debit=75000, balance=197500),
    ]
    assert check_balances(125000.0, 197500.0, rows)[0] is False
    repair_direction_from_balances(125000.0, rows)
    assert check_balances(125000.0, 197500.0, rows)[0] is True


def test_repair_leaves_correct_rows_untouched():
    rows = [txn(0, debit=2500, balance=122500), txn(1, credit=75000, balance=197500)]
    assert repair_direction_from_balances(125000.0, rows) == 0


def test_repair_does_not_touch_a_row_whose_amount_disagrees():
    # Amount and balance movement disagree - a real extraction error, which must
    # survive to the balance check rather than being silently "fixed".
    rows = [txn(0, debit=999, balance=122500)]
    assert repair_direction_from_balances(125000.0, rows) == 0
    assert rows[0].debit == 999


def test_repair_marks_what_it_changed():
    rows = [txn(0, debit=75000, balance=200000)]
    repair_direction_from_balances(125000.0, rows)
    assert "_repaired" in rows[0].raw


def test_repair_skips_rows_without_a_balance():
    rows = [txn(0, debit=5000, balance=None), txn(1, debit=5000, balance=None)]
    assert repair_direction_from_balances(125000.0, rows) == 0


def test_repair_without_opening_balance_starts_from_first_row():
    rows = [txn(0, debit=1000, balance=120000), txn(1, debit=5000, balance=125000)]
    # First row can't be judged with no opening figure; second one can.
    assert repair_direction_from_balances(None, rows) == 1
    assert rows[1].credit == 5000


# --------------------------------------------------------- balance check


def test_balance_check_passes_when_rows_foot():
    rows = [txn(0, debit=2500, balance=122500), txn(1, credit=1000, balance=123500)]
    ok, note = check_balances(125000.0, 123500.0, rows)
    assert ok is True and note is None


def test_balance_check_fails_and_quantifies_the_gap():
    rows = [txn(0, debit=2500, balance=122500)]
    ok, note = check_balances(125000.0, 999999.0, rows)
    assert ok is False
    assert "out by" in note


def test_balance_check_tolerates_a_rupee_of_rounding():
    rows = [txn(0, debit=2500, balance=122500)]
    assert check_balances(125000.0, 122499.5, rows)[0] is True


@pytest.mark.parametrize(
    "opening,closing", [(None, 100.0), (100.0, None), (None, None)]
)
def test_balance_check_is_inconclusive_without_both_ends(opening, closing):
    ok, note = check_balances(opening, closing, [txn(0, debit=1, balance=1)])
    assert ok is None and note


def test_balance_check_inconclusive_with_no_rows():
    ok, note = check_balances(100.0, 200.0, [])
    assert ok is None and "No transactions" in note


# ------------------------------------------------------- account masking


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("50100234567890", "XXXX7890"),
        ("XXXX1234", "XXXX1234"),
        ("1234", "1234"),
        (None, None),
    ],
)
def test_account_numbers_are_always_masked(raw, expected):
    # Belt and braces: a full account number must never be persisted even if the
    # model echoes one back.
    assert _mask(raw) == expected
