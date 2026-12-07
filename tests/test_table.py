from quote_desk.sources.table import AS_WRITTEN_PART_AND_DESC, extract_table


def test_columns_found_by_name_in_any_order():
    rows = [
        ["Clearwater Bottling Co.", None, None],
        ["UOM", "Qty", "Description", "Part #"],
        ["EA", "12", "Ball bearing 6206 ZZ shielded", "APX-BB-6206ZZ"],
        ["PAIL", "2", "Hydraulic oil AW46", ""],
        [None, None, "Deliver to Plant 2", None],
    ]
    out = extract_table(rows)
    assert out.found_header
    first, second = out.lines
    assert (first.as_written, first.quantity, first.unit) == ("APX-BB-6206ZZ", 12, "EA")
    assert first.description == "APX-BB-6206ZZ Ball bearing 6206 ZZ shielded"
    assert (second.as_written, second.unit, second.unit_raw) == ("Hydraulic oil AW46", None, "PAIL")
    assert out.non_item_rows == ["Deliver to Plant 2"]


def test_quantity_cell_with_words():
    rows = [["Part #", "Qty"], ["RL159429", "2 boxes"], ["RL159429", "a few"]]
    boxes, vague = extract_table(rows).lines
    assert (boxes.quantity, boxes.unit) == (2, "BX")
    assert vague.quantity is None and vague.asides == ["qty: a few"]


def test_item_column_holding_part_numbers_is_the_part_column():
    rows = [["Item #", "Desc.", "Qty", "UOM", "Notes"],
            ["NF-220418", "3/4 brass ball valve FP", 15, "EA", None],
            [None, 'same as above but 1/2"', 10, "EA", "same spec as line 2"]]
    first, second = extract_table(rows, AS_WRITTEN_PART_AND_DESC).lines
    assert (first.part, first.as_written) == ("NF-220418", "NF-220418 3/4 brass ball valve FP")
    assert (second.part, second.as_written, second.asides) == (None, 'same as above but 1/2"', ["same spec as line 2"])


def test_item_column_holding_line_numbers_stays_the_line_column():
    rows = [["Item", "Part Number", "Qty"], [1, "APX-VB-B55", 4], [2, "APX-BV-SS100", 3]]
    lines = extract_table(rows).lines
    assert [l.part for l in lines] == ["APX-VB-B55", "APX-BV-SS100"]


def test_no_header_means_no_lines():
    out = extract_table([["hello", "world"], ["1", "2"]])
    assert not out.found_header and out.lines == []
