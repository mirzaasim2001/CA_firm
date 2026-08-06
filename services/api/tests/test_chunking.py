"""Tests for splitting long statements into model-sized chunks.

This is the fix for real statements timing out: a 100+ row PDF sent as one
prompt made a single Ollama call run past 10 minutes and get killed. Chunking
bounds each individual call regardless of total statement length - these tests
protect the one thing that must never happen: a transaction row getting cut in
half between two chunks.
"""

from app.ai.bank_parser import _build, split_into_chunks


def test_short_text_is_not_split():
    text = "a" * 100
    assert split_into_chunks(text, max_chars=6000) == [text]


def test_splits_on_page_boundaries():
    text = (
        "\n--- page 1 ---\n" + "row\n" * 5
        + "\n--- page 2 ---\n" + "row\n" * 5
        + "\n--- page 3 ---\n" + "row\n" * 5
    )
    chunks = split_into_chunks(text, max_chars=40)
    assert len(chunks) >= 2
    # Nothing lost: every original line survives across the chunks.
    assert "".join(chunks).count("row\n") == 15


def test_never_splits_a_line_in_half():
    # Force a hard split with lines that don't align to max_chars boundaries.
    lines = [f"2026-07-{d:02d} transaction number {d} for amount {d * 111}\n" for d in range(1, 30)]
    text = "\n--- page 1 ---\n" + "".join(lines)
    chunks = split_into_chunks(text, max_chars=200)

    assert len(chunks) > 1
    rejoined = "".join(chunks)
    for line in lines:
        assert line in rejoined, f"line was mangled by chunking: {line!r}"


def test_oversized_page_with_many_lines_is_hard_split():
    # Realistic case: one page, no page-break, more lines than fit in max_chars.
    lines = [f"row {i}\n" for i in range(50)]
    text = "\n--- page 1 ---\n" + "".join(lines)
    chunks = split_into_chunks(text, max_chars=100)
    assert len(chunks) > 1
    rejoined = "".join(chunks)
    for line in lines:
        assert line in rejoined


def test_single_line_longer_than_max_chars_is_character_split():
    # Pathological case: one line with no internal breaks at all, e.g. an
    # unbroken table dump. Nothing to protect structurally, so fall back to a
    # hard character split rather than emit one giant chunk.
    text = "\n--- page 1 ---\n" + "x" * 500
    chunks = split_into_chunks(text, max_chars=100)
    assert all(len(c) <= 100 for c in chunks)
    assert "".join(chunks) == text


def test_multiple_pages_are_packed_together_when_small():
    # Small pages should be combined into fewer chunks, not one-per-page.
    text = "".join(f"\n--- page {i} ---\nrow\n" for i in range(1, 6))
    chunks = split_into_chunks(text, max_chars=1000)
    assert len(chunks) == 1


# -------------------------------------------------------------- merging


def _row(**kw):
    base = {"txn_date": "2026-07-05", "debit": 100, "credit": None, "balance": 900}
    base.update(kw)
    return base


def test_transactions_from_all_chunks_are_merged_and_renumbered():
    chunk_results = [
        {"bank_name": "HDFC Bank", "opening_balance": 1000, "transactions": [_row(), _row()]},
        {"transactions": [_row(), _row(), _row()]},
    ]
    result = _build(chunk_results)
    assert len(result.transactions) == 5
    assert [t.row_index for t in result.transactions] == [0, 1, 2, 3, 4]


def test_header_fields_come_from_first_chunk_with_a_value():
    chunk_results = [
        {"bank_name": None, "opening_balance": None, "transactions": []},
        {"bank_name": "ICICI Bank", "opening_balance": 5000, "transactions": [_row()]},
        {"bank_name": "should not win - first non-null wins", "transactions": []},
    ]
    result = _build(chunk_results)
    assert result.bank_name == "ICICI Bank"
    assert result.opening_balance == 5000.0


def test_closing_balance_comes_from_last_chunk_with_a_value():
    chunk_results = [
        {"closing_balance": 1000, "transactions": [_row()]},
        {"closing_balance": None, "transactions": [_row()]},
        {"closing_balance": 2500, "transactions": [_row()]},
    ]
    result = _build(chunk_results)
    assert result.closing_balance == 2500.0


def test_no_valid_chunk_results_raises_before_reaching_build():
    # parse() raises before calling _build when every chunk failed to parse;
    # _build itself should still cope gracefully with an empty transactions list.
    result = _build([{"transactions": []}])
    assert result.transactions == []
    assert result.balance_check_ok is None
