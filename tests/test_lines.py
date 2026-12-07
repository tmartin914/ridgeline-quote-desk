import pytest

from quote_desk.lines import parse_line


@pytest.mark.parametrize(
    "text, quantity, unit, description",
    [
        ("20 ea 6204-2RS bearings", 20, "EA", "6204-2RS bearings"),
        ("10 A42 v-belts", 10, None, "A42 v-belts"),
        ("RL159429 x 3", 3, None, "RL159429"),
        ('1/2-13 x 2" grade 8 hex bolts, 2 boxes', 2, "BX", '1/2-13 x 2" grade 8 hex bolts'),
        ("Same grease cartridges as last order, 2 cases", 2, "CS", "Same grease cartridges as last order"),
        ("6205 bearings sealed qty 24", 24, None, "6205 bearings sealed"),
        ("forklift tires 18x7-8 x4", 4, None, "forklift tires 18x7-8"),
        ("NF-778812 x 4 (whatever you have thats equivalent)", 4, None, "NF-778812"),
        ("bolts 3/8 x 1 1/2 gr5 - 300 (we usually get boxes)", 300, None, "bolts 3/8 x 1 1/2 gr5"),
        ("3 HP TEFC motor, 1800 rpm, 3 phase - qty 2", 2, None, "3 HP TEFC motor, 1800 rpm, 3 phase"),
        ('2" flange gaskets 150# - qty 20', 20, None, '2" flange gaskets 150#'),
        ("food grade grease cartridges - 3 cases", 3, "CS", "food grade grease cartridges"),
    ],
)
def test_quantity_and_unit(text, quantity, unit, description):
    parsed = parse_line(text)
    assert (parsed.quantity, parsed.unit, parsed.description) == (quantity, unit, description)


def test_size_is_not_a_quantity():
    parsed = parse_line('1/2-13 x 2" grade 8 hex bolts')
    assert parsed.quantity is None


def test_large_leading_number_is_a_part_designation():
    parsed = parse_line("6205 bearings sealed")
    assert parsed.quantity is None


def test_vague_quantity_keeps_unit_but_no_number():
    parsed = parse_line("nitrile gloves L - a few boxes")
    assert parsed.quantity is None
    assert parsed.quantity_vague
    assert parsed.unit == "BX"
    assert parsed.description == "nitrile gloves L"


def test_missing_quantity():
    parsed = parse_line("o-rings 214 buna")
    assert parsed.quantity is None and not parsed.quantity_vague


def test_packaging_aside_is_only_a_hint():
    parsed = parse_line("bolts 3/8 x 1 1/2 gr5 - 300 (we usually get boxes)")
    assert parsed.unit is None
    assert parsed.unit_hint == "BX"
    assert parsed.asides == ["we usually get boxes"]
