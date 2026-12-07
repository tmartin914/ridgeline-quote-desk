from pathlib import Path

import pytest

from quote_desk import schema
from quote_desk.amendments import ThreadMessage, apply_thread_changes
from quote_desk.catalog import Catalog
from quote_desk.lines import parse_line
from quote_desk.matching import DescriptionIndex
from quote_desk.pipeline import build_draft

ROOT = Path(__file__).resolve().parent.parent


def _lines():
    return [parse_line(t) for t in (
        "3 HP TEFC motor, 1800 rpm, 3 phase - qty 2",
        '2" flange gaskets 150# - qty 20',
        "food grade grease cartridges - 3 cases",
    )]


def _apply(body, lines=None):
    lines = lines or _lines()
    result = apply_thread_changes(lines, [ThreadMessage("Rick Dawson", body)])
    return lines, result


def test_spec_swap_changes_only_the_matching_number():
    lines, _ = _apply("Nina - make the motor 5HP not 3, the 3 won't handle the new mixer.")
    motor = lines[0]
    assert motor.description == "5 HP TEFC motor, 1800 rpm, 3 phase"
    assert motor.thread_changed and motor.quantity == 2
    assert motor.thread_notes == ['Rick Dawson wrote "make the motor 5HP not 3": 3 HP changed to 5 HP.']


def test_quantity_change():
    lines, _ = _apply("And bump the gaskets to 40, we're doing both lines.")
    assert lines[1].quantity == 40 and lines[1].thread_changed
    assert not lines[0].thread_changed and not lines[2].thread_changed


def test_no_change_is_noted_not_flagged():
    lines, _ = _apply("Grease is fine as is.")
    assert not lines[2].thread_changed and not lines[2].thread_unclear
    assert "no change" in lines[2].thread_notes[0]


def test_cancellation_goes_to_review():
    lines, _ = _apply("Actually we don't need the grease anymore.")
    assert lines[2].thread_unclear


def test_change_that_cannot_be_applied_goes_to_review():
    lines, _ = _apply("make the motor 10HP not 7")
    assert lines[0].thread_unclear and not lines[0].thread_changed
    assert lines[0].description.startswith("3 HP")


def test_change_with_no_matching_line_is_reported():
    lines, result = _apply("bump the hoses to 12")
    assert result.unattached == ['Rick Dawson: "bump the hoses to 12"']
    assert not any(l.thread_changed for l in lines)


@pytest.fixture(scope="module")
def chain():
    catalog = Catalog()
    return build_draft(ROOT / "rfqs" / "rfq_05_forwarded_chain.txt", catalog,
                       DescriptionIndex(list(catalog.products.values())))


def test_forwarded_chain_draft(chain):
    assert chain.customer_id == "C1009"
    motor, gaskets, grease = chain.lines
    assert (motor.ridgeline_part_number, motor.quantity, motor.unit) == ("RL110322", 2, "EA")
    assert (gaskets.ridgeline_part_number, gaskets.quantity, gaskets.unit) == ("RL118373", 40, "EA")
    assert (grease.ridgeline_part_number, grease.quantity, grease.unit) == ("RL184696", 3, "CS")
    assert motor.flags == gaskets.flags == [schema.AMENDED_IN_THREAD]
    assert motor.needs_review and gaskets.needs_review and not grease.needs_review
    assert motor.as_written == "3 HP TEFC motor, 1800 rpm, 3 phase - qty 2"
    assert chain.non_item_rows is None
