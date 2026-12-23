"""Keyword tags for headlines. A tag is a lead to read, never a fact about the company."""
from __future__ import annotations

import re

TAGS = {
    "offering": r"\b(public|registered direct|private|secondary|at-the-market|atm) (offering|placement)|prices? .*offering"
                r"|warrant (exercise|inducement)|shelf registration|dilut",
    "delisting": r"delist|non-?compliance|minimum bid|reverse (stock )?split",
    "bankruptcy": r"bankrupt|chapter (7|11)\b|insolven",
    "halt": r"\bhalt(ed|s)?\b|suspend(s|ed)? trading",
    "fda": r"\bfda\b|phase (1|2|3|i|ii|iii)\b|clinical|510\(k\)|breakthrough designation",
    "earnings": r"earnings|quarter(ly)?|\bq[1-4]\b|revenue|guidance|\beps\b",
    "deal": r"merger|acqui(re|sition)|buyout|takeover|letter of intent",
    "contract": r"contract|purchase order|partnership|collaborat|awarded|agreement",
    "analyst": r"upgrade|downgrade|price target|initiates? coverage",
}
_RX = {k: re.compile(v, re.I) for k, v in TAGS.items()}


def tag(headline: str) -> list[str]:
    return [k for k, rx in _RX.items() if rx.search(headline)]
