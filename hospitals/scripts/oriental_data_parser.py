"""Oriental Insurance: excluded-providers Excel file, downloaded via a real browser."""

import difflib
import re
import time
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

from common import (
    DATA_DIR,
    SCRIPT_DIR,
    excluded_output_path,
    get_logger,
    load_json,
    remove_file,
    run_script,
    save_records,
)
from common.browser import BROWSER_ERRORS, open_page

COMPANY = "Oriental"
logger = get_logger(__name__)

OUTPUT_JSON_FILE = excluded_output_path(COMPANY)
EXCEL_FILE = SCRIPT_DIR / "Oriental_Excluded_List.xlsx"
TARGET_URL = "https://orientalinsurance.org.in/network-hospitals"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# A corrupt or HTML-instead-of-Excel download raises BadZipFile in openpyxl.
EXCEL_ERRORS = (OSError, ValueError, KeyError, zipfile.BadZipFile)

# List of Correct State Names (Source of Truth)
INDIAN_STATES = [
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
    "Andaman and Nicobar Islands",
    "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Lakshadweep",
    "Puducherry",
    "Jammu and Kashmir",
    "Ladakh",
]

# Mapping Major Cities to States (Inference Fallback)
CITY_STATE_MAP = {
    "mumbai": "Maharashtra",
    "pune": "Maharashtra",
    "nagpur": "Maharashtra",
    "nashik": "Maharashtra",
    "thane": "Maharashtra",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysore": "Karnataka",
    "mangalore": "Karnataka",
    "hyderabad": "Telangana",
    "secunderabad": "Telangana",
    "warangal": "Telangana",
    "chennai": "Tamil Nadu",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "salem": "Tamil Nadu",
    "kolkata": "West Bengal",
    "calcutta": "West Bengal",
    "howrah": "West Bengal",
    "durgapur": "West Bengal",
    "ahmedabad": "Gujarat",
    "surat": "Gujarat",
    "vadodara": "Gujarat",
    "rajkot": "Gujarat",
    "jaipur": "Rajasthan",
    "jodhpur": "Rajasthan",
    "udaipur": "Rajasthan",
    "kota": "Rajasthan",
    "lucknow": "Uttar Pradesh",
    "kanpur": "Uttar Pradesh",
    "varanasi": "Uttar Pradesh",
    "agra": "Uttar Pradesh",
    "noida": "Uttar Pradesh",
    "ghaziabad": "Uttar Pradesh",
    "patna": "Bihar",
    "gaya": "Bihar",
    "bhopal": "Madhya Pradesh",
    "indore": "Madhya Pradesh",
    "gwalior": "Madhya Pradesh",
    "chandigarh": "Chandigarh",
    "mohali": "Punjab",
    "ludhiana": "Punjab",
    "amritsar": "Punjab",
    "gurugram": "Haryana",
    "gurgaon": "Haryana",
    "faridabad": "Haryana",
    "panchkula": "Haryana",
    "thiruvananthapuram": "Kerala",
    "kochi": "Kerala",
    "cochin": "Kerala",
    "kozhikode": "Kerala",
    "guwahati": "Assam",
    "bhubaneswar": "Odisha",
    "cuttack": "Odisha",
    "ranchi": "Jharkhand",
    "jamshedpur": "Jharkhand",
    "dehradun": "Uttarakhand",
    "haridwar": "Uttarakhand",
    "shimla": "Himachal Pradesh",
    "panaji": "Goa",
    "raipur": "Chhattisgarh",
    "visakhapatnam": "Andhra Pradesh",
    "vijayawada": "Andhra Pradesh",
    "tirupati": "Andhra Pradesh",
    "jammu": "Jammu and Kashmir",
    "srinagar": "Jammu and Kashmir",
}


