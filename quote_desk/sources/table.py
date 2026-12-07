"""Tabular RFQs (PDF tables, spreadsheets): find the header row by its column
names, wherever it is, and turn the rows below it into parsed lines.

Columns are found by name, never by position, so reordered or extra columns
don't break extraction.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from ..lines import ParsedLine, normalize_unit, parse_line, parse_quantity

Row = Sequence[Optional[object]]

AS_WRITTEN_PART = "part"                    # "APX-BB-6206ZZ"
AS_WRITTEN_PART_AND_DESC = "part_and_desc"  # "NF-220418 3/4 brass ball valve FP"


def _norm(cell) -> str:
    return re.sub(r"\s+", " ", str(cell or "")).strip().lower()


def _column_kind(header: str) -> Optional[str]:
    h = _norm(header)
    if not h:
        return None
    if re.fullmatch(r"(?:line|ln|item|#|no\.?)(?:\s*(?:#|no\.?|number))?", h):
        return "line"
    if re.search(r"\b(?:qty|quantity)\b", h):
        return "quantity"
    if re.fullmatch(r"uom|u/m|um|unit(?:s| of measure)?", h):
        return "unit"
    if re.search(r"\bdesc", h):
        return "description"
    if re.search(r"\b(?:notes?|comments?|remarks?)\b", h):
        return "notes"
    if re.search(r"\b(?:part|sku|catalog|mfr|model)\b", h) or h in ("p/n", "pn"):
        return "part"
    return None


@dataclass
class TableExtraction:
    lines: List[ParsedLine] = field(default_factory=list)
    non_item_rows: List[str] = field(default_factory=list)
    found_header: bool = False


def _header_map(row: Row) -> Dict[str, int]:
    columns: Dict[str, int] = {}
    for i, cell in enumerate(row):
        kind = _column_kind(cell)
        if kind and kind not in columns:
            columns[kind] = i
    return columns


def _is_header(columns: Dict[str, int]) -> bool:
    return "quantity" in columns and ("part" in columns or "description" in columns or "line" in columns)


def _cell(row: Row, columns: Dict[str, int], kind: str) -> str:
    i = columns.get(kind)
    if i is None or i >= len(row) or row[i] is None:
        return ""
    value = row[i]
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def _resolve_line_column(columns: Dict[str, int], body: Sequence[Row]) -> Dict[str, int]:
    """'Item #' can mean a line number or a part number; the cell values decide."""
    if "line" not in columns or "part" in columns:
        return columns
    values = [_cell(r, columns, "line") for r in body]
    values = [v for v in values if v]
    if values and not all(re.fullmatch(r"\d{1,3}", v) for v in values):
        columns = dict(columns)
        columns["part"] = columns.pop("line")
    return columns


def extract_table(rows: Sequence[Row], as_written_style: str = AS_WRITTEN_PART) -> TableExtraction:
    out = TableExtraction()
    columns: Optional[Dict[str, int]] = None
    for n, row in enumerate(rows):
        if not any(_norm(c) for c in row):
            continue
        candidate = _header_map(row)
        if _is_header(candidate):
            columns, out.found_header = _resolve_line_column(candidate, rows[n + 1:]), True
            continue
        if columns is None:
            continue

        part = _cell(row, columns, "part")
        description = _cell(row, columns, "description")
        qty_text = _cell(row, columns, "quantity")
        unit_text = _cell(row, columns, "unit")
        notes = _cell(row, columns, "notes")

        if not part and not qty_text:
            # Free text inside the table area (delivery notes, comments), not an item.
            out.non_item_rows.append(" ".join(str(c).strip() for c in row if c not in (None, "")))
            continue

        joined = f"{part} {description}".strip()
        as_written = part if (part and as_written_style == AS_WRITTEN_PART) else joined
        parsed = ParsedLine(as_written=as_written, description=joined, part=part or None)
        if notes:
            parsed.asides.append(notes)
        parsed.quantity = parse_quantity(qty_text)
        if unit_text:
            parsed.unit = normalize_unit(unit_text)
            if parsed.unit is None:
                parsed.unit_raw = unit_text
        if parsed.quantity is None and qty_text:
            # "2 boxes" typed into the qty cell: fall back to the free-text parser.
            fallback = parse_line(qty_text)
            parsed.quantity, parsed.quantity_vague = fallback.quantity, fallback.quantity_vague
            parsed.unit = parsed.unit or fallback.unit
            if parsed.quantity is None:
                parsed.asides.append(f"qty: {qty_text}")
        out.lines.append(parsed)
    return out
