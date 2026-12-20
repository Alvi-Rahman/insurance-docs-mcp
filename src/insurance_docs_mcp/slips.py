"""Sublimit and deductible extraction from insurance slips (PDF).

Every extracted term keeps its page, line number and the exact source text, so
a reviewer can check it against the slip instead of trusting the extractor.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader

SECTION_PATTERNS = {
    "sublimit": re.compile(r"^\s*sub[\s-]?limits?\b", re.IGNORECASE),
    "deductible": re.compile(r"^\s*(deductibles?|excess(es)?)\b", re.IGNORECASE),
}
# Any other all-caps heading ends the current section.
HEADING = re.compile(r"^[A-Z][A-Z &/\-()]{3,}$")

ITEM = re.compile(r"^(?P<peril>[A-Za-z][A-Za-z &/'\-]*?)\s*(?::|\.{2,}|\s[–—-]\s)\s*(?P<rest>.+)$")
CURRENCY = r"(?P<cur>GBP|USD|EUR|£|\$|€)"
AMOUNT = re.compile(CURRENCY + r"\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>m|mn|million|k)?\b", re.IGNORECASE)
PERCENT = re.compile(r"(?P<pct>\d+(?:\.\d+)?)\s?%")
MINIMUM = re.compile(r"minimum\s+" + CURRENCY + r"\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>m|mn|million|k)?\b", re.IGNORECASE)

CURRENCY_CODES = {"£": "GBP", "$": "USD", "€": "EUR"}


def _amount(num: str, unit: str | None) -> int | float:
    value = float(num.replace(",", ""))
    unit = (unit or "").lower()
    if unit in ("m", "mn", "million"):
        value *= 1_000_000
    elif unit == "k":
        value *= 1_000
    return int(value) if value.is_integer() else value


def _basis(text: str) -> str | None:
    t = text.lower()
    aoo = "any one occurrence" in t or re.search(r"\baoo\b", t) is not None
    agg = "aggregate" in t or re.search(r"\bagg\b", t) is not None
    if aoo and agg:
        return "any_one_occurrence_and_aggregate"
    if aoo:
        return "any_one_occurrence"
    if agg:
        return "aggregate"
    if "each and every loss" in t or re.search(r"\beel\b", t):
        return "each_and_every_loss"
    if "per location" in t:
        return "per_location"
    return None


def parse_term(kind: str, line: str) -> dict[str, Any] | None:
    item = ITEM.match(line.strip())
    if not item:
        return None
    peril = item.group("peril").strip()
    rest = item.group("rest")

    minimum = None
    min_match = MINIMUM.search(rest)
    if min_match:
        minimum = _amount(min_match.group("num"), min_match.group("unit"))
        rest_wo_min = rest[: min_match.start()] + rest[min_match.end():]
    else:
        rest_wo_min = rest

    amount = currency = percent = None
    amt = AMOUNT.search(rest_wo_min)
    if amt:
        amount = _amount(amt.group("num"), amt.group("unit"))
        cur = amt.group("cur").upper()
        currency = CURRENCY_CODES.get(cur, cur)
    pct = PERCENT.search(rest_wo_min)
    if pct:
        percent = float(pct.group("pct"))
    if currency is None and min_match:
        cur = min_match.group("cur").upper()
        currency = CURRENCY_CODES.get(cur, cur)
    if amount is None and percent is None:
        return None
    return {
        "kind": kind,
        "peril": peril,
        "currency": currency,
        "amount": amount,
        "percent": percent,
        "minimum": minimum,
        "basis": _basis(rest),
    }


def pdf_lines(path: Path) -> list[tuple[int, int, str]]:
    """Return (page, line, text) for every non-empty line in the PDF."""
    out = []
    for page_no, page in enumerate(PdfReader(str(path)).pages, start=1):
        text = page.extract_text() or ""
        for line_no, line in enumerate(text.splitlines(), start=1):
            if line.strip():
                out.append((page_no, line_no, line.strip()))
    return out


def extract_slip_terms(path: Path) -> dict[str, Any]:
    section: str | None = None
    terms: list[dict[str, Any]] = []
    unparsed: list[dict[str, Any]] = []
    for page_no, line_no, text in pdf_lines(path):
        matched_section = next((k for k, p in SECTION_PATTERNS.items() if p.match(text)), None)
        if matched_section:
            section = matched_section
            continue
        if HEADING.match(text):
            section = None
            continue
        if section is None:
            continue
        term = parse_term(section, text)
        source = {"page": page_no, "line": line_no, "text": text}
        if term:
            term["source"] = source
            terms.append(term)
        else:
            unparsed.append(source)
    return {
        "sublimits": [t for t in terms if t["kind"] == "sublimit"],
        "deductibles": [t for t in terms if t["kind"] == "deductible"],
        "unparsed_lines": unparsed,
    }


def pdf_text(path: Path) -> str:
    pages = PdfReader(str(path)).pages
    return "\n\n".join(f"[Page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(pages, start=1))