class ReferenceDataManager:
    """
    Reads all other JSON files in the data directory to build a knowledge base
    of Cities, States, and Pincodes.
    """

    def __init__(self, data_dir: Path, exclude_file: Path):
        self.data_dir = data_dir
        self.exclude_file = exclude_file
        self.city_state_map = {}
        self.hospital_pin_map = {}  # Key: (normalized_hospital_name, normalized_city) -> Pincode

    def load_references(self):
        logger.info("Building Reference Knowledge Base from existing JSONs...")

        # Find all JSON files ending in "Excluded_Hospitals_List.json"
        files = list(self.data_dir.glob("* Excluded_Hospitals_List.json"))

        count = 0
        for file_path in files:
            # Skip the file we are currently generating to avoid loops
            if file_path.name == self.exclude_file.name:
                continue

            data = load_json(file_path)
            if isinstance(data, list):
                self._process_file_data(data)
                count += 1

        logger.info(f"Loaded references from {count} files.")
        logger.info(f"Knowledge Base: {len(self.city_state_map)} cities mapped.")

    def _process_file_data(self, data: list[dict]):
        for item in data:
            if not isinstance(item, dict):
                continue
            city = str(item.get("City", "")).strip()
            state = str(item.get("State", "")).strip()
            pincode = str(item.get("Pin Code", "")).strip()
            name = str(item.get("Hospital Name", "")).strip()

            if not city:
                continue

            # 1. Build City -> State Map
            # We prefer longer state names (e.g. "Maharashtra" over "MH" if inconsistent)
            if state and len(state) > 2:
                # Normalize city key
                city_key = city.lower()
                if city_key not in self.city_state_map:
                    self.city_state_map[city_key] = state

            # 2. Build (Hospital+City) -> Pincode Map
            # This helps if we find the same hospital name in Oriental but missing PIN
            if pincode and name:
                key = (name.lower(), city.lower())
                self.hospital_pin_map[key] = pincode

    def get_state(self, city: str) -> str:
        if not city:
            return ""
        return self.city_state_map.get(city.lower(), "")

    def get_pincode_by_match(self, hospital_name: str, city: str) -> str:
        if not hospital_name or not city:
            return ""
        key = (hospital_name.lower(), city.lower())
        return self.hospital_pin_map.get(key, "")


class DataCleaner:
    """Encapsulates logic for cleaning and enriching hospital data."""

    @staticmethod
    def clean_text(text: Any) -> str:
        """Standardizes text: removes newlines, trims whitespace."""
        if pd.isna(text) or text == "" or str(text).lower() == "nan":
            return ""
        return re.sub(r"\s+", " ", str(text)).strip()

    @staticmethod
    def extract_pincode(text: str) -> str:
        """Finds a 6-digit number in the text string."""
        if not text:
            return ""
        match = re.search(r"\b\d{6}\b", text)
        return match.group(0) if match else ""

    @staticmethod
    def cleanup_address(
        address: str, pincode: str, city: str | None = None, state: str | None = None
    ) -> str:
        """
        Removes Pincode, and redundantly listed City/State from the end of the address.
        Example: "Main St, Bangalore, Karnataka - 560001" -> "Main St"
        """
        if not address:
            return ""

        cleaned = address

        # 1. Remove Pincode (anywhere in string)
        if pincode:
            cleaned = cleaned.replace(pincode, "")

        # Helper to strip a specific word from the END of the string
        def strip_suffix(text, suffix):
            if not suffix:
                return text
            # Regex: comma(opt) + space(opt) + suffix + space(opt) + end_of_string
            # (?i) = case insensitive match
            pattern = r"(?i)(,\s*)?\b" + re.escape(suffix) + r"\s*$"
            return re.sub(pattern, "", text)

        # 2. Iteratively clean trailing junk and City/State
        # We loop because removing "State" might expose "City" at the end.
        # e.g. "Address, City, State" -> removes State -> "Address, City" -> removes City
        for _ in range(3):
            # First, clean trailing commas, dashes, or spaces left behind by previous steps
            cleaned = re.sub(r"[,\s-]+$", "", cleaned)

            original_len = len(cleaned)

            # Try removing State from the end
            if state:
                cleaned = strip_suffix(cleaned, state)

            # Try removing City from the end
            if city:
                cleaned = strip_suffix(cleaned, city)

            # If nothing changed in this pass, we are done
            if len(cleaned) == original_len:
                break

        return cleaned.strip()

    @staticmethod
    def correct_state_spelling(state_name: str) -> str:
        """Uses built-in difflib to fix misspelled state names."""
        if not state_name:
            return ""

        # 1. Exact match check (case-insensitive)
        for valid_state in INDIAN_STATES:
            if valid_state.lower() == state_name.lower():
                return valid_state

        # 2. Fuzzy Match using built-in difflib
        # cutoff=0.8 means 80% similarity required
        matches = difflib.get_close_matches(state_name, INDIAN_STATES, n=1, cutoff=0.7)

        if matches:
            return matches[0]
        # Return original if no good match
        return state_name

    @staticmethod
    def infer_state_from_city(city: str) -> str:
        """Returns the State name if the city is a known major city."""
        if not city:
            return ""
        return CITY_STATE_MAP.get(city.lower(), "")

    @staticmethod
    def detect_state_in_text(text: str) -> str:
        """Searches address string for a known State name."""
        search_text = text.lower()
        for state in INDIAN_STATES:
            if state.lower() in search_text:
                return state
        return ""


