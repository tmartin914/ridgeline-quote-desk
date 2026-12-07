"""Build a reviewable draft quote from an RFQ."""

import logging
import re
from pathlib import Path
from typing import List, Optional

from . import schema
from .catalog import Catalog, Customer
from .lines import ParsedLine, parse_line
from .matching import INCH_RE, SIZE_RE, DescriptionIndex, MatchResult, match_line
from .schema import DraftQuote, QuoteLine
from .amendments import ThreadMessage, apply_thread_changes, author_name
from .sources.email import item_lines, parse_email, strip_sign_off
from .sources.pdf import read_pdf
from .sources.table import AS_WRITTEN_PART, AS_WRITTEN_PART_AND_DESC, extract_table
from .sources.xlsx import read_xlsx

REVIEW_THRESHOLD = 0.8

log = logging.getLogger(__name__)

_PACK_SIZE = re.compile(r"\b(?:box|case|pack|bag) of (\d+)\b", re.I)


def _resolve_unit(parsed: ParsedLine, match: MatchResult, flags: List[str], notes: List[str]):
    """Quantity and unit for the quote, in the matched product's selling unit where possible."""
    quantity, unit = parsed.quantity, parsed.unit
    product = match.part
    if unit is None and parsed.unit_raw:
        container = re.escape(parsed.unit_raw.lower())
        if product is not None and product.unit == "EA" and re.search(rf"\b{container}\b", product.description.lower()):
            notes.append(f"Customer unit {parsed.unit_raw} maps to Ridgeline unit EA "
                         f"({product.part_number} is sold as one {parsed.unit_raw.lower()}).")
            return quantity, "EA"
        flags.append(schema.UNIT_UNRECOGNIZED)
        if product is None:
            notes.append(f"Customer unit {parsed.unit_raw} is not a Ridgeline unit.")
            return quantity, None
        notes.append(f"Customer unit {parsed.unit_raw} mapped to {product.part_number}'s selling unit "
                     f"{product.unit}; confirm the quantity.")
        return quantity, product.unit
    if product is None:
        return quantity, unit
    if unit is None:
        pack = _PACK_SIZE.search(product.description)
        if quantity is not None and pack and quantity >= int(pack.group(1)):
            size = int(pack.group(1))
            if quantity % size == 0:
                flags.append(schema.UNIT_CONVERSION)
                notes.append(
                    f"Customer asked for {quantity} pieces; {product.part_number} is sold by the "
                    f"{product.unit} of {size}, so quoted {quantity // size} {product.unit}."
                )
                return quantity // size, product.unit
            flags.append(schema.UNIT_MISMATCH)
            notes.append(
                f"Customer asked for {quantity} pieces; {product.part_number} is sold by the "
                f"{product.unit} of {size}, which does not divide evenly."
            )
            return quantity, None
        return quantity, product.unit
    if unit != product.unit:
        flags.append(schema.UNIT_MISMATCH)
        notes.append(f"Customer unit {unit} differs from the product's selling unit {product.unit}.")
    return quantity, unit


_LINE_REF = re.compile(
    r"\bsame(?:\s+\w+)?\s+as\s+(?:(?P<prev>above|previous(?:\s+line)?|prior\s+line)|line\s*#?\s*(?P<num>\d+))\b"
    r"(?:\s*,?\s*(?:but|except|only|in)\s+(?P<change>.+))?",
    re.I,
)
_SIZE_TOKEN = re.compile(rf"(?<![\w/.-])(?:{SIZE_RE})(?:{INCH_RE})?")


def resolve_line_references(lines: List[ParsedLine]) -> None:
    """Rewrite 'same as above but 1/2"' into the referenced line's text with the change applied."""
    for n, parsed in enumerate(lines, 1):
        m = _LINE_REF.search(parsed.description)
        explicit = [int(x.group("num")) for x in map(_LINE_REF.search, [parsed.description] + parsed.asides)
                    if x and x.group("num")]
        if not m and not explicit:
            continue
        target = explicit[0] if explicit else n - 1
        parsed.refers_to_line = target
        if not 1 <= target < n:
            parsed.resolution_failed = True
            parsed.resolution_note = f"Refers to line {target}, which is not an earlier line of this RFQ."
            continue
        base = lines[target - 1]
        base_text = base.description.replace(base.part, " ").strip() if base.part else base.description
        change = (m.group("change") or "").strip() if m else ""
        if not change:
            text = base_text
        elif _SIZE_TOKEN.fullmatch(change) and _SIZE_TOKEN.search(base_text):
            text = _SIZE_TOKEN.sub(change.replace("\\", "\\\\"), base_text, count=1)
        else:
            parsed.resolution_failed = True
            parsed.resolution_note = f'Refers to line {target} with a change ("{change}") that was not applied.'
            continue
        parsed.description = re.sub(r"\s+", " ", text).strip()
        parsed.resolution_note = f'Refers to line {target}; read as "{parsed.description}".'


