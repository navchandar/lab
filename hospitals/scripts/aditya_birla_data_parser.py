"""Aditya Birla: excluded-hospitals PDF that is only served via a browser click."""

import re
import time

from common import (
    DATA_DIR,
    FILE_ERRORS,
    clean_text,
    get_logger,
    get_source_url,
    is_valid_pincode,
    remove_file,
    run_script,
    save_records,
)
from common.browser import BROWSER_ERRORS, open_page
from common.pdf import GRID_TABLE_SETTINGS, PDF_ERRORS, open_pdf

COMPANY = "Aditya Birla"
logger = get_logger(__name__)

TEMP_PDF_PATH = DATA_DIR / "aditya_birla_temp.pdf"
LINK_SELECTOR = "text=Click here to view Hospitals not eligible"

# Page 1 starts with ~25% of introductory text before the table.
FIRST_PAGE_TOP_CROP = 0.25


def download_pdf_via_browser(url: str) -> bool:
    """Opens the page, clicks the exclusion link and saves the downloaded PDF."""
    logger.info(f"Launching browser for {COMPANY}...")
    try:
        # This site only serves the file to a visible, non-stealth browser.
        with open_page(
            headless=False, user_agent=None, stealth=False, accept_downloads=True
        ) as page:
            logger.info(f"Navigating to {url}")
            page.goto(url, timeout=60000, wait_until="domcontentloaded")
            time.sleep(2)

            page.wait_for_selector(LINK_SELECTOR, timeout=30000)
            logger.info("Found exclusion link. Waiting for download...")
            with page.expect_download(timeout=60000) as download_info:
                page.click(LINK_SELECTOR)
                time.sleep(2)
            download = download_info.value

            logger.info(f"Download started: {download.suggested_filename}")
            download.save_as(TEMP_PDF_PATH)
            time.sleep(2)
    except BROWSER_ERRORS as e:
        logger.error(f"Error during download: {e}")

    return TEMP_PDF_PATH.exists()


def row_to_record(row: list[str]) -> dict | None:
    """
    Maps one cleaned table row (S.No | Name | Address | City | State | Pin) to a
    record, or returns None for headers, intro text and unusable rows.
    """
    if len(row) < 5 or not any(row):
        return None
    # Header row
    if "PROVIDER" in row[1].upper() or "PINCODE" in row[-1].upper():
        return None
    # A valid PIN in the last cell filters out stray text rows.
    pincode = row[-1]
    if not is_valid_pincode(pincode):
        return None

    if len(row) >= 6:
        name, address = row[1], row[2]
    # 5 cells: S.No merged into the name ("12 Apollo Hospital"), or S.No missing
    elif re.match(r"^\d+\s", row[0]):
        parts = row[0].split(" ", 1)
        name = parts[1] if len(parts) > 1 else row[0]
        address = row[1]
    else:
        name, address = row[0], row[1]

    return {
        "Hospital Name": name,
        "Address": address,
        "City": row[-3],
        "State": row[-2],
        "Pin Code": pincode,
    }


def parse_pdf_content(pdf_bytes: bytes) -> list[dict]:
    """Extracts hospital records from every table in the PDF."""
    records = []
    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Parsing {len(pdf.pages)} pages...")
            for i, page in enumerate(pdf.pages):
                if i == 0:
                    top = page.height * FIRST_PAGE_TOP_CROP
                    page = page.crop((0, top, page.width, page.height))

                for table in page.extract_tables(GRID_TABLE_SETTINGS):
                    for row in table:
                        record = row_to_record([clean_text(cell) for cell in row])
                        if record:
                            records.append(record)
    except PDF_ERRORS as e:
        logger.error(f"PDF Parsing Error: {e}")
        return []
    return records


def main() -> bool:
    target_url = get_source_url(COMPANY, "excluded_url")
    if not target_url:
        return False

    if not download_pdf_via_browser(target_url):
        logger.error("Download failed.")
        return False

    try:
        pdf_content = TEMP_PDF_PATH.read_bytes()
    except FILE_ERRORS as e:
        logger.error(f"Could not read downloaded PDF: {e}")
        return False
    logger.info(f"PDF read: ({len(pdf_content)} bytes).")

    records = parse_pdf_content(pdf_content)
    logger.info(f"Extracted {len(records)} records.")
    saved = save_records(COMPANY, records)
    if saved:
        # Keep the PDF for debugging when parsing/saving failed.
        remove_file(TEMP_PDF_PATH)
    return saved


if __name__ == "__main__":
    run_script(main)
