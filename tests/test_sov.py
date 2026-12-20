from pathlib import Path

import pytest
from openpyxl import Workbook

from insurance_docs_mcp import sov

DOCS = Path(__file__).resolve().parents[1] / "data" / "documents"


@pytest.mark.parametrize("raw,expected", [
    (1250000, 1250000), ("£1,250,000", 1250000), ("GBP 1.25m", 1250000),
    ("250k", 250000), ("", None), (None, None), ("n/a", None),
])
def test_parse_money(raw, expected):
    assert sov.parse_money(raw) == expected


def test_title_rows_and_synonym_headers():
    result = sov.extract_sov(DOCS / "harbour_logistics_sov.xlsx")
    assert result.header_row == 4
    assert result.columns["bi_value"] == "J"
    first = result.locations[0]
    assert first["location_id"] == "HL-01"
    assert first["tiv"] == 14_200_000 + 6_100_000 + 2_800_000
    assert first["source"]["cells"]["tiv"].startswith("computed")
    assert first["source"]["cells"]["building_value"] == "H5"


def test_blank_and_total_rows_are_skipped():
    result = sov.extract_sov(DOCS / "northwind_sov_2027.xlsx")
    assert len(result.locations) == 10
    assert result.skipped_rows == [{"row": 13, "reason": "total row"}]


def test_validation_flags_expected_issues():
    issues = sov.validate_sov(sov.extract_sov(DOCS / "northwind_sov_2027.xlsx"))
    assert {(i["location_id"], i["code"]) for i in issues} == {
        ("NW-005", "missing_postcode"), ("NW-006", "tiv_mismatch"), ("NW-007", "duplicate_address"),
    }


def test_unrecognisable_sheet_is_rejected(tmp_path):
    wb = Workbook()
    wb.active.append(["Name", "Colour", "Notes"])
    wb.active.append(["a", "b", "c"])
    path = tmp_path / "not_a_sov.xlsx"
    wb.save(path)
    with pytest.raises(ValueError):
        sov.extract_sov(path)


def test_portfolio_summary_totals_match():
    result = sov.extract_sov(DOCS / "harbour_logistics_sov.xlsx")
    summary = sov.portfolio_summary(result)
    assert summary["total_tiv"] == sum(loc["tiv"] for loc in result.locations)
    assert sum(g["tiv"] for g in summary["by_occupancy"]) == summary["total_tiv"]
