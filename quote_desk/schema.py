"""Output schema for a draft quote. Mirrors the answer key, validated with pydantic."""

from typing import List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

MatchMethod = Literal["ridgeline_part_number", "cross_reference", "description", "llm"]

UNITS = ("EA", "BX", "CS", "PR", "PK", "RL", "FT")

# Flags shared with the answer key.
NEEDS_HUMAN_REVIEW = "needs_human_review"
NOT_CARRIED = "not_carried"
DISCONTINUED_REPLACED = "discontinued_replaced"
STUB = "stub"

# Pipeline-specific flags.
QUANTITY_MISSING = "quantity_missing"
UNIT_MISMATCH = "unit_mismatch"
UNIT_CONVERSION = "unit_conversion"
AMBIGUOUS_MATCH = "ambiguous_match"
LOW_CONFIDENCE = "low_confidence"
NO_CROSS_REFERENCE = "no_cross_reference"
XREF_CLOSE_SUB = "xref_close_sub"
XREF_PKG_QTY_DIFFERS = "xref_pkg_qty_differs"
XREF_UNVERIFIED = "xref_unverified"
XREF_DESCRIPTION_CONFLICT = "xref_description_conflict"
UNIT_UNRECOGNIZED = "unit_unrecognized"
UNKNOWN_PART_NUMBER = "unknown_part_number"
AMENDED_IN_THREAD = "amended_in_thread"
UNPARSED = "unparsed"


class QuoteLine(BaseModel):
    line: int = Field(ge=1)
    as_written: str = Field(min_length=1)
    quantity: Optional[Union[int, float]] = None
    unit: Optional[str] = None
    ridgeline_part_number: Optional[str] = Field(default=None, pattern=r"^RL\d{6}$")
    match_method: Optional[MatchMethod] = None
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    needs_review: bool
    flags: List[str] = Field(default_factory=list)
    note: Optional[str] = None

    @field_validator("unit")
    @classmethod
    def _known_unit(cls, v):
        if v is not None and v not in UNITS:
            raise ValueError(f"unknown unit {v!r}")
        return v

    @field_validator("quantity")
    @classmethod
    def _positive_quantity(cls, v):
        if v is not None and v <= 0:
            raise ValueError("quantity must be positive")
        return v


class DraftQuote(BaseModel):
    rfq_id: str
    customer_id: Optional[str]
    customer_name: Optional[str] = None
    lines: List[QuoteLine] = Field(min_length=1)
    non_item_rows: Optional[List[str]] = None

    def to_json_dict(self) -> dict:
        data = self.model_dump()
        for line in data["lines"]:
            if line["note"] is None:
                del line["note"]
        if data["non_item_rows"] is None:
            del data["non_item_rows"]
        return data
