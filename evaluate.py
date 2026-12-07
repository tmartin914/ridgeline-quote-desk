"""Compare outputs/ with answer_key/, print the metrics and write evaluation/results.json.

Lines are paired by their line number. Headline metrics:
- extraction_accuracy: share of answer-key lines whose quantity and unit we reproduced
  (a missing or extra line counts as wrong).
- match_precision: of the lines where we proposed a part number, the share that is right.
- match_recall: of the answer-key lines with an expected part number, the share we got.

Threshold evidence:
- threshold_sweep: for each candidate threshold, how many lines would skip review and how
  many wrong answers would slip through, on the real outputs.
- description_only: the same sweep after removing part numbers, so every line must be matched
  from its description. This is the fallback used whenever the cross-reference sheet is
  missing a competitor number, and the only part of the answer key where the pipeline makes
  mistakes, so it is what actually separates the thresholds.
"""

import json
import re
import sys
from pathlib import Path
from typing import Dict, List

from quote_desk.catalog import Catalog
from quote_desk.lines import ParsedLine, parse_line
from quote_desk.matching import DescriptionIndex, match_line
from quote_desk.pipeline import REVIEW_THRESHOLD, resolve_line_references
from quote_desk.sources.email import item_lines, parse_email
from quote_desk.sources.pdf import read_pdf
from quote_desk.sources.table import extract_table
from quote_desk.sources.xlsx import read_xlsx

ROOT = Path(__file__).resolve().parent
THRESHOLDS = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)
_PART_TOKEN = re.compile(r"\bRL\d{6}\b|\b[A-Z]{2,4}-[A-Z0-9-]*\d[A-Z0-9-]*\b")


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


def _auto_accepted(line: dict, threshold: float) -> bool:
    """The review rule from the pipeline, evaluated at an arbitrary threshold."""
    return (line.get("ridgeline_part_number") is not None and not line.get("flags")
            and line.get("quantity") is not None
            and (line.get("confidence") or 0) >= threshold)


def sweep(records: List[dict]) -> List[dict]:
    """records: {'line': output line, 'correct': bool}. One row per threshold."""
    rows = []
    for t in THRESHOLDS:
        auto = [r for r in records if _auto_accepted(r["line"], t)]
        wrong = [r for r in auto if not r["correct"]]
        rows.append({
            "threshold": t,
            "lines": len(records),
            "auto_accepted": len(auto),
            "review_rate": _ratio(len(records) - len(auto), len(records)),
            "wrong_auto_accepted": len(wrong),
            "auto_accept_precision": _ratio(len(auto) - len(wrong), len(auto)),
        })
    return rows


# --------------------------------------------------------------------------
# Description-only stress test
# --------------------------------------------------------------------------

def _source_lines(path: Path) -> List[ParsedLine]:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        email = parse_email(path.read_text())
        raw = next((item_lines(m.body) for m in email.messages if item_lines(m.body)), [])
        return [parse_line(r) for r in raw]
    if suffix == ".pdf":
        return extract_table(read_pdf(path).rows).lines
    if suffix in (".xlsx", ".xlsm"):
        return extract_table(read_xlsx(path).rows).lines
    return []


def description_only_records(key_dir: Path, catalog: Catalog, index: DescriptionIndex) -> List[dict]:
    records = []
    for key_path in sorted(key_dir.glob("*.json")):
        source = next((p for p in (ROOT / "rfqs").glob(key_path.stem + ".*")), None)
        if source is None:
            continue
        key = json.loads(key_path.read_text())
        lines = _source_lines(source)
        for parsed in lines:
            if parsed.part:
                parsed.description = parsed.description.replace(parsed.part, " ")
                parsed.part = None
            parsed.description = re.sub(r"\s+", " ", _PART_TOKEN.sub(" ", parsed.description)).strip()
        resolve_line_references(lines)
        for parsed, exp in zip(lines, key["lines"]):
            if exp["expected_part_number"] is None or not parsed.description:
                continue
            match = match_line(parsed, catalog, index)
            line = {
                "ridgeline_part_number": match.part.part_number if match.part else None,
                "confidence": match.confidence,
                "flags": match.flags,
                "quantity": parsed.quantity if parsed.quantity is not None else exp["quantity"],
            }
            records.append({
                "where": f"{key_path.stem} line {exp['line']}",
                "description": parsed.description,
                "line": line,
                "correct": line["ridgeline_part_number"] == exp["expected_part_number"],
                "expected": exp["expected_part_number"],
            })
    return records


# --------------------------------------------------------------------------
# Headline metrics
# --------------------------------------------------------------------------

