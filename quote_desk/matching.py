"""Match one parsed RFQ line to a Ridgeline part number.

Order: a Ridgeline part number written on the line, then the competitor
cross-reference sheet, then a description match. The description match
compares product specs (bearing size and seal, belt section, screw size and
grade, ...) extracted from both texts; a spec that disagrees rules a product
out. Weighted word overlap breaks ties and covers products without specs.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Tuple

from . import schema
from .catalog import Catalog, CrossRef, Product, normalize_competitor_pn
from .lines import ParsedLine

DESCRIPTION_MATCH_MIN = 0.6     # below this a description match is only a suggestion
NOT_CARRIED_MAX = 0.35          # below this nothing in the catalog resembles the line
AMBIGUOUS_MARGIN = 0.05         # runner-up this close to the best match means ambiguous
DESCRIPTION_CONFIDENCE_CAP = 0.95
WORD_ONLY_CONFIDENCE_CAP = 0.7  # below the review threshold: word overlap alone never skips review
XREF_STALE_AFTER_DAYS = 3 * 365

_RL_PART = re.compile(r"\bRL\d{6}\b", re.I)
_COMPETITOR_LIKE = re.compile(r"^(?:[A-Z]{2,4}-[A-Z0-9-]*\d[A-Z0-9-]*|[A-Z]{2,4}\d{5,})$")
_REFERENCE = re.compile(
    r"\b(?:same\b.*\bas\b|last order|previous order|prior order|like last time|the usual|as before)",
    re.I,
)

_STOPWORDS = {
    "the", "and", "for", "with", "per", "our", "your", "you", "need", "asap", "please",
    "same", "last", "order", "previous", "whatever", "have", "that", "thats", "equivalent",
    "both", "sides", "side", "in", "of", "box", "case", "pack", "each", "qty",
}
_SYNONYMS = {"bolt": "screw", "capscrew": "screw", "vbelt": "belt", "nitril": "nitrile", "hyd": "hydraulic"}


@dataclass
class MatchResult:
    part: Optional[Product] = None
    method: Optional[str] = None
    confidence: Optional[float] = None
    flags: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Spec extraction, applied to RFQ text and product descriptions alike
# --------------------------------------------------------------------------

def _inches(text: str) -> str:
    """'2' -> '2', '1-1/2' / '1 1/2' -> '1.5', '3/8' -> '0.375'."""
    total = 0.0
    for part in re.split(r"[\s-]+", text.strip()):
        if "/" in part:
            num, den = part.split("/")
            total += int(num) / int(den)
        elif part:
            total += float(part)
    return f"{total:g}"


SIZE_RE = r"\d+(?:[- ]\d+/\d+)?|\d+/\d+"
INCH_RE = r"(?:\s*(?:in\b|\"|''|inch(?:es)?\b))"


def extract_specs(text: str) -> Dict[str, str]:
    t = text.lower()
    specs: Dict[str, str] = {}

    if "bearing" in t or re.search(r"\b6[0-4]\d{2}-?(?:2rs|zz|2z)\b", t):
        m = re.search(r"\b(6[0-4]\d{2})(?:[-\s]?(2rs|rs|zz|2z|z))?\b", t)
        if m:
            specs["bearing"] = m.group(1)
            seal = m.group(2)
            if seal:
                specs["seal"] = "2RS" if "rs" in seal else "ZZ"
            elif "shield" in t:
                specs["seal"] = "ZZ"
            elif "sealed" in t or "seal" in t:
                specs["seal"] = "2RS"

    if "belt" in t:
        m = re.search(r"\b([ab])(\d{2,3})\b", t)
        if m:
            specs["belt"] = (m.group(1) + m.group(2)).upper()

    if re.search(r"\b(?:screw|bolt|capscrew)s?\b", t):
        m = re.search(rf"\b(\d+/\d+|\d+)(?:-(\d+))?{INCH_RE}?\s*x\s*({SIZE_RE}){INCH_RE}?", t)
        if m:
            specs["diameter"] = _inches(m.group(1))
            if m.group(2):
                specs["thread_pitch"] = m.group(2)
            specs["length"] = _inches(m.group(3))
        m = re.search(r"\b(?:grade|gr)\.?\s*(\d)\b", t)
        if m:
            specs["grade"] = m.group(1)

    if re.search(r"\bo[- ]?rings?\b", t):
        m = re.search(r"\b(?:as568-?)?(\d{3})\b", t)
        if m:
            specs["oring_dash"] = m.group(1)
        if "buna" in t or "nitrile" in t:
            specs["material"] = "buna"
        elif "viton" in t or "fkm" in t:
            specs["material"] = "viton"

    if "glove" in t:
        m = re.search(r"\b(?:size\s+)?(xxl|xl|xs|s|m|l|small|medium|large)\b", t)
        if m:
            specs["size"] = {"small": "s", "medium": "m", "large": "l"}.get(m.group(1), m.group(1))
        if "disposable" in t or "exam" in t:
            specs["glove_type"] = "disposable"
        elif "cut" in t:
            specs["glove_type"] = "cut_resistant"

    if "motor" in t:
        m = re.search(r"(\d+(?:\.\d+)?)\s*hp\b", t)
        if m:
            specs["hp"] = f"{float(m.group(1)):g}"
        m = re.search(r"(\d{3,4})\s*rpm", t)
        if m:
            specs["rpm"] = m.group(1)
        m = re.search(r"\b(1|3|single|three)[\s-]*ph(?:ase)?\b", t)
        if m:
            specs["phase"] = "1" if m.group(1) in ("1", "single") else "3"

    if "gasket" in t:
        m = re.search(rf"(?<![\d/])({SIZE_RE}){INCH_RE}", t)
        if m:
            specs["nominal_size"] = _inches(m.group(1))
        m = re.search(r"\b(150|300|600)\s*(?:#|lb)", t)
        if m:
            specs["pressure_class"] = m.group(1)

    if "element" in t or "filter" in t:
        m = re.search(r"(\d+)\s*(?:micron|um|\u00b5m?)\b", t)
        if m:
            specs["micron"] = m.group(1)
        if "cellulose" in t:
            specs["media"] = "cellulose"
        elif "glass" in t or "microglass" in t:
            specs["media"] = "glass"

    m = re.search(r"\bjic\s*-?\s*(\d{2})\b", t)
    if m:
        specs["jic_size"] = m.group(1)
        if re.search(r"\btee\b", t):
            specs["fitting_shape"] = "tee"
        elif re.search(r"\belbow\b|\b90\b", t):
            specs["fitting_shape"] = "elbow45" if re.search(r"\b45\b", t) else "elbow90"
        elif re.search(r"\b(?:straight|connector)\b", t):
            specs["fitting_shape"] = "straight"

    if "valve" in t:
        m = re.search(rf"(?<![\d/])({SIZE_RE})(?:{INCH_RE}|(?=\s+(?:brass|ss|stainless|316|304|ball|lead)\b))", t)
        if m:
            specs["nominal_size"] = _inches(m.group(1))
        if re.search(r"\b(?:316|304)\b|stainless|\bss\b", t):
            specs["valve_material"] = "stainless"
        elif "brass" in t:
            specs["valve_material"] = "brass"

    if "grease" in t:
        if "food" in t or re.search(r"\bh1\b", t):
            specs["food_grade"] = "yes"
        elif "lithium" in t:
            specs["food_grade"] = "no"

    return specs


# --------------------------------------------------------------------------
# Word overlap
# --------------------------------------------------------------------------

def content_words(text: str) -> List[str]:
    out = []
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) < 3 or w in _STOPWORDS:
            continue
        if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.append(_SYNONYMS.get(w, w))
    return out


class DescriptionIndex:
    def __init__(self, products: List[Product]):
        # Discontinued products are reached only through their replacement, never proposed directly.
        self.products = [p for p in products if p.status == "active"]
        products = self.products
        self.specs = {p.part_number: extract_specs(p.description) for p in products}
        self.words = {p.part_number: set(content_words(p.description + " " + p.category)) for p in products}
        df = Counter(w for ws in self.words.values() for w in ws)
        n = len(products)
        self.idf = {w: math.log((n + 1) / (c + 0.5)) for w, c in df.items()}
        self.unknown_idf = math.log((n + 1) / 0.5)

    def score(self, text: str, unit: Optional[str] = None) -> List[Tuple[float, Product]]:
        q_specs = extract_specs(text)
        q_words = set(content_words(text))
        total_w = sum(self.idf.get(w, self.unknown_idf) for w in q_words)
        scored = []
        for p in self.products:
            p_specs = self.specs[p.part_number]
            if any(k in p_specs and p_specs[k] != v for k, v in q_specs.items()):
                continue
            word_score = (
                sum(self.idf[w] for w in q_words & self.words[p.part_number]) / total_w if total_w else 0.0
            )
            if q_specs:
                spec_score = sum(1 for k, v in q_specs.items() if p_specs.get(k) == v) / len(q_specs)
                score = 0.7 * spec_score + 0.3 * word_score
            else:
                score = word_score
            scored.append((min(score, 1.0), p))
        scored.sort(key=lambda sp: (-sp[0], sp[1].part_number))
        return scored


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------

def _follow_replacement(product: Product, catalog: Catalog, result: MatchResult) -> Product:
    if product.status == "discontinued" and product.replaced_by in catalog.products:
        replacement = catalog.products[product.replaced_by]
        result.flags.append(schema.DISCONTINUED_REPLACED)
        result.notes.append(
            f"{product.part_number} is discontinued; substituted its replacement {replacement.part_number}."
        )
        return replacement
    if product.status != "active":
        result.flags.append(schema.NEEDS_HUMAN_REVIEW)
        result.notes.append(f"{product.part_number} has status '{product.status}' and no replacement.")
    return product


def _check_against_description(result: MatchResult, description: str):
    """Compare the cross-referenced product with the customer's own description of the item."""
    q_specs = extract_specs(description)
    if not q_specs or result.part is None:
        return
    p_specs = extract_specs(result.part.description)
    conflicts = [k for k, v in q_specs.items() if k in p_specs and p_specs[k] != v]
    if conflicts:
        result.flags.append(schema.XREF_DESCRIPTION_CONFLICT)
        result.notes.append(
            f"Customer description disagrees with {result.part.part_number} on "
            f"{', '.join(conflicts)}; check the cross-reference."
        )
        result.confidence = min(result.confidence, 0.5)
    elif any(p_specs.get(k) == v for k, v in q_specs.items()) and schema.XREF_UNVERIFIED in result.flags:
        # An unverified row the customer's description confirms needs no extra review.
        result.flags.remove(schema.XREF_UNVERIFIED)
        result.confidence = round(result.confidence + 0.1, 2)


