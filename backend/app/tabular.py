"""Shared tabular-text helpers.

One delimiter sniffer for every matrix consumer — extraction preview,
validation, and analysis — so a file validation accepts is always a file
analysis can parse (audit 2026-12-18, issue #101: the analysis parser
hardcoded tab while validation sniffed comma, so valid CSV matrices
failed differential expression and PCA).
"""

from __future__ import annotations

DELIMITERS = ("\t", ",", ";")


def sniff_delimiter(text: str) -> str:
    """Pick the delimiter used by the first non-empty line of ``text``.

    Counts tab/comma/semicolon in the header line and returns the most
    frequent; ties prefer tab, then comma (the historical defaults).
    Falls back to tab when no delimiter is present.
    """
    for line in text.splitlines():
        if not line.strip():
            continue
        counts = {delimiter: line.count(delimiter) for delimiter in DELIMITERS}
        best = max(DELIMITERS, key=lambda delimiter: counts[delimiter])
        return best if counts[best] > 0 else "\t"
    return "\t"
