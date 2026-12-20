"""Statement of values (SOV) extraction and validation.

SOVs arrive as spreadsheets with title rows, synonym headers, currency strings,
blank rows and total rows. The extractor finds the header row, maps columns to
canonical fields and records the source cell of every value, so each extracted
number can be traced back to the spreadsheet.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

# Canonical field -> header synonyms (compared lower-case, punctuation stripped).
HEADER_SYNONYMS: dict[str, tuple[str, ...]] = {
    "location_id": ("loc", "loc #", "location", "location id", "location no", "site id", "loc id"),
    "address": ("address", "street address", "address line 1", "street"),
    "city": ("city", "town"),
    "postcode": ("postcode", "post code", "postal code", "zip", "zip code"),
    "country": ("country",),
    "construction": ("construction", "constr type", "construction type", "constr"),
    "occupancy": ("occupancy", "occupancy description", "occupation", "use"),
    "year_built": ("year built", "yr built", "year of construction", "built"),
    "building_value": ("building value", "buildings", "building", "bldg value", "buildings value"),
    "contents_value": ("contents value", "contents", "stock and contents"),
    "bi_value": ("bi value", "business interruption", "bi", "loss of rent", "bi annual value"),
    "tiv": ("tiv", "total insured value", "total value", "total sum insured"),
}
NUMERIC = {"building_value", "contents_value", "bi_value", "tiv"}
MIN_HEADER_MATCHES = 4
HEADER_SCAN_ROWS = 15

UK_POSTCODE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}$", re.IGNORECASE)
TIV_TOLERANCE = 1.0  # currency units


def _norm_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9# ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _lookup() -> dict[str, str]:
    table = {}
    for canonical, names in HEADER_SYNONYMS.items():
        for name in names:
            table[_norm_header(name)] = canonical
    return table


_HEADER_LOOKUP = _lookup()


def parse_money(value: Any) -> float | None:
    """Parse 1250000, '£1,250,000', 'GBP 1.25m' or '250k' into a number."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(",", "")
    text = re.sub(r"(gbp|usd|eur|£|\$|€)", "", text).strip()
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(m|mn|million|k|thousand)?", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit in ("m", "mn", "million"):
        number *= 1_000_000
    elif unit in ("k", "thousand"):
        number *= 1_000
    return number


def _clean_int(value: float | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if float(value).is_integer() else value


@dataclass
class SovResult:
    sheet: str
    header_row: int
    columns: dict[str, str]
    locations: list[dict[str, Any]] = field(default_factory=list)
    skipped_rows: list[dict[str, Any]] = field(default_factory=list)
    unmapped_headers: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "sheet": self.sheet,
            "header_row": self.header_row,
            "columns": self.columns,
            "location_count": len(self.locations),
            "total_tiv": _clean_int(sum(loc["tiv"] or 0 for loc in self.locations)),
            "locations": self.locations,
            "skipped_rows": self.skipped_rows,
            "unmapped_headers": self.unmapped_headers,
        }


def _find_header(rows: list[tuple]) -> tuple[int, dict[int, str], list[str]]:
    best = (-1, {}, [])
    for idx, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        mapping: dict[int, str] = {}
        unmapped: list[str] = []
        for col, cell in enumerate(row):
            key = _norm_header(cell)
            if not key:
                continue
            canonical = _HEADER_LOOKUP.get(key)
            if canonical and canonical not in mapping.values():
                mapping[col] = canonical
            else:
                unmapped.append(str(cell))
        if len(mapping) > len(best[1]):
            best = (idx, mapping, unmapped)
    if len(best[1]) < MIN_HEADER_MATCHES:
        raise ValueError("Could not find a header row with enough recognisable SOV columns")
    return best


