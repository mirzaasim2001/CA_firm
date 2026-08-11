"""Invoice and voucher extraction: a pile of documents -> a register.

The workflow this exists for: a client sends 60 vendor invoices as PDFs, scans
and phone photos, and someone has to key them into a purchase register before
GSTR-3B can be filed. That keying is hours of work per client per month and is
where transcription errors enter the books.

Same split as everywhere else in this codebase - the model reads the document,
arithmetic checks the result:

  1. Deterministic text extraction (reused from bank_parser, OCR included).
  2. Model maps the messy invoice onto a fixed schema.
  3. **Deterministic validation**: the invoice must foot (taxable + taxes =
     total), the GSTIN must pass its checksum, and the tax split must be
     internally consistent (CGST+SGST for intra-state, IGST for inter-state,
     never both).

Step 3 is what makes the output trustworthy. It catches model misreads *and*
genuine errors on the supplier's invoice - both of which a CA needs to know
about before claiming ITC on it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import llm
from .bank_parser import extract_text
from .recon import to_date, to_float

log = logging.getLogger(__name__)

MAX_CHARS = 30_000

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# taxable + taxes must equal the invoice total within this many rupees.
FOOTING_TOLERANCE = 2.0


# GST state codes, for checking place of supply against the supplier's GSTIN.
STATE_CODES = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab",
    "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam",
    "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory",
}


def validate_gstin(gstin: str | None) -> tuple[bool, str | None]:
    """Check a GSTIN's format and its check digit.

    The 15th character is a checksum over the first 14, so a typo or a model
    misread is detectable rather than something that only surfaces when the
    GST portal rejects the return. Worth doing properly.
    """
    if not gstin:
        return False, "missing"
    value = re.sub(r"\s", "", str(gstin)).upper()
    if len(value) != 15:
        return False, f"wrong length ({len(value)}, expected 15)"
    if not GSTIN_RE.match(value):
        return False, "does not match the GSTIN pattern"
    if value[:2] not in STATE_CODES:
        return False, f"unknown state code '{value[:2]}'"

    total = 0
    for i, char in enumerate(value[:14]):
        index = GSTIN_CHARSET.index(char)
        factor = 1 if i % 2 == 0 else 2
        product = index * factor
        # Base-36 digit sum.
        total += product // 36 + product % 36
    expected = GSTIN_CHARSET[(36 - total % 36) % 36]

    if expected != value[14]:
        return False, "check digit is wrong - likely a typo or misread"
    return True, None


def state_of(gstin: str | None) -> str | None:
    if not gstin or len(str(gstin)) < 2:
        return None
    return STATE_CODES.get(str(gstin)[:2])


@dataclass
class ExtractedInvoice:
    source_file: str
    party_name: str | None = None
    gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    taxable_value: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    cess: float | None = None
    total_value: float | None = None
    place_of_supply: str | None = None
    hsn_sac: str | None = None
    reverse_charge: bool = False
    confidence: float = 1.0
    used_ocr: bool = False
    issues: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def total_tax(self) -> float:
        return sum(v or 0 for v in (self.cgst, self.sgst, self.igst, self.cess))

    @property
    def ok(self) -> bool:
        return not self.issues

    def as_row(self) -> dict:
        return {
            "source_file": self.source_file,
            "party_name": self.party_name,
            "gstin": self.gstin,
            "state": state_of(self.gstin),
            "invoice_no": self.invoice_no,
            "invoice_date": self.invoice_date,
            "taxable_value": self.taxable_value,
            "cgst": self.cgst,
            "sgst": self.sgst,
            "igst": self.igst,
            "cess": self.cess,
            "total_tax": self.total_tax or None,
            "total_value": self.total_value,
            "place_of_supply": self.place_of_supply,
            "hsn_sac": self.hsn_sac,
            "reverse_charge": "Yes" if self.reverse_charge else "No",
            "issues": "; ".join(self.issues) or None,
            "_flag": bool(self.issues) or self.confidence < 0.8,
        }


SYSTEM = """You extract data from Indian GST tax invoices into a fixed schema.
You will see raw text from one document - it may be a PDF, a scan, or a photo,
from any vendor in any layout.

