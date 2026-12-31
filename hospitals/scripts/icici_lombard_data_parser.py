"""ICICI Lombard: delisted hospitals from a server-rendered, paginated HTML form."""

import math
import time

import requests
from bs4 import BeautifulSoup

from common import (
    NETWORK_ERRORS,
    USER_AGENT,
    clean_text,
    create_session,
    get_logger,
    run_script,
    save_records,
)

COMPANY = "ICICI Lombard"
logger = get_logger(__name__)

BASE_URL = "https://ilhc.icicilombard.com/Customer/GetDelistedHospitalList"
HEADERS = {
    "User-Agent": USER_AGENT,
    "Origin": "https://ilhc.icicilombard.com",
    "Referer": BASE_URL,
}
RECORDS_PER_PAGE = 10  # From the page's JS: recordsperpage: 10


def form_payload(state: str, city: str, button: str, show_results: str) -> dict:
    """The ASP.NET form fields the page posts back."""
    return {
        "State": state,
        "City": city,
        "pincode": "",
        "HospitalName": "",
        "Button": button,
        "hdnFlag": "",
        "hdnAddress": "",
        "hdnContactNo": "",
        "hdnMobileNo": "",
        "EndPoint": "0",
        "hdnShowSearchResult": show_results,
        "PageNo": "0",
    }


def dropdown_options(
    soup: BeautifulSoup, select_id: str, placeholder: str
) -> list[str]:
    select = soup.find("select", {"id": select_id})
    if not select:
        return []
    options = (opt.get_text(strip=True) for opt in select.find_all("option"))
    return [text for text in options if text not in (placeholder, "")]


def parse_hospital_table(soup: BeautifulSoup) -> list[dict[str, str]]:
    """Extracts hospital rows from the results table."""
    table = soup.find("table", {"id": "mt"})
    if not table:
        return []

    tbody = table.find("tbody")
    rows = tbody.find_all("tr", recursive=False) if tbody else table.find_all("tr")[1:]

    hospitals = []
    for row in rows:
        cols = row.find_all("td")
        if len(cols) < 7:
            continue
        record = {
            "Hospital Name": clean_text(cols[1].get_text()),
            "Address": clean_text(cols[2].get_text()),
            "State": clean_text(cols[3].get_text()),
            "City": clean_text(cols[4].get_text()),
            "Pin Code": clean_text(cols[5].get_text()),
            "Effective Date": clean_text(cols[6].get_text()),
        }
        if record["Hospital Name"]:
            hospitals.append(record)
    return hospitals


def get_soup(
    session: requests.Session, method: str, url: str, **kwargs
) -> BeautifulSoup:
    response = session.request(method, url, timeout=20, **kwargs)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")


def get_states(session: requests.Session) -> list[str]:
    """States from the dropdown on the initial page load."""
    logger.info("Fetching State List...")
    try:
        soup = get_soup(session, "GET", BASE_URL)
    except NETWORK_ERRORS as e:
        logger.error(f"Error fetching states: {e}")
        return []

    states = dropdown_options(soup, "ddlStateList", "Select State")
    if not states:
        logger.error("Could not find State dropdown (ddlStateList).")
    else:
        logger.info(f"Found {len(states)} states.")
    return states


def get_cities(session: requests.Session, state: str) -> list[str]:
    """Cities for a state, from the form's 'State Change' postback."""
    payload = form_payload(state, "Select City", "State Change", "No")
    try:
        soup = get_soup(session, "POST", BASE_URL, data=payload)
    except NETWORK_ERRORS as e:
        logger.error(f"Error fetching cities for {state}: {e}")
        return []
    return dropdown_options(soup, "ddlCityList", "Select City")


def process_city(session: requests.Session, state: str, city: str) -> list[dict]:
    """
    Search a city (POST returns page 0 and the total count), then GET the
    remaining pages. Session cookies carry the State/City between requests.
    """
    try:
        soup = get_soup(
            session, "POST", BASE_URL, data=form_payload(state, city, "Search", "")
        )
    except NETWORK_ERRORS as e:
        logger.error(f"Error searching {city}, {state}: {e}")
        return []

    city_data = parse_hospital_table(soup)

    # From the page JS: var number_of_items = ($("#EndPoint").val());
    endpoint_input = soup.find("input", {"id": "EndPoint"})
    try:
        total_records = int(endpoint_input.get("value", 0)) if endpoint_input else 0
    except ValueError:
        total_records = 0
    if total_records == 0:
        logger.info(f"  No records found for {city}, {state}")
        return []

    total_pages = math.ceil(total_records / RECORDS_PER_PAGE)
    logger.info(
        f"  {city}: Found {total_records} records ({total_pages} pages). Processing Page 0..."
    )

    for page_num in range(1, total_pages):
        time.sleep(0.3)
        logger.info(f"    Fetching {city} Page {page_num}...")
        try:
            page_soup = get_soup(session, "GET", f"{BASE_URL}?PageNumber={page_num}")
            city_data.extend(parse_hospital_table(page_soup))
        except NETWORK_ERRORS as e:
            logger.error(f"    Failed to fetch Page {page_num} for {city}: {e}")
        time.sleep(0.5)

    return city_data


def main() -> bool:
    logger.info(f"Starting Scraper for {COMPANY}...")
    all_data = []
    with create_session(HEADERS, retries=5, retry_post=True) as session:
        states = get_states(session)
        if not states:
            logger.error("No states found. Exiting.")
            return False

        for i, state in enumerate(states, 1):
            logger.info(f"[{i}/{len(states)}] Processing State: {state}")
            cities = get_cities(session, state)
            if not cities:
                logger.warning(f"  No cities found for {state}")
                continue
            logger.info(f"  Found {len(cities)} cities in {state}")

            for city in cities:
                all_data.extend(process_city(session, state, city))
                time.sleep(0.5)

    return save_records(COMPANY, all_data)


if __name__ == "__main__":
    run_script(main)