def download_file_with_playwright() -> bool:
    """
    Opens the page in a visible browser (the site's WAF blocks headless ones),
    finds the 'List of Excluded Providers' link and saves the Excel file.
    """
    remove_file(EXCEL_FILE)
    logger.info("Launching Browser...")
    try:
        with open_page(
            headless=False,
            user_agent=BROWSER_USER_AGENT,
            extra_args=["--start-maximized"],
            accept_downloads=True,
        ) as page:
            logger.info(f"Navigating to {TARGET_URL}...")
            page.goto(TARGET_URL, wait_until="networkidle", timeout=60000)
            time.sleep(10)  # Wait for any dynamic content to load

            link_locator = page.get_by_text(
                re.compile("List of Excluded Providers", re.IGNORECASE)
            )
            if not link_locator.count():
                link_locator = page.locator("a[href*='.xlsx']").filter(
                    has_text="EXCLUDE"
                )
            if not link_locator.count():
                logger.error("Download link not found.")
                return False

            link_locator.first.wait_for(state="visible", timeout=30000)
            with page.expect_download() as download_info:
                link_locator.first.click()
            download_info.value.save_as(EXCEL_FILE)
            logger.info(f"Saved to {EXCEL_FILE}")
            time.sleep(2)
    except BROWSER_ERRORS as e:
        logger.error(f"Playwright Error: {e}")
        return False
    return EXCEL_FILE.exists()


def find_column(columns, keywords: list[str]) -> str | None:
    """First column whose (lower-cased) name contains any keyword."""
    for col in columns:
        if any(k in col for k in keywords):
            return col
    return None


def read_excel() -> pd.DataFrame | None:
    logger.info(f"Reading Excel file: {EXCEL_FILE.name}")
    try:
        # First row is a title, not the header
        df = pd.read_excel(EXCEL_FILE, skiprows=1)
    except EXCEL_ERRORS as e:
        logger.error(f"Excel Parsing Error: {e}")
        return None
    df.dropna(how="all", inplace=True)
    df.columns = df.columns.astype(str).str.lower().str.strip()
    return df


def row_to_record(row, cols: dict, ref_manager: "ReferenceDataManager") -> dict | None:
    """Builds one record, filling in missing PIN/State from the reference data."""
    name = DataCleaner.clean_text(row.get(cols["name"]))
    if not name or cols["name"] in name.lower():
        return None  # Blank or repeated header row

    raw_address = DataCleaner.clean_text(row.get(cols["address"]))
    city = DataCleaner.clean_text(row.get(cols["city"]))

    # PIN: from the address text, else from the same hospital in other insurers' lists
    pincode = DataCleaner.extract_pincode(raw_address) or (
        ref_manager.get_pincode_by_match(name, city)
    )

    # State: address text -> other insurers' lists -> known major cities
    state = (
        DataCleaner.detect_state_in_text(raw_address)
        or ref_manager.get_state(city)
        or DataCleaner.infer_state_from_city(city)
    )

    final_address = (
        DataCleaner.cleanup_address(raw_address, pincode, city, state)
        or raw_address
        or city
    )
    if state:
        state = DataCleaner.correct_state_spelling(state)
    logger.info(f"{name} | {state} | {city}")

    return {
        "Hospital Name": name,
        "Address": final_address,
        "City": city,
        "State": state,
        "Pin Code": pincode,
    }


def parse_excel_to_json() -> bool:
    """Reads the Excel file, cleans/enriches each row and saves the JSON."""
    if not EXCEL_FILE.exists():
        logger.error(f"{EXCEL_FILE.name} file not found. Skipping parsing.")
        return False

    ref_manager = ReferenceDataManager(DATA_DIR, OUTPUT_JSON_FILE)
    ref_manager.load_references()

    df = read_excel()
    if df is None:
        return False

    cols = {
        "name": find_column(
            df.columns, ["provider name", "hospital name", "name of the provider"]
        ),
        "city": find_column(df.columns, ["city", "town", "city/town"]),
        "address": find_column(df.columns, ["address", "location", "hospital address"]),
    }
    if not cols["name"]:
        logger.error("Column 'Hospital Name' not found.")
        return False

    records = []
    for _, row in df.iterrows():
        record = row_to_record(row, cols, ref_manager)
        if record:
            records.append(record)
    logger.info(f"Extracted {len(records)} records.")

    if not save_records(COMPANY, records):
        return False
    remove_file(EXCEL_FILE)
    return True


def main() -> bool:
    if not download_file_with_playwright():
        return False
    return parse_excel_to_json()


if __name__ == "__main__":
    run_script(main)