def is_stale(last_verified: str, today: Optional[date] = None) -> bool:
    """A cross-reference row not verified within XREF_STALE_AFTER_DAYS."""
    try:
        verified = date.fromisoformat(last_verified)
    except ValueError:
        return True
    return ((today or date.today()) - verified).days > XREF_STALE_AFTER_DAYS


def _cross_reference(refs: List[CrossRef], catalog: Catalog) -> MatchResult:
    result = MatchResult(method="cross_reference", confidence=0.97)
    targets = sorted({r.ridgeline_part_number for r in refs})
    ref = max(refs, key=lambda r: r.last_verified or "")
    if len(targets) > 1 or any("dup" in r.notes.lower() or "confirm" in r.notes.lower() for r in refs):
        result.flags.append(schema.AMBIGUOUS_MATCH)
        result.notes.append(
            f"Cross-reference lists {ref.competitor_part_number} more than once ({', '.join(targets)}); "
            f"chose the most recently verified."
        )
        result.confidence = 0.5
    notes = ref.notes.lower()
    if "close sub" in notes:
        result.flags.append(schema.XREF_CLOSE_SUB)
        result.notes.append("Cross-reference marks this as a close substitute, not an exact equivalent.")
        result.confidence = min(result.confidence, 0.75)
    if "pkg qty" in notes:
        result.flags.append(schema.XREF_PKG_QTY_DIFFERS)
        result.notes.append("Package quantity differs from the competitor part; check the quoted quantity.")
        result.confidence = min(result.confidence, 0.85)
    if ref.notes and not any(k in notes for k in ("close sub", "pkg qty", "dup", "confirm")):
        result.notes.append(f'Cross-reference note: "{ref.notes}".')
    if not ref.last_verified:
        result.flags.append(schema.XREF_UNVERIFIED)
        result.confidence -= 0.1
    elif is_stale(ref.last_verified):
        result.confidence -= 0.05

    product = catalog.products.get(ref.ridgeline_part_number)
    if product is None:
        result.flags.append(schema.UNKNOWN_PART_NUMBER)
        result.notes.append(f"Cross-reference points to {ref.ridgeline_part_number}, which is not in the catalog.")
        result.method, result.confidence = None, None
        return result
    replaced = _follow_replacement(product, catalog, result)
    if replaced is not product:
        result.notes[-1] = (
            f"Cross-reference points to {product.part_number}, which is discontinued and replaced by "
            f"{replaced.part_number}; substituted the replacement."
        )
        result.confidence -= 0.05
    result.part = replaced
    result.confidence = round(max(result.confidence, 0.0), 2)
    return result