Rules:
- A single document may contain more than one invoice. Return one object per
  invoice found.
- Amounts: plain numbers. No currency symbols, commas, or words.
- `taxable_value` is the value BEFORE tax. `total_value` is the invoice grand
  total INCLUDING tax. Do not confuse them - this is the most common error.
- Intra-state invoices carry CGST and SGST (usually equal halves). Inter-state
  invoices carry IGST. An invoice has one or the other, never both. Leave the
  unused fields null.
- `gstin` is the OTHER party's GSTIN (the supplier on a purchase invoice).
  15 characters, e.g. 27AAACS1234K1Z5.
- Indian dates are usually DD/MM/YYYY. Output ISO YYYY-MM-DD.
- `place_of_supply` is the state name if stated.
- `reverse_charge` true only if the invoice explicitly says so.
- `confidence` 0-1 per invoice. Below 0.8 for anything you had to guess at.
- If a field is genuinely not on the document, use null. Never invent a value
  and never compute one that isn't printed."""

SCHEMA_HINT = """Return exactly this JSON shape:
{
  "invoices": [
    {
      "party_name": "ABC Traders Pvt Ltd" | null,
      "gstin": "27AAACS1234K1Z5" | null,
      "invoice_no": "INV/2026-27/001" | null,
      "invoice_date": "YYYY-MM-DD" | null,
      "taxable_value": 100000.00 | null,
      "cgst": 9000.00 | null,
      "sgst": 9000.00 | null,
      "igst": null,
      "cess": null,
      "total_value": 118000.00 | null,
      "place_of_supply": "Maharashtra" | null,
      "hsn_sac": "998314" | null,
      "reverse_charge": false,
      "confidence": 0.95
    }
  ]
}"""


async def extract_invoices(filename: str, content: bytes) -> list[ExtractedInvoice]:
    """Extract every invoice found in one uploaded document."""
    text, used_ocr = extract_text(filename, content)
    text = text[:MAX_CHARS]

    system = SYSTEM
    if used_ocr:
        system += (
            "\n\nThis text came from OCR of a scan or photo. Expect stray "
            "characters and O/0, I/1, S/5, B/8 confusion in numbers. Where a "
            "figure is genuinely unclear, lower `confidence` rather than "
            "guessing at a clean value."
        )

    data = await llm.complete_json(
        system=system,
        prompt=f"{SCHEMA_HINT}\n\nDocument:\n{text}",
        max_tokens=8192,
    )

    raw_invoices = _as_invoice_list(data)
    out: list[ExtractedInvoice] = []
    for raw in raw_invoices:
        invoice = _build_invoice(filename, raw, used_ocr)
        validate(invoice)
        out.append(invoice)

    if not out:
        # An empty result is itself information - the caller shows it as a
        # failed document rather than silently dropping the file.
        placeholder = ExtractedInvoice(source_file=filename, used_ocr=used_ocr)
        placeholder.issues.append("No invoice data could be read from this file")
        out.append(placeholder)
    return out


def _as_invoice_list(data: Any) -> list[dict]:
    """Cope with the shapes models actually return."""
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        for key in ("invoices", "data", "results"):
            value = data.get(key)
            if isinstance(value, list):
                return [d for d in value if isinstance(d, dict)]
        # A bare single invoice object.
        if any(k in data for k in ("invoice_no", "taxable_value", "gstin")):
            return [data]
    return []


