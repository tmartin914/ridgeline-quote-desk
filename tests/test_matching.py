from datetime import date

import pytest

from quote_desk import schema
from quote_desk.catalog import Catalog
from quote_desk.lines import parse_line
from quote_desk.matching import DescriptionIndex, extract_specs, is_stale, match_line


@pytest.fixture(scope="module")
def catalog():
    return Catalog()


@pytest.fixture(scope="module")
def index(catalog):
    return DescriptionIndex(list(catalog.products.values()))


def match(text, catalog, index):
    return match_line(parse_line(text), catalog, index)


def test_specs_agree_between_rfq_and_catalog_wording():
    assert extract_specs('1/2-13 x 2" grade 8 hex bolts') == extract_specs(
        "Hex cap screw 1/2-13 x 2 in, grade 8, yellow zinc, box of 100"
    )
    assert extract_specs("6205 bearings sealed")["seal"] == "2RS"
    assert extract_specs("bolts 3/8 x 1 1/2 gr5") == {"diameter": "0.375", "length": "1.5", "grade": "5"}


@pytest.mark.parametrize(
    "text, part, method",
    [
        ("20 ea 6204-2RS bearings", "RL171482", "description"),
        ("10 A42 v-belts", "RL112676", "description"),
        ("RL159429 x 3", "RL159429", "ridgeline_part_number"),
        ('1/2-13 x 2" grade 8 hex bolts, 2 boxes', "RL165435", "description"),
        ("APX-BB-6204RS x 10", "RL171482", "cross_reference"),
    ],
)
def test_confident_matches(text, part, method, catalog, index):
    result = match(text, catalog, index)
    assert (result.part.part_number, result.method) == (part, method)
    assert result.confidence >= 0.8
    assert result.flags == []


def test_fitting_specs_ignore_words_containing_tee():
    specs = extract_specs("Hydraulic fitting, JIC -08 (1/2 in) male to 1/2 in NPT male, 90 deg elbow, forged steel")
    assert specs == {"jic_size": "08", "fitting_shape": "elbow90"}
    assert extract_specs("JIC -08 x 1/2 NPT 90 elbow") == specs


def test_cross_reference_checked_against_customer_description(catalog, index):
    agrees = match("APX-VB-B55 V-belt B55", catalog, index)
    assert agrees.part.part_number == "RL125203" and agrees.flags == []
    unverified = match("APX-VB-B55", catalog, index)
    assert schema.XREF_UNVERIFIED in unverified.flags
    conflicts = match("APX-VB-B55 V-belt B60", catalog, index)
    assert schema.XREF_DESCRIPTION_CONFLICT in conflicts.flags


def test_unknown_competitor_part_matched_from_description(catalog, index):
    result = match("APX-FL-HE10 Hyd. return element 10 micron cellulose", catalog, index)
    assert (result.part.part_number, result.method, result.flags) == ("RL194646", "description", [])


def test_description_match_never_proposes_discontinued_products(catalog, index):
    result = match("JIC -08 x 1/2 NPT 90 elbow", catalog, index)
    assert result.part.part_number == "RL120374"
    assert schema.AMBIGUOUS_MATCH not in result.flags


def test_word_only_match_never_skips_review(catalog, index):
    result = match("hydraulic oil x 2", catalog, index)
    assert result.part is not None
    assert result.confidence < 0.8
    assert "words only" in " ".join(result.notes)


def test_cross_reference_staleness_is_age_based():
    today = date(2026, 12, 7)
    assert not is_stale("2025-01-22", today)
    assert not is_stale("2024-06-03", today)
    assert is_stale("2023-02-14", today)
    assert is_stale("not a date", today)


def test_reference_to_previous_order_is_not_guessed(catalog, index):
    result = match("Same grease cartridges as last order, 2 cases", catalog, index)
    assert result.part is None
    assert result.flags == [schema.NEEDS_HUMAN_REVIEW]


def test_discontinued_cross_reference_follows_replacement(catalog, index):
    result = match("APX-HF-JIC08-90 x 2", catalog, index)
    assert result.part.part_number == "RL120374"
    assert schema.DISCONTINUED_REPLACED in result.flags


def test_duplicate_cross_reference_is_ambiguous(catalog, index):
    result = match("NF-610338 x 5", catalog, index)
    assert schema.AMBIGUOUS_MATCH in result.flags
    assert result.confidence < 0.8


def test_unknown_competitor_part_is_flagged(catalog, index):
    result = match("NF-778812 x 4", catalog, index)
    assert result.part is None
    assert schema.NO_CROSS_REFERENCE in result.flags


def test_unknown_ridgeline_part_is_flagged(catalog, index):
    result = match("RL000001 x 1", catalog, index)
    assert result.part is None
    assert schema.UNKNOWN_PART_NUMBER in result.flags


def test_item_not_carried(catalog, index):
    result = match("forklift tires 18x7-8 x4", catalog, index)
    assert result.part is None
    assert schema.NOT_CARRIED in result.flags
