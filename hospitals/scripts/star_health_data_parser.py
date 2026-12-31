"""Star Health: queries the non-preferred (excluded) hospital API pincode by pincode."""

import math
import random
import time

import requests

from common import (
    NETWORK_ERRORS,
    PROJECT_ROOT,
    clean_text,
    create_session,
    excluded_output_path,
    get_logger,
    load_json,
    run_script,
    save_json,
    save_records,
)

COMPANY = "Star Health"
logger = get_logger(__name__)

# All Indian pincodes, shared with the serviceability app.
PINCODE_FILE = PROJECT_ROOT.parent / "serviceability" / "data" / "pincodes_latlng.json"

COUNT_URL = "https://www.starhealth.in/api/non-seo/lookUp/nwhcount/"
DATA_URL = "https://www.starhealth.in/api/non-seo/lookUp/nwh/"
CATEGORY = "nonpreferred"  # Star Health's name for excluded hospitals
PAGE_SIZE = 10

HEADERS = {
    "authority": "www.starhealth.in",
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "content-type": "application/json",
    "dnt": "1",
    "origin": "https://www.starhealth.in",
    "referer": "https://www.starhealth.in/lookup/hospital/",
    "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
    # Note: If blocked, copy the full 'cookie' string from a fresh browser session here
}


def load_pincodes() -> list[str]:
    """Unique pincodes to scan, sorted."""
    data = load_json(PINCODE_FILE, default=[])
    pincodes = set()
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "pin" in item:
                pincodes.add(str(item["pin"]))
            elif isinstance(item, (str, int)):
                pincodes.add(str(item))
    sorted_pins = sorted(pincodes)
    logger.info(f"Loaded {len(sorted_pins)} unique pincodes to scan.")
    return sorted_pins


def search_payload(pincode: str, **extra) -> dict:
    return {
        "searchTerm": pincode,
        "category": CATEGORY,
        "state": "",
        "city": "",
        "orderBy": "",
        **extra,
    }


def get_record_count(session: requests.Session, pincode: str) -> int:
    """How many excluded hospitals the API has for a pincode (0 on any error)."""
    try:
        response = session.post(COUNT_URL, json=search_payload(pincode), timeout=10)
        if response.status_code == 403:
            logger.warning("Access Denied (403). WAF might be blocking. Pausing...")
            time.sleep(2)
            return 0
        response.raise_for_status()
        # API returns a raw number string like "3"
        return int(response.text.strip('"'))
    except NETWORK_ERRORS as e:
        logger.debug(f"  No count for {pincode} or error: {e}")
        return 0


def get_hospital_page(
    session: requests.Session, pincode: str, page_no: int
) -> list[dict]:
    """One page of hospitals for a pincode, keeping only ones marked excluded."""
    payload = search_payload(pincode, pageNo=page_no, totalRecords=PAGE_SIZE)
    try:
        response = session.post(DATA_URL, json=payload, timeout=15)
        response.raise_for_status()
        data = response.json()
    except NETWORK_ERRORS as e:
        logger.error(f"  Error fetching page {page_no} for {pincode}: {e}")
        return []

    if (
        not isinstance(data, dict)
        or data.get("responseCode") != "200"
        or not data.get("details")
    ):
        return []
    return [
        item
        for item in data["details"]
        if str(item.get("excludedHospital", "")).upper() == "YES"
    ]


def to_record(raw: dict) -> dict:
    return {
        "Hospital Name": clean_text(raw.get("hospitalName")),
        "Address": clean_text(raw.get("address")),
        "State": clean_text(raw.get("stateName")),
        "City": clean_text(raw.get("cityName")),
        "Pin Code": clean_text(raw.get("pinCode")),
    }


def main() -> bool:
    logger.info(f"Starting Scraper for {COMPANY}...")
    pincodes = load_pincodes()
    if not pincodes:
        return False

    output_path = excluded_output_path(COMPANY)
    all_data: list[dict] = []
    # Pincodes can overlap regions, so the same hospital may come back twice.
    seen: set[tuple[str, str]] = set()

    with create_session(HEADERS, backoff=2, retry_post=True) as session:
        for i, pincode in enumerate(pincodes):
            if i % 50 == 0:
                logger.info(
                    f"Progress: [{i}/{len(pincodes)}] Scanned. Total Found: {len(all_data)}"
                )

            count = get_record_count(session, pincode)
            if count == 0:
                continue
            logger.info(f"  Found {count} records at {pincode}")

            for page in range(1, math.ceil(count / PAGE_SIZE) + 1):
                for raw in get_hospital_page(session, pincode, page):
                    record = to_record(raw)
                    key = (record["Hospital Name"], record["Pin Code"])
                    if key not in seen:
                        seen.add(key)
                        all_data.append(record)

                # Checkpoint: the full scan takes hours, keep progress on disk.
                save_json(output_path, all_data)

            # Rate limit between pincodes
            time.sleep(random.uniform(0.01, 0.1))

    return save_records(COMPANY, all_data)


if __name__ == "__main__":
    run_script(main)
