"""
Shared helpers for the hospital data scripts.

This lives in a folder (not a top-level ``scripts/*.py`` file) so the
"run every script" loops in the README never try to run it as a parser.

Typical parser layout::

    from common import get_logger, get_source_url, run_script, save_records

    COMPANY = "Example"
    logger = get_logger(__name__)

    def main() -> bool:
        url = get_source_url(COMPANY, "excluded_url")
        records = ...
        return save_records(COMPANY, records)

    if __name__ == "__main__":
        run_script(main)
"""

from common.config import (
    DATA_DIR,
    PROJECT_ROOT,
    SCRIPT_DIR,
    SOURCES_FILE,
    USER_AGENT,
    excluded_output_path,
)
from common.files import (
    FILE_ERRORS,
    get_source_url,
    load_json,
    remove_file,
    save_json,
    save_records,
)
from common.logs import get_logger
from common.net import NETWORK_ERRORS, create_session, fetch_bytes
from common.runner import run_script
from common.text import (
    clean_cell,
    clean_text,
    find_pincode_index,
    is_valid_pincode,
    strip_serial_prefix,
)

__all__ = [
    "DATA_DIR",
    "FILE_ERRORS",
    "NETWORK_ERRORS",
    "PROJECT_ROOT",
    "SCRIPT_DIR",
    "SOURCES_FILE",
    "USER_AGENT",
    "clean_cell",
    "clean_text",
    "create_session",
    "excluded_output_path",
    "fetch_bytes",
    "find_pincode_index",
    "get_logger",
    "get_source_url",
    "is_valid_pincode",
    "load_json",
    "remove_file",
    "run_script",
    "save_json",
    "save_records",
    "strip_serial_prefix",
]
