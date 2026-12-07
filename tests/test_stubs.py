from pathlib import Path

import pytest

from quote_desk import schema
from quote_desk.catalog import Catalog
from quote_desk.matching import DescriptionIndex
from quote_desk.pipeline import build_draft

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def deps():
    catalog = Catalog()
    return catalog, DescriptionIndex(list(catalog.products.values()))


def _assert_stub(draft, rfq_id, reason_contains):
    assert draft.rfq_id == rfq_id
    assert len(draft.lines) == 1
    line = draft.lines[0]
    assert (line.line, line.as_written, line.needs_review, line.flags) == (1, "entire RFQ", True, [schema.STUB])
    assert reason_contains in line.note
    assert line.ridgeline_part_number is None and line.match_method is None


def test_photo_rfq_is_stubbed(deps):
    draft = build_draft(ROOT / "rfqs" / "rfq_04_handwritten.png", *deps)
    _assert_stub(draft, "rfq_04_handwritten", "photo source: needs OCR or a vision model")


@pytest.mark.parametrize("name, reason", [
    ("order.csv", "CSV source"),
    ("order.xls", "legacy Excel"),
    ("order.docx", "Word document"),
    ("order.zzz", "unsupported file type '.zzz'"),
    ("order.JPG", "photo source"),
])
def test_unsupported_types_are_stubbed(tmp_path, deps, name, reason):
    path = tmp_path / name
    path.write_bytes(b"part,qty\nRL159429,3\n")
    _assert_stub(build_draft(path, *deps), path.stem, reason)


def test_corrupt_file_is_stubbed_not_crashed(tmp_path, deps, caplog):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not really a pdf")
    _assert_stub(build_draft(path, *deps), "broken", "could not read broken.pdf")
    assert "failed to read broken.pdf" in caplog.text
    assert caplog.records[-1].exc_info is not None