def build_line(number: int, parsed: ParsedLine, catalog: Catalog, index: DescriptionIndex) -> QuoteLine:
    if parsed.resolution_failed:
        match = MatchResult(flags=[schema.NEEDS_HUMAN_REVIEW], notes=[parsed.resolution_note])
    else:
        match = match_line(parsed, catalog, index)
        if parsed.resolution_note:
            match.notes.insert(0, parsed.resolution_note)
    flags, notes = list(match.flags), list(match.notes)
    if parsed.thread_changed:
        flags.insert(0, schema.AMENDED_IN_THREAD)
    if parsed.thread_unclear:
        flags.insert(0, schema.NEEDS_HUMAN_REVIEW)
    notes = parsed.thread_notes + notes

    quantity, unit = _resolve_unit(parsed, match, flags, notes)
    if quantity is None:
        flags.append(schema.QUANTITY_MISSING)
        notes.append("Quantity is vague; confirm with the customer." if parsed.quantity_vague
                     else "No quantity given.")
    if parsed.asides:
        notes.append("Customer comment: " + "; ".join(f'"{a}"' for a in parsed.asides) + ".")

    needs_review = bool(flags) or match.confidence is None or match.confidence < REVIEW_THRESHOLD
    return QuoteLine(
        line=number,
        as_written=parsed.as_written,
        quantity=quantity,
        unit=unit,
        ridgeline_part_number=match.part.part_number if match.part else None,
        match_method=match.method if match.part else None,
        confidence=match.confidence if match.part else None,
        needs_review=needs_review,
        flags=list(dict.fromkeys(flags)),
        note=" ".join(notes) or None,
    )


def _whole_rfq_line(as_written: str, flag: str, note: str) -> QuoteLine:
    return QuoteLine(line=1, as_written=as_written, needs_review=True, flags=[flag], note=note)


def build_email_draft(rfq_id: str, text: str, catalog: Catalog, index: DescriptionIndex) -> DraftQuote:
    email = parse_email(text)

    customer: Optional[Customer] = None
    for message in email.messages:
        customer = catalog.find_customer(message.sender, message.body)
        if customer:
            break

    raw_lines: List[str] = []
    list_at = 0
    for list_at, message in enumerate(email.messages):  # newest first: the latest message with a list wins
        raw_lines = item_lines(message.body)
        if raw_lines:
            break

    unapplied: List[str] = []
    if raw_lines:
        parsed_lines = [parse_line(raw) for raw in raw_lines]
        replies = [ThreadMessage(author_name(m.sender), strip_sign_off(m.body))
                   for m in reversed(email.messages[:list_at])]
        unapplied = [f"Thread change not tied to a line: {u}"
                     for u in apply_thread_changes(parsed_lines, replies).unattached]
        resolve_line_references(parsed_lines)
        lines = [build_line(i, parsed, catalog, index) for i, parsed in enumerate(parsed_lines, 1)]
    else:
        lines = [_whole_rfq_line("entire RFQ", schema.UNPARSED, "No item lines found in the email body.")]

    return DraftQuote(
        rfq_id=rfq_id,
        customer_id=customer.customer_id if customer else None,
        customer_name=customer.name if customer else None,
        lines=lines,
        non_item_rows=unapplied or None,
    )


def build_table_draft(rfq_id: str, rows, text: str, source: str, catalog: Catalog,
                      index: DescriptionIndex, as_written_style: str = AS_WRITTEN_PART) -> DraftQuote:
    """Draft from table rows; `text` is all document text, used to find the customer."""
    customer = catalog.find_customer(sender=text, body=text)
    table = extract_table(rows, as_written_style)
    resolve_line_references(table.lines)
    if table.lines:
        lines = [build_line(i, parsed, catalog, index) for i, parsed in enumerate(table.lines, 1)]
    else:
        reason = (f"No item table found in the {source}." if not table.found_header
                  else f"The {source} item table has no rows.")
        lines = [_whole_rfq_line("entire RFQ", schema.UNPARSED, reason)]
    return DraftQuote(
        rfq_id=rfq_id,
        customer_id=customer.customer_id if customer else None,
        customer_name=customer.name if customer else None,
        lines=lines,
        non_item_rows=table.non_item_rows or None,
    )


def build_stub(rfq_id: str, reason: str) -> DraftQuote:
    return DraftQuote(
        rfq_id=rfq_id,
        customer_id=None,
        lines=[_whole_rfq_line("entire RFQ", schema.STUB, reason)],
    )


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic")
STUB_REASONS = {
    ".csv": "CSV source: no reader yet, needs manual entry",
    ".xls": "legacy Excel (.xls) source: no reader yet, needs manual entry or conversion to .xlsx",
    ".doc": "Word document source: no reader yet, needs manual entry",
    ".docx": "Word document source: no reader yet, needs manual entry",
    ".eml": "raw .eml email: no MIME reader yet, needs manual entry",
    ".msg": "Outlook .msg email: no reader yet, needs manual entry",
}


def _read_draft(path: Path, catalog: Catalog, index: DescriptionIndex) -> DraftQuote:
    rfq_id = path.stem
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return build_email_draft(rfq_id, path.read_text(), catalog, index)
    if suffix == ".pdf":
        content = read_pdf(path)
        if not content.text.strip():
            return build_stub(rfq_id, "scanned PDF with no text layer: needs OCR")
        return build_table_draft(rfq_id, content.rows, content.text, "PDF", catalog, index)
    if suffix in (".xlsx", ".xlsm"):
        content = read_xlsx(path)
        return build_table_draft(rfq_id, content.rows, content.text, "spreadsheet", catalog, index,
                                 AS_WRITTEN_PART_AND_DESC)
    if suffix in IMAGE_SUFFIXES:
        return build_stub(rfq_id, "photo source: needs OCR or a vision model")
    reason = STUB_REASONS.get(suffix, f"unsupported file type '{suffix or 'none'}': needs manual entry")
    return build_stub(rfq_id, reason)


def build_draft(path: Path, catalog: Catalog, index: DescriptionIndex) -> DraftQuote:
    """Every RFQ gets a draft: unreadable or unsupported files become a stub for review."""
    try:
        return _read_draft(path, catalog, index)
    except Exception as exc:  # a corrupt file must not stop the rest of the batch
        log.exception("failed to read %s; writing a stub for manual entry", path.name)
        return build_stub(path.stem, f"could not read {path.name} ({type(exc).__name__}: {exc}); needs manual entry")
