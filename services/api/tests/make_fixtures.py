"""Generate bank-statement fixtures for testing the parser and OCR.

Produces the same statement three ways:

  statement_text.pdf   - a normal PDF with a text layer
  statement_scan.pdf   - image-only pages, i.e. what a scanner or photo produces
  statement.csv        - the spreadsheet export path

The numbers foot exactly (opening + credits - debits == closing), so the
parser's balance check should pass on a correct parse and fail on a lossy one.
That makes these useful as a regression signal, not just a smoke test.

Run inside a throwaway container - reportlab is not a runtime dependency:
  docker run --rm -v "$PWD:/w" -w /w python:3.12-slim \
    sh -c "pip install -q reportlab pillow && python tests/make_fixtures.py"
"""

from __future__ import annotations

import csv
from pathlib import Path

OUT = Path(__file__).parent / "fixtures"

BANK = "HDFC BANK LIMITED"
ACCOUNT = "50100234567890"
PERIOD = "01/07/2026 to 31/07/2026"
OPENING = 125000.00
CLOSING = 125806.00

# date, narration, ref, debit, credit, balance
ROWS = [
    ("02/07/2026", "UPI/DR/418293746152/AIRTEL PREPAID", "418293746152", 2500.00, None, 122500.00),
    ("05/07/2026", "NEFT CR-HDFC0000123-SHARMA TEXTILES PVT LTD", "N26185512345", None, 75000.00, 197500.00),
    ("08/07/2026", "CHQ PAID-000123-OFFICE RENT JULY", "000123", 18000.00, None, 179500.00),
    ("12/07/2026", "UPI/CR/512847362819/RAKESH KUMAR", "512847362819", None, 42000.00, 221500.00),
    ("15/07/2026", "GST PMT-06 CHALLAN 26071500042", "26071500042", 31500.00, None, 190000.00),
    ("20/07/2026", "SALARY JULY 2026 - STAFF", "SAL072026", 65000.00, None, 125000.00),
    ("25/07/2026", "BANK CHARGES-ACCT MAINT JUL26", "CHG0725", 236.00, None, 124764.00),
    ("28/07/2026", "INT.CR-SAVINGS QUARTERLY", "INTQ0726", None, 1042.00, 125806.00),
]

HEADER = [
    BANK,
    f"Statement of Account   |   A/c No: {ACCOUNT}",
    f"Period: {PERIOD}",
    f"Opening Balance: {OPENING:,.2f}",
    "",
    f"{'Date':<12}{'Narration':<46}{'Ref':<16}{'Debit':>12}{'Credit':>12}{'Balance':>14}",
    "-" * 112,
]

FOOTER = ["-" * 112, f"{'Closing Balance':<86}{CLOSING:>26,.2f}"]


def _line(row) -> str:
    d, narr, ref, dr, cr, bal = row
    return (
        f"{d:<12}{narr[:44]:<46}{ref:<16}"
        f"{(f'{dr:,.2f}' if dr else ''):>12}"
        f"{(f'{cr:,.2f}' if cr else ''):>12}"
        f"{bal:>14,.2f}"
    )


def lines() -> list[str]:
    return HEADER + [_line(r) for r in ROWS] + FOOTER


def make_text_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Courier", 7.2)
    y = A4[1] - 50
    for line in lines():
        c.drawString(28, y, line)
        y -= 12
    c.save()


def make_scanned_pdf(path: Path, png_path: Path) -> None:
    """Render to an image and wrap it in a PDF - no text layer at all.

    This is what the OCR path has to cope with.
    """
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 17)
    except OSError:
        font = ImageFont.load_default()

    width, height = 1700, 60 + 26 * len(lines())
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)

    y = 24
    for line in lines():
        draw.text((26, y), line, fill=30, font=font)
        y += 26

    # Slight downscale, mimicking a real scan rather than a pristine render.
    image = image.resize((int(width * 0.8), int(height * 0.8)), Image.LANCZOS)
    image.save(png_path, "PNG")
    image.convert("RGB").save(path, "PDF", resolution=150)


def make_csv(path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([BANK])
        w.writerow(["Account", ACCOUNT])
        w.writerow(["Period", PERIOD])
        w.writerow(["Opening Balance", f"{OPENING:.2f}"])
        w.writerow([])
        w.writerow(["Date", "Narration", "Ref", "Withdrawal", "Deposit", "Balance"])
        for d, narr, ref, dr, cr, bal in ROWS:
            w.writerow([d, narr, ref, f"{dr:.2f}" if dr else "", f"{cr:.2f}" if cr else "", f"{bal:.2f}"])
        w.writerow(["Closing Balance", "", "", "", "", f"{CLOSING:.2f}"])


def expected() -> dict:
    """Ground truth, for asserting against a parse."""
    debits = sum(r[3] or 0 for r in ROWS)
    credits = sum(r[4] or 0 for r in ROWS)
    return {
        "rows": len(ROWS),
        "opening": OPENING,
        "closing": CLOSING,
        "debits": round(debits, 2),
        "credits": round(credits, 2),
        "foots": round(OPENING + credits - debits, 2) == CLOSING,
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    make_text_pdf(OUT / "statement_text.pdf")
    make_scanned_pdf(OUT / "statement_scan.pdf", OUT / "statement_scan.png")
    make_csv(OUT / "statement.csv")
    print("wrote:", *sorted(p.name for p in OUT.iterdir()))
    print("ground truth:", expected())
