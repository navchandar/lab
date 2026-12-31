"""Niva Bupa: excluded ("unrecognised") hospitals from the site's JSON API."""

import requests

from common import (
    NETWORK_ERRORS,
    USER_AGENT,
    clean_text,
    create_session,
    get_logger,
    run_script,
    save_records,
)

COMPANY = "Niva Bupa"
logger = get_logger(__name__)

API_URL = (
    "https://rules.nivabupa.com/api/v1/hospital_network/get_unrecognised_hospital_list"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.nivabupa.com/",
    "Origin": "https://www.nivabupa.com",
}


def fetch_unrecognized_hospitals(session: requests.Session) -> list[dict]:
    """Fetches the raw JSON list from the Niva Bupa API."""
    logger.info(f"Fetching data from {API_URL}...")
    try:
        response = session.get(API_URL, timeout=60)
        response.raise_for_status()
        data = response.json()
    except NETWORK_ERRORS as e:
        logger.error(f"Failed to fetch data: {e}")
        return []

    if not isinstance(data, dict) or not data.get("success"):
        logger.error("API did not return success=True")
        return []

    raw_list = data.get("un_recognised_hospital_list") or []
    logger.info(f"API returned {len(raw_list)} records.")
    return raw_list


def transform_data(raw_data: list[dict]) -> list[dict]:
    """Maps Niva Bupa JSON keys to the project's standard record format."""
    records = []
    for item in raw_data:
        record = {
            "Hospital Name": clean_text(item.get("provider_name")),
            "Address": clean_text(item.get("provider_address")),
            "City": clean_text(item.get("provider_city")),
            "State": clean_text(item.get("provider_state")),
            "Pin Code": clean_text(item.get("provider_pincode")),
            "Effective Date": clean_text(item.get("effective_from")),
        }
        if record["Hospital Name"]:
            records.append(record)
    return records


def main() -> bool:
    logger.info(f"Starting Scraper for {COMPANY}...")
    with create_session(HEADERS) as session:
        raw_data = fetch_unrecognized_hospitals(session)
    records = transform_data(raw_data)
    logger.info(f"Transformed {len(records)} records.")
    return save_records(COMPANY, records)


if __name__ == "__main__":
    run_script(main)