def evaluate(outputs_dir: Path = ROOT / "outputs", key_dir: Path = ROOT / "answer_key") -> dict:
    totals: Dict[str, int] = dict(
        key_lines=0, extracted=0, as_written=0, proposed=0, proposed_right=0, expected=0,
        expected_found=0, method_right=0, flagged_key=0, flagged_key_reviewed=0, clean_key=0,
        clean_key_auto=0)
    per_rfq, mismatches, records = {}, [], []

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
            totals["as_written"] += got.get("as_written") == exp["as_written"]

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

            records.append({"line": got, "correct": got_pn == expected_pn and got.get("quantity") == exp["quantity"]
                            and got.get("unit") == exp["unit"]})

        extra = len(out["lines"]) - len(key["lines"])
        if extra > 0:
            mismatches.append(f"{key_path.stem}: {extra} extra line(s)")
        if out.get("customer_id") != key.get("customer_id"):
            mismatches.append(f"{key_path.stem}: customer {out.get('customer_id')}, expected {key.get('customer_id')}")
        per_rfq[key_path.stem] = f"{right}/{len(key['lines'])} part numbers right"

    catalog = Catalog()
    stress = description_only_records(key_dir, catalog, DescriptionIndex(list(catalog.products.values())))
    stress_right = sum(r["correct"] for r in stress)

    return {
        "threshold": REVIEW_THRESHOLD,
        "extraction_accuracy": _ratio(totals["extracted"], totals["key_lines"]),
        "match_precision": _ratio(totals["proposed_right"], totals["proposed"]),
        "match_recall": _ratio(totals["expected_found"], totals["expected"]),
        "additional_metrics": {
            "answer_key_lines": totals["key_lines"],
            "as_written_exact": _ratio(totals["as_written"], totals["key_lines"]),
            "match_method_accuracy": _ratio(totals["method_right"], totals["key_lines"]),
            "flagged_lines_sent_to_review": _ratio(totals["flagged_key_reviewed"], totals["flagged_key"]),
            "clean_lines_passed_without_review": _ratio(totals["clean_key_auto"], totals["clean_key"]),
            "per_rfq": per_rfq,
            "mismatches": mismatches,
            "threshold_sweep": sweep(records),
            "description_only": {
                "lines": len(stress),
                "top1_accuracy": _ratio(stress_right, len(stress)),
                "threshold_sweep": sweep(stress),
                "lines_detail": [
                    {"where": r["where"], "description": r["description"], "expected": r["expected"],
                     "got": r["line"]["ridgeline_part_number"], "confidence": r["line"]["confidence"],
                     "flags": r["line"]["flags"]}
                    for r in stress
                ],
            },
        },
    }


def _print_sweep(title: str, rows: List[dict]) -> None:
    print(f"\n{title}")
    print("  threshold  review_rate  auto_accepted  wrong_auto_accepted  auto_accept_precision")
    for r in rows:
        mark = "  <- chosen" if r["threshold"] == REVIEW_THRESHOLD else ""
        print(f"  {r['threshold']:>9.2f}  {r['review_rate']:>11.2f}  {r['auto_accepted']:>7}/{r['lines']:<5}"
              f"  {r['wrong_auto_accepted']:>19}  {r['auto_accept_precision']:>21.2f}{mark}")


def main() -> int:
    results = evaluate()
    target = ROOT / "evaluation" / "results.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(results, indent=2) + "\n")

    extra = results["additional_metrics"]
    print(f"extraction_accuracy  {results['extraction_accuracy']:.2f}")
    print(f"match_precision      {results['match_precision']:.2f}")
    print(f"match_recall         {results['match_recall']:.2f}")
    for name in ("as_written_exact", "match_method_accuracy", "flagged_lines_sent_to_review",
                 "clean_lines_passed_without_review"):
        print(f"{name:<34} {extra[name]:.2f}")
    for rfq, summary in extra["per_rfq"].items():
        print(f"  {rfq}: {summary}")
    for m in extra["mismatches"]:
        print(f"  mismatch: {m}")
    _print_sweep("Threshold sweep, pipeline outputs:", extra["threshold_sweep"])
    stress = extra["description_only"]
    _print_sweep(f"Threshold sweep, description only ({stress['lines']} lines, "
                 f"top-1 accuracy {stress['top1_accuracy']:.2f}):", stress["threshold_sweep"])
    for d in stress["lines_detail"]:
        status = "ok " if d["got"] == d["expected"] else "BAD"
        print(f"  {status} {d['where']:<28} conf={d['confidence']}  got={d['got']} expected={d['expected']}"
              f"  flags={d['flags']}  '{d['description']}'")
    print(f"\nwrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
