"""rfq_06 has no answer key; these pin down the reviewed behaviour for each line."""

from pathlib import Path

import pytest

from quote_desk import schema
from quote_desk.catalog import Catalog
from quote_desk.matching import DescriptionIndex
from quote_desk.pipeline import build_draft

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def lines():
    catalog = Catalog()
    draft = build_draft(ROOT / "rfqs" / "rfq_06_messy.txt", catalog, DescriptionIndex(list(catalog.products.values())))
    assert draft.customer_id == "C1008"
    return draft.lines


def test_loose_bolt_count_converted_to_boxes(lines):
    bolts = lines[0]
    assert (bolts.ridgeline_part_number, bolts.quantity, bolts.unit) == ("RL142504", 3, "BX")
    assert schema.UNIT_CONVERSION in bolts.flags and bolts.needs_review
    assert "we usually get boxes" in bolts.note


def test_gloves_ordered_by_the_box_are_the_disposable_ones(lines):
    gloves = lines[1]
    assert gloves.ridgeline_part_number == "RL153354"
    assert gloves.quantity is None and gloves.unit == "BX"
    assert schema.QUANTITY_MISSING in gloves.flags
    assert schema.UNIT_MISMATCH not in gloves.flags
    assert gloves.confidence < 0.8 and gloves.needs_review


def test_unknown_competitor_part_keeps_customer_comment(lines):
    line = lines[2]
    assert line.ridgeline_part_number is None and line.quantity == 4
    assert schema.NO_CROSS_REFERENCE in line.flags
    assert "equivalent" in line.note


def test_sealed_bearing_is_2rs(lines):
    bearing = lines[3]
    assert (bearing.ridgeline_part_number, bearing.quantity, bearing.unit) == ("RL104165", 24, "EA")
    assert not bearing.needs_review


def test_forklift_tires_not_carried(lines):
    tires = lines[4]
    assert tires.ridgeline_part_number is None
    assert tires.flags == [schema.NOT_CARRIED]


def test_orings_matched_but_quantity_missing(lines):
    orings = lines[5]
    assert orings.ridgeline_part_number == "RL165909"
    assert orings.quantity is None and orings.unit == "PK"
    assert orings.flags == [schema.QUANTITY_MISSING]
