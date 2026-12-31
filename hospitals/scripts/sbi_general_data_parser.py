"""SBI General: blacklisted-hospitals PDF linked from the (Next.js) landing page."""

import json
import re
import time

import requests
from bs4 import BeautifulSoup

from common import (
    NETWORK_ERRORS,
    USER_AGENT,
    clean_text,
    create_session,
    fetch_bytes,
    get_logger,
    get_source_url,
    is_valid_pincode,
    run_script,
    save_records,
    strip_serial_prefix,
)
from common.pdf import PDF_ERRORS, open_pdf

COMPANY = "SBI General"
logger = get_logger(__name__)

CONTENT_HOST = "https://content.sbigeneral.in"
SITE_HOST = "https://www.sbigeneral.in"

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}

# The PDF has clear cell borders; strict grid settings stop names like
# 'Vedanayagam Hospi' splitting into two columns.
GRID_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 4,
    "join_tolerance": 4,
    "intersection_tolerance": 4,
}
# Fallback for pages without visible borders
TEXT_SETTINGS = {
    "vertical_strategy": "text",
    "horizontal_strategy": "text",
    "snap_tolerance": 3,
    "x_tolerance": 20,  # Ignore spaces inside names
}


def pdf_url_from_next_data(soup: BeautifulSoup) -> str | None:
    """The page embeds its data as JSON in <script id="__NEXT_DATA__">."""
    script = soup.find("script", id="__NEXT_DATA__")
    if not script or not script.string:
        return None
    try:
        page_props = json.loads(script.string)["props"]["pageProps"]
    except (ValueError, KeyError, TypeError) as e:
        logger.warning(f"Could not read __NEXT_DATA__: {e}")
        return None

    for item in page_props.get("relatedData") or []:
        if item.get("key") != "locateHospital":
            continue
        for related in item.get("Related_Data") or []:
            if related.get("label") == "blacklistedHospitals" and related.get(
                "file_url"
            ):
                url = related["file_url"]
                if "content.sbigeneral.in" not in url:
                    url = f"{CONTENT_HOST}/{url.lstrip('/')}"
                return url
    return None


def pdf_url_from_links(soup: BeautifulSoup) -> str | None:
    """Fallback: an <a> whose text mentions excluded hospitals."""
    target_link = soup.find(
        "a",
        string=lambda t: t and "excluded" in t.lower() and "hospital" in t.lower(),
    )
    if not target_link:
        logger.info("Strategy 1 failed. Trying HREF search...")
        for link in soup.find_all("a", href=True):
            text = link.get_text().lower()
            if link["href"].endswith(".pdf") and (
                "excluded" in text or "list of hospitals" in text
            ):
                target_link = link
                break
    if not target_link or not target_link.get("href"):
        return None

    url = target_link["href"]
    if not url.startswith("http"):
        if url.startswith("/"):
            url = f"{SITE_HOST}{url}"
        elif url.startswith("uploads/"):
            url = f"{CONTENT_HOST}/{url}"
    # Uploads are served from the content CDN, not the main site
    if "content.sbigeneral.in" not in url and "/uploads/" in url:
        url = url.replace(f"{SITE_HOST}/uploads/", f"{CONTENT_HOST}/uploads/")
    return url


def fetch_pdf_url(session: requests.Session, url: str) -> str | None:
    logger.info(f"Fetching landing page: {url}")
    try:
        response = session.get(url, timeout=30)
        response.raise_for_status()
    except NETWORK_ERRORS as e:
        logger.error(f"Error finding PDF URL: {e}")
        return None

    soup = BeautifulSoup(response.text, "html.parser")
    pdf_url = pdf_url_from_next_data(soup)
    if pdf_url:
        logger.info(f"Found PDF URL from JSON data: {pdf_url}")
        return pdf_url
    pdf_url = pdf_url_from_links(soup)
    if pdf_url:
        logger.info(f"Found PDF URL: {pdf_url}")
        return pdf_url
    logger.warning("Could not find 'Excluded Hospitals' link in HTML.")
    return None


def row_to_record(row: list[str], row_idx: int) -> dict | None:
    """Maps a row [Sr.No, Name, Address, City, Pincode, State] to a record."""
    # Need at least Name, City, Pincode
    if not any(row) or len(row) < 3:
        return None
    row_str = " ".join(row).upper()
    if "HOSPITAL" in row_str and "PINCODE" in row_str:
        return None  # Header
    if "SR" in row[0].upper() or "NO" in row[0].upper():
        return None  # Header

    name = address = city = pincode = state = ""
    if len(row) >= 6:
        name, address, city, pincode, state = row[1:6]
    elif len(row) == 5:
        if re.match(r"^\d+$", row[0]):
            # [Sr, Name, ?, ?, ?] - malformed; trust the end of the row
            state, pincode, city = row[-1], row[-2], row[-3]
            name = address = row[1]
        else:
            # Sr.No merged into Name: [Name, Addr, City, Pin, State]
            name, address, city, pincode, state = row

    if row_idx == 1:
        # The first data row's PIN sometimes has stray text; keep only digits
        pincode = re.sub(r"\D", "", pincode)

    # PIN is the anchor: if it isn't valid, columns probably shifted
    if not is_valid_pincode(pincode):
        if is_valid_pincode(state):  # [..., City, State, Pin]
            pincode, state = state, pincode
        elif is_valid_pincode(city):  # [..., Pin, State, blank]
            state, pincode, city = pincode, city, address

    if not (name and is_valid_pincode(pincode)):
        return None
    return {
        "Hospital Name": strip_serial_prefix(name),
        "Address": address,
        "City": city,
        "State": state,
        "Pin Code": pincode,
    }


def parse_pdf_content(pdf_bytes: bytes) -> list[dict]:
    records = []
    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Parsing {len(pdf.pages)} pages...")
            for page_no, page in enumerate(pdf.pages, 1):
                tables = page.extract_tables(GRID_SETTINGS)
                if not tables:
                    logger.info(
                        f"Page {page_no}: No grid lines found, switching to text analysis."
                    )
                    tables = page.extract_tables(TEXT_SETTINGS)

                for table in tables:
                    for row_idx, row in enumerate(table):
                        record = row_to_record(
                            [clean_text(cell) for cell in row], row_idx
                        )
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
        if not pdf_url:
            return False
        time.sleep(2)
        pdf_content = fetch_bytes(session, pdf_url)
    if not pdf_content:
        return False

    records = parse_pdf_content(pdf_content)
    logger.info(f"Extracted {len(records)} records.")
    return save_records(
        COMPANY, records, empty_message="No valid records found in PDF."
    )


if __name__ == "__main__":
    run_script(main)
