"""Score the extractors against reviewed ground truth.

Metrics
- SOV rows: a row counts as correct only if every canonical field matches.
- SOV fields: share of individual field values that match.
- Validation issues: precision and recall of (location, issue code) pairs.
- Slip terms: a term counts as correct only if kind, peril, currency, amount,
  percent, minimum and basis all match. Missing and extra terms are listed.

Exits with status 1 if any score falls below the thresholds, so it can gate CI.

    python evals/run_evals.py            # readable report
    python evals/run_evals.py --json     # machine-readable
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from insurance_docs_mcp import slips, sov  # noqa: E402

FIELDS = ["location_id", "address", "city", "postcode", "country", "construction", "occupancy",
          "year_built", "building_value", "contents_value", "bi_value", "tiv"]
SLIP_FIELDS = ["kind", "peril", "currency", "amount", "percent", "minimum", "basis"]
THRESHOLDS = {"sov_row_accuracy": 1.0, "issue_recall": 1.0, "issue_precision": 1.0, "slip_term_accuracy": 1.0}


def _key(term: dict) -> tuple:
    return tuple(str(term.get(f)).strip().lower() for f in SLIP_FIELDS)


def eval_sov(truth: dict) -> dict:
    rows_total = rows_ok = fields_total = fields_ok = 0
    tp = fp = fn = 0
    mismatches, issue_errors = [], []
    for file, expected in truth.items():
        result = sov.extract_sov(ROOT / "data" / "documents" / file)
        got = {loc["location_id"]: loc for loc in result.locations}
        for exp in expected["rows"]:
            rows_total += 1
            loc = got.get(exp["location_id"])
            row_ok = loc is not None
            for f in FIELDS:
                fields_total += 1
                if loc is not None and loc.get(f) == exp[f]:
                    fields_ok += 1
                else:
                    row_ok = False
                    mismatches.append({"file": file, "location_id": exp["location_id"], "field": f,
                                       "expected": exp[f], "got": None if loc is None else loc.get(f)})
            rows_ok += row_ok
        extra = set(got) - {r["location_id"] for r in expected["rows"]}
        for lid in sorted(extra):
            mismatches.append({"file": file, "location_id": lid, "field": "*", "expected": None, "got": "extra row"})

        found = {(i["location_id"], i["code"]) for i in sov.validate_sov(result)}
        wanted = {(i["location_id"], i["code"]) for i in expected["issues"]}
        tp += len(found & wanted)
        fp += len(found - wanted)
        fn += len(wanted - found)
        issue_errors += [{"file": file, "missed": m} for m in sorted(wanted - found)]
        issue_errors += [{"file": file, "unexpected": u} for u in sorted(found - wanted)]
    return {
        "sov_rows": rows_total,
        "sov_row_accuracy": rows_ok / rows_total if rows_total else 0.0,
        "sov_field_accuracy": fields_ok / fields_total if fields_total else 0.0,
        "issue_precision": tp / (tp + fp) if tp + fp else 1.0,
        "issue_recall": tp / (tp + fn) if tp + fn else 1.0,
        "sov_mismatches": mismatches,
        "issue_errors": issue_errors,
    }


def eval_slips(truth: dict) -> dict:
    total = ok = 0
    missing, extra = [], []
    for file, expected in truth.items():
        result = slips.extract_slip_terms(ROOT / "data" / "documents" / file)
        got = [_key(t) for t in result["sublimits"] + result["deductibles"]]
        want = [_key(t) for t in expected]
        total += len(want)
        remaining = list(got)
        for w in want:
            if w in remaining:
                ok += 1
                remaining.remove(w)
            else:
                missing.append({"file": file, "term": dict(zip(SLIP_FIELDS, w))})
        extra += [{"file": file, "term": dict(zip(SLIP_FIELDS, g))} for g in remaining]
    return {
        "slip_terms": total,
        "slip_term_accuracy": ok / total if total else 0.0,
        "slip_missing": missing,
        "slip_extra": extra,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    truth_dir = ROOT / "data" / "ground_truth"
    report = {
        **eval_sov(json.loads((truth_dir / "sov.json").read_text())),
        **eval_slips(json.loads((truth_dir / "slips.json").read_text())),
    }
    failed = {k: report[k] for k, t in THRESHOLDS.items() if report[k] < t}
    report["passed"] = not failed

    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(f"SOV rows:            {report['sov_row_accuracy']:.1%} of {report['sov_rows']} rows fully correct")
        print(f"SOV fields:          {report['sov_field_accuracy']:.1%} of field values correct")
        print(f"Validation issues:   precision {report['issue_precision']:.1%}, recall {report['issue_recall']:.1%}")
        print(f"Slip terms:          {report['slip_term_accuracy']:.1%} of {report['slip_terms']} terms fully correct")
        for m in report["sov_mismatches"][:20]:
            print("  SOV mismatch:", m)
        for e in report["issue_errors"]:
            print("  Issue:", e)
        for m in report["slip_missing"]:
            print("  Slip missing:", m)
        for x in report["slip_extra"]:
            print("  Slip extra:", x)
        print("PASSED" if report["passed"] else f"FAILED: {failed}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
