from quote_desk.lines import ParsedLine, parse_line
from quote_desk.pipeline import resolve_line_references


def _line(description, part=None, asides=()):
    return ParsedLine(as_written=description, description=description, part=part, asides=list(asides))


def test_same_as_above_with_size_change():
    lines = [_line('NF-220420 1" brass ball valve FP', part="NF-220420"), _line('same as above but 1/2"')]
    resolve_line_references(lines)
    assert lines[1].refers_to_line == 1
    assert lines[1].description == '1/2" brass ball valve FP'
    assert not lines[1].resolution_failed


def test_explicit_line_number_in_notes_wins():
    lines = [
        _line("3/4 brass ball valve FP"),
        _line('1" brass ball valve FP'),
        _line("2 in flange gasket 150#"),
        _line("same as above but 1/2\"", asides=["same spec as line 2"]),
    ]
    resolve_line_references(lines)
    assert lines[3].refers_to_line == 2
    assert lines[3].description == '1/2" brass ball valve FP'


def test_change_that_is_not_a_size_goes_to_review():
    lines = [_line('1" brass ball valve FP'), _line("same as above but stainless")]
    resolve_line_references(lines)
    assert lines[1].resolution_failed


def test_reference_with_no_earlier_line_goes_to_review():
    lines = [_line("same as line 3")]
    resolve_line_references(lines)
    assert lines[0].resolution_failed


def test_previous_order_reference_is_not_a_line_reference():
    lines = [parse_line("Same grease cartridges as last order, 2 cases")]
    resolve_line_references(lines)
    assert lines[0].refers_to_line is None


def test_part_number_digits_are_not_sizes():
    lines = [_line("RL159429 roller chain"), _line('same as above but 2"')]
    resolve_line_references(lines)
    assert lines[1].resolution_failed
