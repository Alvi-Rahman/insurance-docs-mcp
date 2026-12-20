"""Generate the synthetic insurance documents and their ground truth.

Everything here is invented: company names, addresses and values are fictional.
The spreadsheets are deliberately messy (title rows, synonym headers, currency
strings, blank and total rows) and the slips use two different layouts, so the
extractors are tested on the kind of variation real submissions have.

Run from the repository root:  python scripts/generate_sample_data.py
"""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "data" / "documents"
TRUTH = ROOT / "data" / "ground_truth"

FIELDS = [
    "location_id", "address", "city", "postcode", "country", "construction",
    "occupancy", "year_built", "building_value", "contents_value", "bi_value", "tiv",
]


def money(v: int) -> str:
    return f"£{v:,}"


# --------------------------------------------------------------------------- SOVs

NORTHWIND = [
    # id, address, city, postcode, construction, occupancy, year, bldg, contents, bi
    ("NW-001", "14 Market Street", "Leeds", "LS1 6DT", "Masonry", "Retail", 1988, 4_200_000, 1_100_000, 600_000),
    ("NW-002", "2 Canal Wharf", "Manchester", "M1 3HE", "Steel frame", "Retail", 2004, 6_800_000, 1_900_000, 900_000),
    ("NW-003", "88 High Road", "Sheffield", "S1 2GH", "Masonry", "Retail", 1972, 2_150_000, 640_000, 300_000),
    ("NW-004", "Unit 5 Riverside Park", "Nottingham", "NG2 3AE", "Steel frame", "Warehouse", 2011, 9_400_000, 3_200_000, 1_500_000),
    ("NW-005", "31 Castle Gate", "York", "", "Timber frame", "Retail", 1931, 1_300_000, 420_000, 180_000),
    ("NW-006", "7 Station Approach", "Leicester", "LE1 1AA", "Masonry", "Office", 1995, 3_050_000, 510_000, 250_000),
    ("NW-007", "14 Market Street", "Leeds", "LS1 6DT", "Masonry", "Retail", 1988, 4_200_000, 1_100_000, 600_000),
    ("NW-008", "Plot 12 Trident Way", "Derby", "DE24 8UU", "Steel frame", "Warehouse", 2016, 11_750_000, 4_600_000, 2_000_000),
    ("NW-009", "40 Queen Street", "Newcastle", "NE1 3UG", "Concrete", "Retail", 1999, 5_500_000, 1_450_000, 700_000),
    ("NW-010", "3 Abbey Lane", "Durham", "DH1 3EE", "Masonry", "Retail", 1964, 1_850_000, 380_000, 150_000),
]
# NW-006's stated TIV is deliberately wrong (should be 3,810,000).
NORTHWIND_TIV_OVERRIDE = {"NW-006": 3_900_000}

HARBOUR = [
    ("HL-01", "Dock Road North", "Southampton", "SO14 3GG", "Steel frame", "Warehouse", 2008, 14_200_000, 6_100_000, 2_800_000),
    ("HL-02", "Berth 7 Container Terminal", "Felixstowe", "IP11 4SR", "Steel frame", "Warehouse", 2013, 18_900_000, 7_400_000, 3_600_000),
    ("HL-03", "12 Freightliner Way", "Bristol", "BS11 9DB", "Concrete", "Cold storage", 2091, 7_300_000, 5_250_000, 1_900_000),
    ("HL-04", "Haulage House, Kings Rd", "Immingham", "DN40 2LZ", "Masonry", "Office", 1983, 2_400_000, 350_000, 400_000),
    ("HL-05", "Gate 3 Logistics Park", "Tilbury", "RM18 7EH", "Steel frame", "Warehouse", 2019, 21_600_000, 8_800_000, 4_100_000),
    ("HL-06", "Unit 9 Portside", "Liverpool", "L20 1XX9", "Steel frame", "Warehouse", 2002, 9_750_000, 3_300_000, 1_250_000),
]

ACME = [
    ("AC-1", "1 Innovation Square", "Cambridge", "CB1 2JD", "Concrete", "Laboratory", 2018, 16_000_000, 12_500_000, 5_000_000),
    ("AC-2", "22 Science Park", "Oxford", "OX4 4GA", "Steel frame", "Laboratory", 2012, 9_800_000, 7_200_000, 3_100_000),
    ("AC-3", "5 Mill Lane", "Reading", "RG1 6HL", "Masonry", "Office", 1979, 3_600_000, 600_000, 450_000),
]


def truth_row(r, tiv_override=None) -> dict:
    lid, addr, city, pc, cons, occ, yr, b, c, bi = r
    return {
        "location_id": lid, "address": addr, "city": city, "postcode": pc or None,
        "country": "United Kingdom", "construction": cons, "occupancy": occ,
        "year_built": yr, "building_value": b, "contents_value": c, "bi_value": bi,
        "tiv": tiv_override if tiv_override is not None else b + c + bi,
    }


