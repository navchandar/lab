"""Small text helpers shared by the parsers."""

import re
from typing import Any

_WHITESPACE = re.compile(r"\s+")
_SIX_DIGITS_EXACT = re.compile(r"^\d{6}$")
_SIX_DIGITS_ANYWHERE = re.compile(r"\d{6}")
_SERIAL_PREFIX = re.compile(r"^\d+\s+")


def clean_text(value: Any) -> str:
    """Collapses all whitespace (incl. newlines) to single spaces and trims. None -> ''."""
    if not value:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()


def clean_cell(value: Any) -> str:
    """
    Lighter clean for PDF table cells: newlines become spaces, ends are trimmed,
    but inner spacing is kept as-is. None -> ''.
    """
    if not value:
        return ""
    return str(value).replace("\n", " ").strip()


def is_valid_pincode(value: Any) -> bool:
    """True for a 6-digit Indian PIN code like '560001'."""
    text = str(value).strip()
    return text.isdigit() and len(text) == 6


def find_pincode_index(cells: list[str]) -> int:
    """
    Index of the PIN code cell in a table row, or -1.
    Prefers a cell that is exactly 6 digits, then one that contains 6 digits.
    """
    for pattern in (_SIX_DIGITS_EXACT, _SIX_DIGITS_ANYWHERE):
        for idx, cell in enumerate(cells):
            if pattern.search(cell):
                return idx
    return -1


def strip_serial_prefix(name: str) -> str:
    """Removes a serial number glued to the front of a name: '45 Apollo' -> 'Apollo'."""
    return _SERIAL_PREFIX.sub("", name)