def extract_sov(path: Path) -> SovResult:
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header_idx, mapping, unmapped = _find_header(rows)
    result = SovResult(
        sheet=ws.title,
        header_row=header_idx + 1,
        columns={canon: get_column_letter(col + 1) for col, canon in mapping.items()},
        unmapped_headers=unmapped,
    )

    for offset, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        values = {canon: (row[col] if col < len(row) else None) for col, canon in mapping.items()}
        if all(v in (None, "") for v in values.values()):
            continue  # blank row
        first = str(values.get("location_id") or values.get("address") or "").strip().lower()
        if first.startswith("total"):
            result.skipped_rows.append({"row": offset, "reason": "total row"})
            continue

        location: dict[str, Any] = {}
        cells: dict[str, str] = {}
        for col, canon in mapping.items():
            raw = row[col] if col < len(row) else None
            cells[canon] = f"{get_column_letter(col + 1)}{offset}"
            if canon in NUMERIC:
                location[canon] = _clean_int(parse_money(raw))
            elif canon == "year_built":
                try:
                    location[canon] = int(raw) if raw not in (None, "") else None
                except (TypeError, ValueError):
                    location[canon] = None
            else:
                text = str(raw).strip() if raw not in (None, "") else None
                location[canon] = text

        for canon in HEADER_SYNONYMS:
            location.setdefault(canon, None)
        if location["tiv"] is None:
            parts = [location[k] for k in ("building_value", "contents_value", "bi_value")]
            if any(p is not None for p in parts):
                location["tiv"] = _clean_int(sum(p or 0 for p in parts))
                cells["tiv"] = "computed: building + contents + BI"
        location["source"] = {"sheet": ws.title, "row": offset, "cells": cells}
        result.locations.append(location)

    wb.close()
    return result


def validate_sov(result: SovResult) -> list[dict[str, Any]]:
    """Return data-quality issues an underwriter would want fixed before pricing."""
    issues: list[dict[str, Any]] = []
    this_year = date.today().year
    seen = Counter(
        (str(loc["address"] or "").lower(), str(loc["postcode"] or "").replace(" ", "").lower())
        for loc in result.locations
    )
    first_seen: set[tuple[str, str]] = set()

    for loc in result.locations:
        lid = loc["location_id"]
        row = loc["source"]["row"]

        def add(code: str, message: str, severity: str = "warning") -> None:
            issues.append({"location_id": lid, "row": row, "code": code, "severity": severity, "message": message})

        postcode = loc["postcode"]
        if not postcode:
            add("missing_postcode", "Postcode is missing, so the location cannot be geocoded.", "error")
        elif not UK_POSTCODE.match(postcode):
            add("invalid_postcode", f"'{postcode}' is not a valid UK postcode.", "error")

        year = loc["year_built"]
        if year is not None and not (1700 <= year <= this_year):
            add("year_built_out_of_range", f"Year built {year} is outside 1700-{this_year}.")

        parts = [loc[k] for k in ("building_value", "contents_value", "bi_value")]
        stated = loc["tiv"]
        computed_tiv = "computed" in str(loc["source"]["cells"].get("tiv", ""))
        if stated is not None and not computed_tiv and all(p is not None for p in parts):
            expected = sum(parts)
            if abs(stated - expected) > TIV_TOLERANCE:
                add("tiv_mismatch", f"Stated TIV {stated:,.0f} differs from building + contents + BI = {expected:,.0f}.", "error")

        if not loc["construction"]:
            add("missing_construction", "Construction type is missing.")

        key = (str(loc["address"] or "").lower(), str(loc["postcode"] or "").replace(" ", "").lower())
        if seen[key] > 1:
            if key in first_seen:
                add("duplicate_address", "Same address and postcode as an earlier location.")
            first_seen.add(key)

    return issues


def portfolio_summary(result: SovResult) -> dict[str, Any]:
    def group(field_name: str) -> list[dict[str, Any]]:
        totals: dict[str, float] = {}
        counts: Counter = Counter()
        for loc in result.locations:
            k = loc[field_name] or "Unknown"
            totals[k] = totals.get(k, 0) + (loc["tiv"] or 0)
            counts[k] += 1
        return [
            {field_name: k, "locations": counts[k], "tiv": _clean_int(v)}
            for k, v in sorted(totals.items(), key=lambda kv: -kv[1])
        ]

    top = sorted(result.locations, key=lambda l: -(l["tiv"] or 0))[:5]
    return {
        "location_count": len(result.locations),
        "total_tiv": _clean_int(sum(l["tiv"] or 0 for l in result.locations)),
        "by_occupancy": group("occupancy"),
        "by_construction": group("construction"),
        "largest_locations": [
            {"location_id": l["location_id"], "address": l["address"], "city": l["city"], "tiv": l["tiv"],
             "source_row": l["source"]["row"]}
            for l in top
        ],
    }
