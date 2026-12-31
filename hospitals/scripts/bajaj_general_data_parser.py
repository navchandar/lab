"""Bajaj General: walks the suspect-hospital API state -> city -> pincode -> hospitals."""

import json
import time
from typing import Any

import requests

from common import (
    NETWORK_ERRORS,
    USER_AGENT,
    create_session,
    get_logger,
    run_script,
    save_records,
)
from common.text import clean_text as collapse_whitespace

COMPANY = "Bajaj General"
logger = get_logger(__name__)

BASE_URL = "https://www.bajajgeneralinsurance.com/content/bagic"
HEADERS = {
    "User-Agent": USER_AGENT,
    "Origin": "https://www.bajajgeneralinsurance.com",
    "Referer": "https://www.bajajgeneralinsurance.com/",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}

# The API returns every value in generic 'stringvalN' fields.
FIELD_MAP = {
    "Hospital Name": "stringval2",
    "Address": "stringval3",
    "City": "stringval6",
    "State": "stringval5",
    "Pin Code": "stringval7",
}


def new_session() -> requests.Session:
    return create_session(HEADERS, retries=5, backoff=2, retry_post=True)


def clean_text(text: Any) -> str:
    """Collapses whitespace, treats the API's literal 'null' as empty, Title Cases."""
    cleaned = collapse_whitespace(text)
    if cleaned.lower() == "null":
        return ""
    return cleaned.title()


def send_request(session: requests.Session, endpoint: str, request_json: dict) -> dict:
    """
    POSTs to an API endpoint as multipart/form-data and returns the JSON body,
    or {} on any error. The API expects the payload as a form field, so it is
    sent via `files` with no filename to get the right Content-Type.
    """
    url = f"{BASE_URL}/{endpoint}"
    payload = json.dumps(
        {
            "requestJson": request_json,
            "headerJson": {"Content-Type": "application/json"},
        }
    )
    try:
        response = session.post(url, files={"data": (None, payload)}, timeout=30)
        response.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Request failed to {endpoint}: {e}")
        return {}

    try:
        data = response.json()
    except ValueError:
        # Server sometimes returns an HTML error page instead of JSON
        logger.error(f"Invalid JSON response from {endpoint}: {response.text[:200]}")
        return {}
    return data if isinstance(data, dict) else {}


def list_values(data: dict, list_key: str) -> list[str]:
    """Sorted 'stringval1' values from responseJson[list_key], skipping blanks/'null'."""
    items = (data.get("responseJson") or {}).get(list_key) or []
    values = [
        item.get("stringval1")
        for item in items
        if isinstance(item, dict) and item.get("stringval1")
    ]
    return sorted(v for v in values if v != "null")


def get_states(session: requests.Session) -> list[str]:
    logger.info("Fetching State List...")
    data = send_request(session, "api.get-suspect-hospital-state.json", {"flag": "Y"})
    states = list_values(data, "stateNameList")
    logger.info(f"Found {len(states)} states.")
    return states


def get_cities(session: requests.Session, state: str) -> list[str]:
    data = send_request(
        session, "api.get-suspect-hospital-city.json", {"stateName": state}
    )
    cities = list_values(data, "cityList")
    logger.info(f"Found {len(cities)} cities in {state}")
    return cities


def get_pincodes(session: requests.Session, state: str, city: str) -> list[str]:
    data = send_request(
        session,
        "api.get-suspect-hospital-pin.json",
        {"cityName": city, "stateName": state},
    )
    pins = list_values(data, "pinCodeList")
    logger.info(f"Found {len(pins)} pincodes in {city}, {state}")
    return pins


def get_hospital_details(
    session: requests.Session, state: str, city: str, pincode: str
) -> list[dict]:
    data = send_request(
        session,
        "api.get-hospital-details.json",
        {"hospitalName": "", "pinCode": pincode, "stateName": state, "cityName": city},
    )
    raw_list = (data.get("responseJson") or {}).get("weoSuspectedList") or []
    hospitals = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        record = {key: clean_text(item.get(src)) for key, src in FIELD_MAP.items()}
        if record["Hospital Name"]:
            hospitals.append(record)
    return hospitals


def scrape_state(session: requests.Session, state: str) -> list[dict]:
    hospitals = []
    cities = get_cities(session, state)
    for city in cities:
        pincodes = get_pincodes(session, state, city)
        if not pincodes:
            logger.warning(f"No pincodes for {city}, skipping.")
            continue
        for pin in pincodes:
            pin = pin.strip()
            found = get_hospital_details(session, state, city, pin)
            if found:
                hospitals.extend(found)
                logger.info(f"Found {len(found)} hospitals in {pin}")
            time.sleep(1)  # Small delay
    return hospitals


def main() -> bool:
    logger.info(f"Starting Scraper for {COMPANY}...")
    with new_session() as session:
        states = get_states(session)
    if not states:
        logger.error("No states found. Exiting.")
        return False

    all_data = []
    for i, state in enumerate(states, 1):
        logger.info(f"[{i}/{len(states)}] Processing State: {state}")
        # Fresh session (and cookies) for every state.
        with new_session() as session:
            try:
                all_data.extend(scrape_state(session, state))
            except NETWORK_ERRORS as e:
                logger.error(f"Error processing state {state}: {e}")

    return save_records(COMPANY, all_data)


if __name__ == "__main__":
    run_script(main)