def write_northwind() -> dict:
    wb = Workbook()
    ws = wb.active
    ws.title = "SOV"
    ws.append(["Loc #", "Street Address", "City", "Postcode", "Country", "Construction",
               "Occupancy", "Year Built", "Building Value", "Contents Value", "BI Value", "TIV"])
    rows = []
    for i, r in enumerate(NORTHWIND):
        if i == 5:
            ws.append([])  # blank row in the middle
        lid, addr, city, pc, cons, occ, yr, b, c, bi = r
        tiv = NORTHWIND_TIV_OVERRIDE.get(lid, b + c + bi)
        # Mix of currency strings and plain numbers, as in real submissions.
        bv = money(b) if i % 2 == 0 else b
        ws.append([lid, addr, city, pc or None, "United Kingdom", cons, occ, yr, bv, c, money(bi), tiv])
        rows.append(truth_row(r, NORTHWIND_TIV_OVERRIDE.get(lid)))
    ws.append(["Total", None, None, None, None, None, None, None, None, None, None,
               sum(x["tiv"] for x in rows)])
    wb.save(DOCS / "northwind_sov_2027.xlsx")
    return {
        "rows": rows,
        "issues": [
            {"location_id": "NW-005", "code": "missing_postcode"},
            {"location_id": "NW-006", "code": "tiv_mismatch"},
            {"location_id": "NW-007", "code": "duplicate_address"},
        ],
    }


def write_harbour() -> dict:
    wb = Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws.append(["Statement of Values"])
    ws.append(["Insured: Harbour Logistics Ltd (fictional)"])
    ws.append([])
    ws.append(["Location ID", "Address Line 1", "Town", "Post Code", "Constr. Type",
               "Occupancy Description", "Yr Built", "Buildings", "Contents", "Business Interruption"])
    rows = []
    for r in HARBOUR:
        lid, addr, city, pc, cons, occ, yr, b, c, bi = r
        ws.append([lid, addr, city, pc, cons, occ, yr, money(b), money(c), money(bi)])
        t = truth_row(r)
        t["country"] = None  # no country column in this schedule
        rows.append(t)
    wb.save(DOCS / "harbour_logistics_sov.xlsx")
    return {
        "rows": rows,
        "issues": [
            {"location_id": "HL-03", "code": "year_built_out_of_range"},
            {"location_id": "HL-06", "code": "invalid_postcode"},
        ],
    }


def write_acme() -> dict:
    wb = Workbook()
    ws = wb.active
    ws.append(["Location", "Address", "City", "Postcode", "Country", "Construction", "Occupancy",
               "Year Built", "Building Value", "Contents Value", "BI Value", "Total Insured Value"])
    rows = []
    for r in ACME:
        lid, addr, city, pc, cons, occ, yr, b, c, bi = r
        ws.append([lid, addr, city, pc, "United Kingdom", cons, occ, yr, b, c, bi, b + c + bi])
        rows.append(truth_row(r))
    wb.save(DOCS / "acme_labs_sov.xlsx")
    return {"rows": rows, "issues": []}


# --------------------------------------------------------------------------- slips