def _describe(candidates: List[Tuple[float, Product]], limit: int = 3) -> str:
    return "; ".join(f"{p.part_number} ({p.description})" for _, p in candidates[:limit])


def _description_match(text: str, unit: Optional[str], index: DescriptionIndex) -> MatchResult:
    result = MatchResult()
    scored = index.score(text, unit)
    if not scored or scored[0][0] < NOT_CARRIED_MAX:
        result.flags.append(schema.NOT_CARRIED)
        result.notes.append("No catalog product resembles this line; Ridgeline may not carry it.")
        return result

    best_score, best = scored[0]
    confidence = min(best_score, DESCRIPTION_CONFIDENCE_CAP)
    if not extract_specs(text):
        # Nothing to contradict a word-only match, e.g. "hydraulic oil AW68" vs the only AW46 we carry.
        confidence = min(confidence, WORD_ONLY_CONFIDENCE_CAP)
        result.notes.append("Matched on words only; no product specs to confirm it.")
    close = [sp for sp in scored if best_score - sp[0] <= AMBIGUOUS_MARGIN]
    if len(close) > 1:
        same_unit = [sp for sp in close if unit and sp[1].unit == unit]
        if len(same_unit) == 1:
            best = same_unit[0][1]
            others = [sp for sp in close if sp[1] is not best]
            result.notes.append(
                f"Chose {best.part_number} because it is the only close match sold by the {unit}; "
                f"also possible: {_describe(others)}."
            )
            confidence = min(confidence, 0.75)
        else:
            result.flags.append(schema.AMBIGUOUS_MATCH)
            result.notes.append(f"Several products fit equally well: {_describe(close)}.")
            confidence = min(confidence, 0.5)
    if best_score < DESCRIPTION_MATCH_MIN:
        result.flags.append(schema.LOW_CONFIDENCE)
        result.notes.append(f"Weak description match; closest products: {_describe(scored)}.")

    result.part, result.method, result.confidence = best, "description", round(confidence, 2)
    return result


