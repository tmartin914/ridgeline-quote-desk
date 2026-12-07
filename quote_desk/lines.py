"""Quantity and unit extraction for one free-text RFQ line.

Each pattern is tried in order of how unambiguous it is. Sizes such as
`1/2-13 x 2"` or `18x7-8` are never read as quantities: a trailing `x N`
must be preceded by whitespace and end the line.
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional, Union

Number = Union[int, float]

UNIT_WORDS = {
    "ea": "EA", "each": "EA", "pc": "EA", "pcs": "EA", "piece": "EA", "pieces": "EA",
    "box": "BX", "boxes": "BX", "bx": "BX",
    "case": "CS", "cases": "CS", "cs": "CS",
    "pair": "PR", "pairs": "PR", "pr": "PR",
    "pack": "PK", "packs": "PK", "pk": "PK", "pkg": "PK",
    "roll": "RL", "rolls": "RL",
}
_UNIT_ALT = "|".join(sorted(UNIT_WORDS, key=len, reverse=True))
_NUM = r"(\d+(?:\.\d+)?)"
_VAGUE = r"(?:a\s+few|a\s+couple(?:\s+of)?|couple(?:\s+of)?|several|some|a\s+bunch\s+of)"

_PARENTHETICAL = re.compile(r"\s*\(([^)]*)\)\s*")
_QTY_LABEL = re.compile(rf"(?:^|[\s,;-])qty\.?\s*[:=]?\s*{_NUM}\b", re.I)
_LEADING_QTY_UNIT = re.compile(rf"^{_NUM}\s*({_UNIT_ALT})\b\.?\s+", re.I)
_TRAILING_QTY_UNIT = re.compile(rf"(?:^|[\s,;-]+){_NUM}\s*({_UNIT_ALT})\.?\s*$", re.I)
_TRAILING_X = re.compile(rf"\s[x\u00d7]\s*{_NUM}\s*$", re.I)
_TRAILING_DASH = re.compile(rf"\s[-\u2013]\s*{_NUM}\s*$")
_LEADING_QTY = re.compile(rf"^{_NUM}\s+(?=\S)")
_VAGUE_QTY = re.compile(rf"(?:^|[\s,;-]){_VAGUE}\s+({_UNIT_ALT})\b", re.I)
_UNIT_HINT = re.compile(rf"\b({_UNIT_ALT})\b", re.I)

# A bare leading number this large is a part designation (a 6205 bearing), not a quantity.
_MAX_BARE_LEADING_QTY = 999


@dataclass
class ParsedLine:
    as_written: str
    description: str
    quantity: Optional[Number] = None
    unit: Optional[str] = None
    quantity_vague: bool = False
    unit_hint: Optional[str] = None
    unit_raw: Optional[str] = None   # customer's unit when it isn't one we recognize
    part: Optional[str] = None       # part number from a dedicated column, if any
    refers_to_line: Optional[int] = None
    resolution_note: Optional[str] = None
    resolution_failed: bool = False
    thread_changed: bool = False
    thread_unclear: bool = False
    thread_notes: List[str] = field(default_factory=list)
    asides: List[str] = field(default_factory=list)


def _number(text: str) -> Number:
    value = float(text)
    return int(value) if value.is_integer() else value


def parse_quantity(text: str) -> Optional[Number]:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", str(text).replace(",", ""))
    return _number(m.group(1)) if m else None


def normalize_unit(text: str) -> Optional[str]:
    """Customer unit of measure (EA, Each, Boxes, PR...) to a Ridgeline unit, or None."""
    word = str(text).strip().lower().rstrip(".")
    return UNIT_WORDS.get(word)


def _unit(word: str) -> str:
    return UNIT_WORDS[word.lower().rstrip(".")]


def _cut(text: str, m: "re.Match") -> str:
    return (text[: m.start()] + " " + text[m.end():]).strip(" ,;-")


def parse_line(as_written: str) -> ParsedLine:
    text = as_written.strip()
    asides = [a.strip() for a in _PARENTHETICAL.findall(text) if a.strip()]
    text = _PARENTHETICAL.sub(" ", text).strip()
    parsed = ParsedLine(as_written=as_written.strip(), description=text, asides=asides)

    for pattern, has_unit in (
        (_QTY_LABEL, False),
        (_LEADING_QTY_UNIT, True),
        (_TRAILING_QTY_UNIT, True),
        (_TRAILING_X, False),
        (_TRAILING_DASH, False),
    ):
        m = pattern.search(text)
        if m:
            parsed.quantity = _number(m.group(1))
            if has_unit:
                parsed.unit = _unit(m.group(2))
            text = _cut(text, m)
            break
    else:
        m = _VAGUE_QTY.search(text)
        if m:
            parsed.quantity_vague = True
            parsed.unit = _unit(m.group(1))
            text = _cut(text, m)
        else:
            m = _LEADING_QTY.match(text)
            if m and float(m.group(1)) <= _MAX_BARE_LEADING_QTY:
                parsed.quantity = _number(m.group(1))
                text = _cut(text, m)

    if parsed.unit is None:
        # "300 (we usually get boxes)": a hint about packaging, not the unit of the quantity.
        for aside in asides:
            m = _UNIT_HINT.search(aside)
            if m:
                parsed.unit_hint = _unit(m.group(1))
                break

    parsed.description = re.sub(r"\s+", " ", text).strip()
    return parsed
