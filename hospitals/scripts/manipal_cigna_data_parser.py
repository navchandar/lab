"""Manipal Cigna: 'Exception List' PDF linked from the locate-us page."""

from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from common import (
    NETWORK_ERRORS,
    USER_AGENT,
    clean_text,
    create_session,
    fetch_bytes,
    find_pincode_index,
    get_logger,
    get_source_url,
    run_script,
    save_records,
    strip_serial_prefix,
)
from common.pdf import PDF_ERRORS, open_pdf

COMPANY = "Manipal Cigna"
logger = get_logger(__name__)

LANDING_URL = "https://www.manipalcigna.com/locate-us"
# Last known PDF location, used if the link can't be found on the page.
FALLBACK_PDF_URL = "https://www.manipalcigna.com/documents/d/guest/exception-list-for-cashless-n-reimbursement"

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}

GRID_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 4,
    "intersection_tolerance": 5,
}
# For pages without ruled lines
TEXT_SETTINGS = {
    "vertical_strategy": "text",
    "horizontal_strategy": "text",
    "snap_tolerance": 5,
}


def is_exception_list_href(href: str) -> bool:
    href = href.lower()
    # Liferay document links often have no .pdf extension
    if ("exception-list" in href or "excluded" in href) and ".pdf" not in href:
        return True
    return href.endswith(".pdf") and ("exception" in href or "excluded" in href)


def fetch_pdf_url(session: requests.Session, url: str) -> str | None:
    """Finds the exception-list PDF link; falls back to the last known URL."""
    logger.info(f"Scraping landing page: {url}")
    try:
        response = session.get(url, timeout=30)
        response.raise_for_status()
    except NETWORK_ERRORS as e:
        logger.error(f"Error fetching PDF URL: {e}")
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    target_link = soup.find(
        "a",
        string=lambda t: (
            t and ("exception list" in t.lower() or "excluded" in t.lower())
        ),
    )
    if not target_link:
        logger.info("Text search failed. Searching hrefs...")
        target_link = next(
            (
                link
                for link in soup.find_all("a", href=True)
                if is_exception_list_href(link["href"])
            ),
            None,
        )

    if target_link and target_link.get("href"):
        full_url = urljoin(url, target_link["href"])
        logger.info(f"Found PDF URL: {full_url}")
        return full_url

    logger.warning(
        f"Could not find link dynamically. Trying known fallback: {FALLBACK_PDF_URL}"
    )
    return FALLBACK_PDF_URL


def row_to_record(row: list[str]) -> dict | None:
    """
    Maps a row [Sr, State, City, Name, Address, Pin, Date] to a record,
    anchoring on the PIN code since columns sometimes merge.
    """
    row_str = " ".join(row).upper()
    if "HOSPITAL NAME" in row_str and "PIN" in row_str:
        return None  # Header
    if not any(row) or len(row) < 3:
        return None

    pin_idx = find_pincode_index(row)
    if pin_idx == -1:
        return None

    def before_pin(offset: int) -> str:
        idx = pin_idx - offset
        return row[idx] if idx >= 0 else ""

    pincode = row[pin_idx]
    name = before_pin(2)
    if not (name and (pincode.isdigit() or len(pincode) >= 4)):
        return None
    return {
        "Hospital Name": strip_serial_prefix(name),
        "Address": before_pin(1),
        "City": before_pin(3),
        "State": before_pin(4),
        "Pin Code": pincode,
    }


def parse_pdf_content(pdf_bytes: bytes) -> list[dict]:
    records = []
    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Parsing {len(pdf.pages)} pages...")
            for page in pdf.pages:
                tables = page.extract_tables(GRID_SETTINGS) or page.extract_tables(
                    TEXT_SETTINGS
                )
                for table in tables:
                    for row in table:
                        record = row_to_record([clean_text(cell) for cell in row])
                        if record:
                            records.append(record)
    except PDF_ERRORS as e:
        logger.error(f"PDF Parsing Error: {e}")
        return []
    return records


def main() -> bool:
    target_url = get_source_url(COMPANY, "excluded_url", fallback=LANDING_URL)

    with create_session(HEADERS) as session:
        pdf_url = fetch_pdf_url(session, target_url)
        pdf_content = fetch_bytes(session, pdf_url) if pdf_url else None
    if not pdf_content:
        return False

    records = parse_pdf_content(pdf_content)
    logger.info(f"Extracted {len(records)} records.")
    return save_records(COMPANY, records)


if __name__ == "__main__":
    run_script(main)
