import json
from pathlib import Path

import pytest

from quote_desk.catalog import Catalog
from quote_desk.matching import DescriptionIndex
from quote_desk.pipeline import build_draft

ROOT = Path(__file__).resolve().parent.parent
KEYED_RFQS = ["rfq_01_email.txt", "rfq_02_clearwater.pdf", "rfq_03_tricounty.xlsx"]


@pytest.mark.parametrize("filename", KEYED_RFQS)
def test_draft_matches_answer_key(filename):
    rfq_id = Path(filename).stem
    catalog = Catalog()
    draft = build_draft(ROOT / "rfqs" / filename, catalog, DescriptionIndex(list(catalog.products.values())))
    key = json.loads((ROOT / "answer_key" / f"{rfq_id}.json").read_text())

    assert draft.customer_id == key["customer_id"]
    assert len(draft.lines) == len(key["lines"])
    for got, exp in zip(draft.lines, key["lines"]):
        assert got.as_written == exp["as_written"]
        assert (got.quantity, got.unit) == (exp["quantity"], exp["unit"])
        assert got.ridgeline_part_number == exp["expected_part_number"]
        assert got.match_method == exp["match_method"]
        assert got.needs_review == bool(exp["flags"])
        assert set(exp["flags"]) <= set(got.flags)
