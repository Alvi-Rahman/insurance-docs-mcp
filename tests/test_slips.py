from pathlib import Path

import pytest

from insurance_docs_mcp import slips

DOCS = Path(__file__).resolve().parents[1] / "data" / "documents"


@pytest.mark.parametrize("line,expected", [
    ("Flood: GBP 5,000,000 any one occurrence and in the aggregate",
     {"amount": 5_000_000, "currency": "GBP", "basis": "any_one_occurrence_and_aggregate"}),
    ("Spoilage of Stock ........ £1.5m AGG", {"amount": 1_500_000, "currency": "GBP", "basis": "aggregate"}),
    ("Earthquake: 2% of TIV per location, minimum GBP 50,000",
     {"amount": None, "percent": 2.0, "minimum": 50_000, "basis": "per_location"}),
    ("Theft - USD 250k each and every loss", {"amount": 250_000, "currency": "USD", "basis": "each_and_every_loss"}),
])
def test_parse_term(line, expected):
    term = slips.parse_term("sublimit", line)
    assert term is not None
    for k, v in expected.items():
        assert term[k] == v


def test_non_monetary_line_is_not_a_term():
    assert slips.parse_term("sublimit", "Business Interruption: 12 months indemnity period") is None


def test_terms_keep_page_and_line():
    result = slips.extract_slip_terms(DOCS / "harbour_logistics_slip.pdf")
    excess = result["deductibles"][0]
    assert excess["source"]["page"] == 2
    assert "Storm & Flood" in excess["source"]["text"]


def test_conditions_section_is_ignored():
    result = slips.extract_slip_terms(DOCS / "northwind_property_slip.pdf")
    perils = {t["peril"] for t in result["sublimits"] + result["deductibles"]}
    assert "Business Interruption" not in perils
    assert "Premium payment" not in perils
