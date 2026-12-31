"""Reading and writing the JSON data files."""

import json
import os
from pathlib import Path
from typing import Any

from common.config import SOURCES_FILE, excluded_output_path
from common.logs import get_logger

logger = get_logger(__name__)

# What can go wrong reading/writing a JSON file: missing/locked file (OSError),
# invalid JSON (ValueError, which includes json.JSONDecodeError), or data that
# isn't JSON-serialisable (TypeError).
FILE_ERRORS = (OSError, ValueError, TypeError)


def load_json(path: Path, default: Any = None) -> Any:
    """Loads a JSON file. Returns `default` (and logs why) if it is missing or unreadable."""
    if not path.exists():
        logger.warning(f"File not found: {path}")
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FILE_ERRORS as e:
        logger.error(f"Could not read {path.name}: {e}")
        return default


def save_json(path: Path, data: Any) -> bool:
    """
    Writes JSON atomically: to a temp file first, then swaps it in, so a crash
    mid-write never leaves a half-written data file behind.
    """
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        os.replace(tmp_path, path)
        return True
    except FILE_ERRORS as e:
        logger.error(f"Could not save {path.name}: {e}")
        remove_file(tmp_path)
        return False


def save_records(company: str, records: list[dict], empty_message: str = "") -> bool:
    """
    Saves a parser's results to its standard output file.
    Returns False (and keeps the previous file) when there is nothing to save.
    """
    if not records:
        logger.warning(empty_message or f"No records extracted for {company}.")
        return False
    path = excluded_output_path(company)
    if save_json(path, records):
        logger.info(f"Saved {len(records)} records to {path}")
        return True
    return False


def remove_file(path: Path) -> None:
    """Deletes a file if it exists; logs instead of raising."""
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        logger.warning(f"Could not delete {path.name}: {e}")


def get_source_url(company: str, url_key: str, fallback: str = "") -> str:
    """Looks up a company's URL (e.g. 'excluded_url') in data/sources.json."""
    sources = load_json(SOURCES_FILE, default=[])
    if isinstance(sources, list):
        for source in sources:
            if isinstance(source, dict) and source.get("company") == company:
                url = source.get(url_key) or ""
                if url:
                    return url
                break
    if fallback:
        logger.info(f"No {url_key} for {company} in sources.json, using {fallback}")
        return fallback
    logger.warning(f"No {url_key} found for {company} in sources.json")
    return ""