def match_line(parsed: ParsedLine, catalog: Catalog, index: DescriptionIndex) -> MatchResult:
    text = parsed.description

    if parsed.refers_to_line is None and _REFERENCE.search(parsed.as_written):
        result = MatchResult(flags=[schema.NEEDS_HUMAN_REVIEW])
        candidates = [sp for sp in index.score(text, parsed.unit) if sp[0] >= NOT_CARRIED_MAX]
        same_unit = [sp for sp in candidates if sp[1].unit == parsed.unit]
        candidates = same_unit or candidates
        note = "Refers to a previous order that is not in the data; not guessed."
        if candidates:
            note += f" Plausible products: {_describe(candidates)}."
        result.notes.append(note)
        return result

    m = _RL_PART.search(text)
    if m:
        pn = m.group(0).upper()
        product = catalog.products.get(pn)
        if product is None:
            return MatchResult(
                flags=[schema.UNKNOWN_PART_NUMBER],
                notes=[f"{pn} is not in the Ridgeline catalog."],
            )
        result = MatchResult(method="ridgeline_part_number", confidence=0.99)
        result.part = _follow_replacement(product, catalog, result)
        return result

    unmatched_competitor = None
    for token in re.split(r"[\s,;]+", text):
        token = token.strip("()[].:")
        if not token:
            continue
        refs = catalog.cross_refs.get(normalize_competitor_pn(token))
        if refs:
            result = _cross_reference(refs, catalog)
            _check_against_description(result, text.replace(token, " "))
            return result
        if _COMPETITOR_LIKE.match(token.upper()) and not unmatched_competitor:
            unmatched_competitor = token

    if unmatched_competitor:
        rest = text.replace(unmatched_competitor, " ")
        result = _description_match(rest, parsed.unit, index) if content_words(rest) else MatchResult()
        note = f"{unmatched_competitor} is not in the cross-reference sheet"
        if result.part is not None and not result.flags:
            result.notes.insert(0, note + "; matched from the description.")
            return result
        if schema.NOT_CARRIED in result.flags:
            return MatchResult(flags=[schema.NO_CROSS_REFERENCE, schema.NOT_CARRIED],
                               notes=[note + "; no similar catalog product, Ridgeline may not carry it."])
        return MatchResult(flags=[schema.NO_CROSS_REFERENCE], notes=[note + "."])

    return _description_match(text, parsed.unit, index)
