"""Tata AIG: 'Excluded Provider' PDF linked from the landing page."""

import re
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
)
from common.pdf import PDF_ERRORS, open_pdf

COMPANY = "Tata AIG"
logger = get_logger(__name__)

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}

# Looser than the default grid settings: Tata's PDF has broken/misaligned lines.
TABLE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 5,
    "join_tolerance": 5,  # Joins dashed/broken lines
    "intersection_tolerance": 10,  # Corners that don't quite touch
}


def fetch_pdf_url(session: requests.Session, url: str) -> str | None:
    """Finds the excluded-provider PDF link on the landing page."""
    logger.info(f"Scraping landing page: {url}")
    try:
        response = session.get(url, timeout=30)
        response.raise_for_status()
    except NETWORK_ERRORS as e:
        logger.error(f"Error fetching PDF URL: {e}")
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    # The link text is usually "Click here to know the list Of Excluded Provider"
    target_link = soup.find("a", string=lambda t: t and "here" in t.lower())
    if not target_link:
        logger.info("Text search failed. Searching all PDF links...")
        target_link = next(
            (
                link
                for link in soup.find_all("a", href=True)
                if link["href"].endswith(".pdf") and "excluded" in link["href"].lower()
            ),
            None,
        )

    if target_link and target_link.get("href"):
        full_url = urljoin(url, target_link["href"])
        logger.info(f"Found PDF URL: {full_url}")
        return full_url

    logger.error("Could not find the Excluded Provider PDF link on the page.")
    return None


def row_to_record(row: list[str]) -> dict | None:
    """
    Maps a row [Sl, Rohini ID, Name, Address, City, State, Pin, Date] to a
    record, anchoring on the PIN code since columns sometimes merge.
    """
    row_str = " ".join(row).upper()
    if "PROVIDER" in row_str or "PIN CODE" in row_str:
        return None  # Header

    pin_idx = find_pincode_index(row)
    if pin_idx == -1:
        return None

    def cell(idx: int) -> str:
        return row[idx] if 0 <= idx < len(row) else ""

    # Cells before City hold: Sl, Rohini, Name, Address (some may be merged).
    # Note: for pin_idx < 2 this is a negative slice; kept as-is to keep output unchanged.
    leftover = row[: pin_idx - 2]
    if len(leftover) >= 4:
        name, address = leftover[2], leftover[3]
    elif len(leftover) == 3:  # Sl+Rohini merged
        name, address = leftover[1], leftover[2]
    elif len(leftover) == 2:  # Bad merge; best guess
        name, address = leftover[0], leftover[1]
    else:
        name, address = "", ""

    # Sl No sometimes merges into the name ("45 Dr. Savla")
    if name and re.match(r"^\d+\s", name):
        split_name = re.split(r"^\d+\s+", name, maxsplit=1)
        if len(split_name) > 1:
            name = split_name[1]

    if not name:
        return None
    return {
        "Hospital Name": name,
        "Address": address,
        "City": cell(pin_idx - 2),
        "State": cell(pin_idx - 1),
        "Pin Code": row[pin_idx],
        "Effective Date": cell(pin_idx + 1),
    }


def parse_pdf_content(pdf_bytes: bytes) -> list[dict]:
    records = []
    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Parsing {len(pdf.pages)} pages...")
            for i, page in enumerate(pdf.pages):
                if i == 0:  # Trim the page-1 header
                    page = page.crop((0, page.height * 0.01, page.width, page.height))
                for table in page.extract_tables(TABLE_SETTINGS):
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