def _build_invoice(filename: str, raw: dict, used_ocr: bool) -> ExtractedInvoice:
    return ExtractedInvoice(
        source_file=filename,
        party_name=(raw.get("party_name") or None),
        gstin=(str(raw["gstin"]).strip().upper() if raw.get("gstin") else None),
        invoice_no=(str(raw["invoice_no"]).strip() if raw.get("invoice_no") else None),
        invoice_date=to_date(raw.get("invoice_date")),
        taxable_value=to_float(raw.get("taxable_value")),
        cgst=to_float(raw.get("cgst")),
        sgst=to_float(raw.get("sgst")),
        igst=to_float(raw.get("igst")),
        cess=to_float(raw.get("cess")),
        total_value=to_float(raw.get("total_value")),
        place_of_supply=(raw.get("place_of_supply") or None),
        hsn_sac=(str(raw["hsn_sac"]).strip() if raw.get("hsn_sac") else None),
        reverse_charge=bool(raw.get("reverse_charge")),
        confidence=float(raw.get("confidence") or 1.0),
        used_ocr=used_ocr,
        raw=raw,
    )


def validate(invoice: ExtractedInvoice) -> None:
    """Deterministic checks. Populates `issues` in place.

    These catch two different things and both matter: a model that misread the
    document, and a supplier invoice that is genuinely wrong. Either way the CA
    must not claim ITC on it without looking.
    """
    # 1. Required identifiers.
    if not invoice.invoice_no:
        invoice.issues.append("Invoice number missing")
    if not invoice.invoice_date:
        invoice.issues.append("Invoice date missing")

    # 2. GSTIN format and check digit.
    if invoice.gstin:
        ok, reason = validate_gstin(invoice.gstin)
        if not ok:
            invoice.issues.append(f"GSTIN invalid: {reason}")
    else:
        invoice.issues.append("Supplier GSTIN missing - ITC cannot be claimed")

    # 3. Tax split consistency.
    intra = (invoice.cgst or 0) > 0 or (invoice.sgst or 0) > 0
    inter = (invoice.igst or 0) > 0
    if intra and inter:
        invoice.issues.append(
            "Both CGST/SGST and IGST present - an invoice is either intra-state "
            "or inter-state, not both"
        )
    elif intra:
        cgst, sgst = invoice.cgst or 0, invoice.sgst or 0
        if abs(cgst - sgst) > 1.0:
            invoice.issues.append(
                f"CGST ({cgst:,.2f}) and SGST ({sgst:,.2f}) should be equal"
            )

    # 4. The invoice must foot.
    if invoice.taxable_value is not None and invoice.total_value is not None:
        computed = invoice.taxable_value + invoice.total_tax
        delta = round(computed - invoice.total_value, 2)
        if abs(delta) > FOOTING_TOLERANCE:
            invoice.issues.append(
                f"Does not foot: taxable {invoice.taxable_value:,.2f} + tax "
                f"{invoice.total_tax:,.2f} = {computed:,.2f}, but the invoice "
                f"total is {invoice.total_value:,.2f} (out by {delta:,.2f})"
            )
    elif invoice.taxable_value is None:
        invoice.issues.append("Taxable value missing")

    # 5. Place of supply vs the supplier's state - a mismatch usually means the
    # wrong tax head was applied, which is an ITC problem.
    supplier_state = state_of(invoice.gstin)
    if supplier_state and invoice.place_of_supply and intra:
        if supplier_state.lower() not in str(invoice.place_of_supply).lower():
            invoice.issues.append(
                f"CGST/SGST charged but supplier is in {supplier_state} while "
                f"place of supply is {invoice.place_of_supply} - IGST may apply"
            )


def summarise(invoices: list[ExtractedInvoice]) -> dict:
    def total(attr: str) -> float:
        return round(sum(getattr(i, attr) or 0 for i in invoices), 2)

    clean = [i for i in invoices if i.ok]
    return {
        "invoices": len(invoices),
        "clean": len(clean),
        "with_issues": len(invoices) - len(clean),
        "taxable_value": total("taxable_value"),
        "cgst": total("cgst"),
        "sgst": total("sgst"),
        "igst": total("igst"),
        "cess": total("cess"),
        "total_tax": round(sum(i.total_tax for i in invoices), 2),
        "total_value": total("total_value"),
    }
