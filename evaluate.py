"""Compare outputs/ with answer_key/ and write evaluation/results.json.

Lines are paired by their line number. Metrics:
- extraction_accuracy: share of answer-key lines whose quantity and unit we reproduced
  (a missing or extra line counts as wrong).
- match_precision: of the lines where we proposed a part number, the share that is right.
- match_recall: of the answer-key lines with an expected part number, the share we got.
"""

import json
import sys
from pathlib import Path

from quote_desk.pipeline import REVIEW_THRESHOLD

ROOT = Path(__file__).resolve().parent


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


def evaluate(outputs_dir: Path = ROOT / "outputs", key_dir: Path = ROOT / "answer_key") -> dict:
    totals = dict(key_lines=0, extracted=0, proposed=0, proposed_right=0, expected=0, expected_found=0,
                  method_right=0, flagged_key=0, flagged_key_reviewed=0, clean_key=0, clean_key_auto=0)
    per_rfq = {}
    mismatches = []

    for key_path in sorted(key_dir.glob("*.json")):
        out_path = outputs_dir / key_path.name
        if not out_path.exists():
            per_rfq[key_path.stem] = "missing output"
            continue
        key = json.loads(key_path.read_text())
        out = json.loads(out_path.read_text())
        ours = {line["line"]: line for line in out["lines"]}
        right = 0

        for exp in key["lines"]:
            got = ours.get(exp["line"], {})
            totals["key_lines"] += 1
            where = f"{key_path.stem} line {exp['line']}"

            if got.get("quantity") == exp["quantity"] and got.get("unit") == exp["unit"]:
                totals["extracted"] += 1
            else:
                mismatches.append(f"{where}: quantity/unit {got.get('quantity')} {got.get('unit')}, "
                                  f"expected {exp['quantity']} {exp['unit']}")

            expected_pn, got_pn = exp["expected_part_number"], got.get("ridgeline_part_number")
            if got_pn is not None:
                totals["proposed"] += 1
                totals["proposed_right"] += got_pn == expected_pn
            if expected_pn is not None:
                totals["expected"] += 1
                totals["expected_found"] += got_pn == expected_pn
            if got_pn != expected_pn:
                mismatches.append(f"{where}: part {got_pn}, expected {expected_pn}")
            else:
                right += 1
            totals["method_right"] += got.get("match_method") == exp["match_method"]

            if exp["flags"]:
                totals["flagged_key"] += 1
                totals["flagged_key_reviewed"] += bool(got.get("needs_review"))
            else:
                totals["clean_key"] += 1
                totals["clean_key_auto"] += got.get("needs_review") is False

        extra = len(out["lines"]) - len(key["lines"])
        if extra > 0:
            mismatches.append(f"{key_path.stem}: {extra} extra line(s)")
        if out.get("customer_id") != key.get("customer_id"):
            mismatches.append(f"{key_path.stem}: customer {out.get('customer_id')}, expected {key.get('customer_id')}")
        per_rfq[key_path.stem] = f"{right}/{len(key['lines'])} part numbers right"

    return {
        "threshold": REVIEW_THRESHOLD,
        "extraction_accuracy": _ratio(totals["extracted"], totals["key_lines"]),
        "match_precision": _ratio(totals["proposed_right"], totals["proposed"]),
        "match_recall": _ratio(totals["expected_found"], totals["expected"]),
        "additional_metrics": {
            "answer_key_lines": totals["key_lines"],
            "match_method_accuracy": _ratio(totals["method_right"], totals["key_lines"]),
            "flagged_lines_sent_to_review": _ratio(totals["flagged_key_reviewed"], totals["flagged_key"]),
            "clean_lines_passed_without_review": _ratio(totals["clean_key_auto"], totals["clean_key"]),
            "per_rfq": per_rfq,
            "mismatches": mismatches,
        },
    }


def main() -> int:
    results = evaluate()
    target = ROOT / "evaluation" / "results.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