def write_pdf(path: Path, pages: list[list[str]]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    for lines in pages:
        y = 800
        for line in lines:
            c.setFont("Helvetica-Bold" if line.isupper() else "Helvetica", 10)
            c.drawString(56, y, line)
            y -= 16
        c.showPage()
    c.save()


def write_slips() -> dict:
    truth = {}

    write_pdf(DOCS / "northwind_property_slip.pdf", [[
        "MARKET REFORM CONTRACT (FICTIONAL SAMPLE)",
        "Insured: Northwind Retail Properties Ltd",
        "Period: 1 January 2027 to 31 December 2027",
        "",
        "SUBLIMITS",
        "Flood: GBP 5,000,000 any one occurrence and in the aggregate",
        "Earthquake: GBP 2,500,000 in the aggregate",
        "Theft: GBP 250,000 any one occurrence",
        "",
        "DEDUCTIBLES",
        "Flood: GBP 100,000 each and every loss",
        "Earthquake: 2% of TIV per location, minimum GBP 50,000",
        "All Other Perils: GBP 25,000 each and every loss",
        "",
        "CONDITIONS",
        "Business Interruption: 12 months indemnity period",
        "Premium payment: 60 days",
    ]])
    truth["northwind_property_slip.pdf"] = [
        {"kind": "sublimit", "peril": "Flood", "currency": "GBP", "amount": 5_000_000, "percent": None, "minimum": None, "basis": "any_one_occurrence_and_aggregate"},
        {"kind": "sublimit", "peril": "Earthquake", "currency": "GBP", "amount": 2_500_000, "percent": None, "minimum": None, "basis": "aggregate"},
        {"kind": "sublimit", "peril": "Theft", "currency": "GBP", "amount": 250_000, "percent": None, "minimum": None, "basis": "any_one_occurrence"},
        {"kind": "deductible", "peril": "Flood", "currency": "GBP", "amount": 100_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
        {"kind": "deductible", "peril": "Earthquake", "currency": "GBP", "amount": None, "percent": 2.0, "minimum": 50_000, "basis": "per_location"},
        {"kind": "deductible", "peril": "All Other Perils", "currency": "GBP", "amount": 25_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
    ]

    write_pdf(DOCS / "harbour_logistics_slip.pdf", [
        [
            "PROPERTY SLIP - HARBOUR LOGISTICS LTD (FICTIONAL SAMPLE)",
            "Currency: GBP",
            "",
            "SUB-LIMITS",
            "Storm & Flood ........ £3,000,000 AOO",
            "Machinery Breakdown ........ £500,000 AOO",
            "Spoilage of Stock ........ £1.5m AGG",
        ],
        [
            "EXCESSES",
            "Storm & Flood ........ £50,000 EEL",
            "Machinery Breakdown ........ £10,000 EEL",
            "Spoilage of Stock ........ £25k EEL",
            "",
            "SUBJECTIVITIES",
            "Survey of HL-02 within 90 days",
        ],
    ])
    truth["harbour_logistics_slip.pdf"] = [
        {"kind": "sublimit", "peril": "Storm & Flood", "currency": "GBP", "amount": 3_000_000, "percent": None, "minimum": None, "basis": "any_one_occurrence"},
        {"kind": "sublimit", "peril": "Machinery Breakdown", "currency": "GBP", "amount": 500_000, "percent": None, "minimum": None, "basis": "any_one_occurrence"},
        {"kind": "sublimit", "peril": "Spoilage of Stock", "currency": "GBP", "amount": 1_500_000, "percent": None, "minimum": None, "basis": "aggregate"},
        {"kind": "deductible", "peril": "Storm & Flood", "currency": "GBP", "amount": 50_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
        {"kind": "deductible", "peril": "Machinery Breakdown", "currency": "GBP", "amount": 10_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
        {"kind": "deductible", "peril": "Spoilage of Stock", "currency": "GBP", "amount": 25_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
    ]

    write_pdf(DOCS / "acme_labs_slip.pdf", [[
        "SLIP (FICTIONAL SAMPLE)",
        "Insured: Acme Labs plc",
        "SUBLIMITS",
        "Contamination: GBP 2,000,000 in the aggregate",
        "DEDUCTIBLES",
        "All Other Perils: GBP 50,000 each and every loss",
    ]])
    truth["acme_labs_slip.pdf"] = [
        {"kind": "sublimit", "peril": "Contamination", "currency": "GBP", "amount": 2_000_000, "percent": None, "minimum": None, "basis": "aggregate"},
        {"kind": "deductible", "peril": "All Other Perils", "currency": "GBP", "amount": 50_000, "percent": None, "minimum": None, "basis": "each_and_every_loss"},
    ]
    return truth


MANIFEST = [
    # id, file, org, title
    ("sov-northwind-2027", "northwind_sov_2027.xlsx", "demo", "Northwind Retail Properties - Statement of Values 2027"),
    ("slip-northwind-2027", "northwind_property_slip.pdf", "demo", "Northwind Retail Properties - Property Slip 2027"),
    ("sov-harbour", "harbour_logistics_sov.xlsx", "demo", "Harbour Logistics - Statement of Values"),
    ("slip-harbour", "harbour_logistics_slip.pdf", "demo", "Harbour Logistics - Property Slip"),
    ("sov-acme", "acme_labs_sov.xlsx", "acme", "Acme Labs - Statement of Values"),
    ("slip-acme", "acme_labs_slip.pdf", "acme", "Acme Labs - Property Slip"),
]


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    TRUTH.mkdir(parents=True, exist_ok=True)
    sov_truth = {
        "northwind_sov_2027.xlsx": write_northwind(),
        "harbour_logistics_sov.xlsx": write_harbour(),
        "acme_labs_sov.xlsx": write_acme(),
    }
    slip_truth = write_slips()
    (TRUTH / "sov.json").write_text(json.dumps(sov_truth, indent=2))
    (TRUTH / "slips.json").write_text(json.dumps(slip_truth, indent=2))
    manifest = [{"id": i, "file": f, "org": o, "title": t} for i, f, o, t in MANIFEST]
    (ROOT / "data" / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {len(manifest)} documents and ground truth to {ROOT / 'data'}")


if __name__ == "__main__":
    main()
