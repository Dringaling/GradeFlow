"""Shared helpers for GradeFlow input parsers."""

from __future__ import annotations

from datetime import date, datetime
import hashlib
from pathlib import Path
import re
import unicodedata

TEMP_OFFICE_PREFIXES = ("~$", ".~")


def is_temp_office_file(file_path: Path) -> bool:
    """Return True when a filename is an Excel or LibreOffice lock/temp file.

    Input:
        file_path: Candidate path inside an input directory.
    Output:
        True if the file basename starts with '~$' or '.~'.
    """
    return file_path.name.startswith(TEMP_OFFICE_PREFIXES)


def compute_file_sha256(file_path: Path) -> str:
    """Compute the hex-encoded SHA-256 digest of a file's contents.

    Input:
        file_path: Existing readable file path.
    Output:
        Lowercase 64-character hex digest string.
    """
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clean_cell_text(value: object) -> str:
    """Convert an Excel cell value to a trimmed string with NBSP collapsed."""
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def strip_vietnamese_accents(text: str) -> str:
    """Remove combining accents and map đ/Đ to d/D for fuzzy matching."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFD", replaced)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")


def normalize_match_key(text: str) -> str:
    """Normalize a Vietnamese label for case- and accent-insensitive comparison.

    Input:
        text: Raw header or course name string.
    Output:
        Lowercase ASCII key with '&' unified to 'va' and collapsed whitespace.
    """
    cleaned = clean_cell_text(text).replace("&", " va ")
    cleaned = strip_vietnamese_accents(cleaned).lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_date_to_iso(value: object) -> str | None:
    """Convert a date/datetime object or dd/mm/yyyy string into ISO YYYY-MM-DD.

    Input:
        value: Raw cell value or extracted date text.
    Output:
        ISO date string 'YYYY-MM-DD', or raw cleaned text if unrecognized, or None if empty.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = clean_cell_text(value)
    if not text:
        return None
    match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        return f"{year:04d}-{month:02d}-{day:02d}"
    iso_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if iso_match:
        return iso_match.group(0)
    return text
