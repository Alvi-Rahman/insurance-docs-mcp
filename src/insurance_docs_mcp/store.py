"""Document registry with per-organisation access.

Every lookup takes the caller's organisation, and documents from other
organisations behave as if they do not exist. That keeps one tenant's
submissions out of another tenant's ChatGPT conversations.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def data_dir() -> Path:
    default = Path(__file__).resolve().parents[2] / "data"
    return Path(os.environ.get("DATA_DIR", default))


@dataclass(frozen=True)
class Document:
    id: str
    file: str
    org: str
    title: str

    @property
    def path(self) -> Path:
        return data_dir() / "documents" / self.file

    @property
    def kind(self) -> str:
        return "sov" if self.file.lower().endswith((".xlsx", ".xlsm")) else "slip"


class DocumentNotFound(LookupError):
    pass


@lru_cache(maxsize=1)
def _manifest() -> tuple[Document, ...]:
    raw = json.loads((data_dir() / "manifest.json").read_text())
    return tuple(Document(**d) for d in raw)


def documents_for(org: str) -> list[Document]:
    return [d for d in _manifest() if d.org == org]


def get_document(doc_id: str, org: str) -> Document:
    for d in documents_for(org):
        if d.id == doc_id:
            return d
    # Same error whether the document is missing or belongs to someone else.
    raise DocumentNotFound(f"No document with id '{doc_id}' is available to you.")


def search(query: str, org: str, limit: int = 10) -> list[Document]:
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 1]
    docs = documents_for(org)
    if not words:
        return docs[:limit]
    scored = []
    for d in docs:
        haystack = f"{d.title} {d.id} {d.kind} {'statement of values sov schedule' if d.kind == 'sov' else 'slip sublimits deductibles excess'}".lower()
        score = sum(haystack.count(w) for w in words)
        if score:
            scored.append((score, d))
    scored.sort(key=lambda s: -s[0])
    return [d for _, d in scored[:limit]]
