"""Care Health: excluded-hospitals PDF (linked from the network page or direct)."""

import re
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from common import (
    clean_cell,
    create_session,
    fetch_bytes,
    get_logger,
    get_source_url,
    run_script,
    save_records,
)
from common.pdf import GRID_TABLE_SETTINGS, PDF_ERRORS, open_pdf

COMPANY = "Care Health"
logger = get_logger(__name__)

HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "accept-language": "en-US,en;q=0.9",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
    "cache-control": "max-age=0",
    "cookie": "AWSALB=",
    "priority": "u=0, i",
    "sec-ch-ua": '"Google Chrome";v="143", "Not:A-Brand";v="8", "Chromium";v="143"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "referer": "https://www.google.com/",
}

# Order of the non-empty data cells in a PDF table row
COLUMN_ORDER = [
    "Hospital Name",
    "Address_1",
    "Address_2",
    "State",
    "City",
    "Location",
    "Pin Code",
]

# Header crop per page: page 1 has a large intro block.
FIRST_PAGE_TOP_CROP = 250
OTHER_PAGE_TOP_CROP = 10
BOTTOM_CROP = 10


def find_pdf_link(base_url: str, html_content: bytes) -> str | None:
    """First .pdf link whose URL mentions 'list' or 'exclude'."""
    soup = BeautifulSoup(html_content, "html.parser")
    link = soup.find(
        "a",
        href=lambda h: (
            h
            and h.lower().endswith(".pdf")
            and ("list" in h.lower() or "exclude" in h.lower())
        ),
    )
    return urljoin(base_url, link["href"]) if link else None


def is_header_row(row_str: str) -> bool:
    return ("HOSPITALNAME" in row_str and "PINCODE" in row_str) or (
        "ADDRESSLINE1" in row_str or "ADDRESSLINE2" in row_str
    )


def is_doctor_table(row_str: str) -> bool:
    """The PDF ends with an excluded-doctors table we don't want."""
    return "DOCTOR" in row_str and ("STATE" in row_str or "REGISTRATION" in row_str)


def extract_raw_data_from_pdf(pdf_bytes: bytes) -> list[list[str]]:
    """
    Raw table rows (as lists of cleaned cells), skipping repeated headers and
    stopping at the 'Excluded Doctors' section.
    """
    all_rows = []
    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Processing PDF with {len(pdf.pages)} pages...")
            for i, page in enumerate(pdf.pages):
                top = FIRST_PAGE_TOP_CROP if i == 0 else OTHER_PAGE_TOP_CROP
                try:
                    cropped = page.crop((0, top, page.width, page.height - BOTTOM_CROP))
                    table = cropped.extract_table(GRID_TABLE_SETTINGS)
                except ValueError:
                    continue  # Crop box outside the page
                if not table:
                    continue

                for row in table:
                    if not any(row):
                        continue
                    clean_row = [clean_cell(cell) for cell in row]
                    row_str = "".join(clean_row).upper()

                    if is_doctor_table(row_str):
                        logger.info(
                            f"Found 'Doctor Exclusion' table on page {i + 1}. Stopping extraction."
                        )
                        return all_rows
                    if is_header_row(row_str):
                        continue
                    all_rows.append(clean_row)
    except PDF_ERRORS as e:
        logger.error(f"PDF Parsing Error: {e}")
        return []
    return all_rows


def merge_fragment_rows(raw_rows: list[list[str]]) -> list[list[str]]:
    """
    A row with no hospital name is the continuation of the previous one
    (text that wrapped across a page break): append its cells to that row.
    """
    merged: list[list[str]] = []
    last_row = None
    for row in raw_rows:
        if row and clean_cell(row[0]):
            last_row = row
            merged.append(last_row)
            continue
        if last_row is None:
            continue
        for i, val in enumerate(row):
            val = clean_cell(val)
            if not val:
                continue
            while len(last_row) <= i:
                last_row.append("")
            last_row[i] = f"{last_row[i]} {val}".strip() if last_row[i] else val
    return merged


def fix_detached_last_letter(text: str) -> str:
    """Fixes 'Gurugra m' -> 'Gurugram'."""
    if not text:
        return None
    # Word (3+ letters) + space + up to 4 letters at the end
    return re.sub(r"([A-Za-z]{3,})\s+([A-Za-z]{0,4})$", r"\1\2", text)


def clean_punctuation(text: str) -> str:
    if not text:
        return None
    text = re.sub(r"\s*,[\s,]*", ", ", text)  # Merge commas
    text = re.sub(r"\s+", " ", text)  # Merge spaces
    return text.strip(" ,.-")


def normalize_records(row: list[str]) -> dict[str, Any]:
    """Maps a row's non-empty cells onto COLUMN_ORDER and builds the final record."""
    values = [clean_cell(val) for val in row if val and clean_cell(val)]
    mapped = dict(zip(COLUMN_ORDER, values))

    # Address = Address_1 + Address_2 + Location, skipping repeats
    addr_parts = []
    for key in ("Address_1", "Address_2", "Location"):
        part = mapped.get(key)
        if part and not any(part in p for p in addr_parts):
            addr_parts.append(part)

    record = {
        "Hospital Name": mapped.get("Hospital Name", ""),
        "Address": clean_punctuation(", ".join(addr_parts)),
        "City": fix_detached_last_letter(mapped.get("City", "")),
        "State": mapped.get("State", ""),
        "Pin Code": mapped.get("Pin Code", ""),
    }
    return cleanup_address_fields(record)


def cleanup_address_fields(record: dict[str, str]) -> dict[str, str]:
    """Removes City/State from the end of the Address."""
    addr = record.get("Address")
    city = record.get("City")
    state = record.get("State")
    if not addr:
        return record

    def strip_suffix(text, suffix):
        if suffix and text.upper().endswith(suffix.upper()):
            return text[: -len(suffix)]
        return text

    if city:
        addr = strip_suffix(addr, city)
        if len(city) > 4:
            addr = strip_suffix(addr, city[:-1] + " " + city[-1])
    if state:
        addr = strip_suffix(addr, state)

    record["Address"] = clean_punctuation(addr)
    return record


def download_pdf(target_url: str) -> bytes | None:
    """The URL is either the PDF itself or a page that links to it."""
    with create_session(HEADERS) as session:

        def download(url: str) -> bytes | None:
            # Falls back to no certificate check if SSL fails.
            return fetch_bytes(session, url, timeout=30, retry_without_ssl_verify=True)

        if target_url.lower().endswith(".pdf"):
            return download(target_url)

        html = download(target_url)
        if not html:
            return None
        parsed = urlparse(target_url)
        pdf_link = find_pdf_link(f"{parsed.scheme}://{parsed.netloc}", html)
        if not pdf_link:
            logger.error("No PDF link found on the page.")
            return None
        return download(pdf_link)


def main() -> bool:
    target_url = get_source_url(COMPANY, "excluded_url")
    if not target_url:
        return False

    pdf_content = download_pdf(target_url)
    if not pdf_content:
        logger.error("Could not obtain PDF content.")
        return False

    raw_rows = extract_raw_data_from_pdf(pdf_content)
    logger.info(f"Raw rows extracted: {len(raw_rows)}")
    if raw_rows:
        logger.info(f"Sample Raw List: {raw_rows[0]}")

    merged = merge_fragment_rows(raw_rows)
    logger.info(f"Rows after merging: {len(merged)}")

    records = [normalize_records(row) for row in merged]
    if records:
        logger.info(f"Sample Cleaned: {records[0]}")
    return save_records(COMPANY, records)


if __name__ == "__main__":
    run_script(main)
