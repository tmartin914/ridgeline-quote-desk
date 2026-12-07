"""Build draft quotes for RFQs and write them to outputs/<rfq>.json.

    python run_pipeline.py                     # every RFQ in rfqs/
    python run_pipeline.py rfqs/rfq_01_email.txt
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from quote_desk.catalog import Catalog
from quote_desk.matching import DescriptionIndex
from quote_desk.pipeline import build_draft

ROOT = Path(__file__).resolve().parent


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rfqs", nargs="*", type=Path, help="RFQ files (default: all of rfqs/)")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    catalog = Catalog()
    index = DescriptionIndex(list(catalog.products.values()))
    paths = args.rfqs or sorted(p for p in (ROOT / "rfqs").iterdir() if not p.name.startswith("."))
    args.out.mkdir(exist_ok=True)

    for path in paths:
        draft = build_draft(path, catalog, index)
        target = args.out / f"{draft.rfq_id}.json"
        target.write_text(json.dumps(draft.to_json_dict(), indent=2) + "\n")
        review = sum(line.needs_review for line in draft.lines)
        if "stub" in draft.lines[0].flags:
            print(f"stub   {target.relative_to(ROOT)}: {draft.lines[0].note}")
        else:
            print(f"wrote  {target.relative_to(ROOT)}: {len(draft.lines)} lines, {review} need review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
