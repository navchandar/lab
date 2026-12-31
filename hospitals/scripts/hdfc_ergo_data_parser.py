"""HDFC ERGO: excluded-hospitals PDF linked from the cashless-network page."""

import re
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from common import (
    USER_AGENT,
    clean_cell,
    create_session,
    fetch_bytes,
    get_logger,
    get_source_url,
    run_script,
    save_records,
)
from common.pdf import PDF_ERRORS, open_pdf

COMPANY = "HDFC ERGO"
logger = get_logger(__name__)

# --- Header Normalization Map ---
# Standardized Names for Values to extract found in PDFs (case-insensitive).
HEADER_ALIASES = {
    "Sr. No.": [
        "SR. NO.",
        "SR.",
        "SR.\nNO.",
        "SR NO",
        "S.NO.",
        "SL. NO.",
        "SER. NO.",
        "Sr. No.",
        "S No",
        "S. No",
        "Sr\nNo",
    ],
    "Hospital Name": [
        "HOSPITAL",
        "HOSPITAL NAME",
        "HOSPITAL\nNAME",
        "HOSPITALS NAME",
        "PROVIDER NAME",
        "NAME OF HOSPITAL",
        "NAME OF THE PROVIDER",
        "NAME",
    ],
    "Address": ["ADDRESS", "HOSPITAL ADDRESS", "ADDRESS OF THE HOSPITAL"],
    "City": ["CITY", "CITY NAME", "DISTRICT", "TOWN"],
    "State": ["STATE"],
    "Pin Code": [
        "PIN",
        "PIN CODE",
        "PINCODE",
        "ZIP",
        "ZIP CODE",
        "POSTAL CODE",
        "Pin\nCode",
    ],
    "Effective Date": [
        "Effective",
        "EFFECTIVE DATE",
        "EFFECTIVE\nDATE",
        "DATE OF EXCLUSION",
        "DATE",
        "WEF",
        "EXCLUSION DATE",
    ],
}


def get_standard_header_name(raw_header: str) -> str:
    """
    Maps a raw header name (e.g., 'PROVIDER NAME') to a standard key (e.g., 'Hospital Name').
    Removes non-alphanumeric characters to match headers
    to map even if they have different punctuation (e.g. 'S.No' vs 'Sr No' vs 'S_No').
    Returns the raw header (normalized) if no alias matches.
    """
    if not raw_header:
        return "Extra_Col"

    # Normalize input: "Provider_Name" -> "PROVIDERNAME"
    clean_input = re.sub(r"[^A-Z0-9]", "", str(raw_header).upper())

    # Check against normalized aliases
    for standard_key, aliases in HEADER_ALIASES.items():
        # Normalize alias list: ["PROVIDER NAME"] -> ["PROVIDERNAME"]
        norm_aliases = [re.sub(r"[^A-Z0-9]", "", a.upper()) for a in aliases]

        if clean_input in norm_aliases:
            return standard_key

    # Special Case: 'SNO' often appears for Sr. No.
    if clean_input in ["SNO", "SRNO", "SLNO", "SR.", "SR"]:
        return "Sr. No."

    # Fallback
    clean_header = clean_cell(raw_header).upper().strip()
    # If no match found, return a generic cleaned version
    return clean_header.title() if clean_header else "Extra_Col"


def find_pdf_link(
    base_url: str, html_content: bytes, search_keyword: str = "exclude"
) -> str | None:
    """Link whose text (or, failing that, href) contains the keyword."""
    soup = BeautifulSoup(html_content, "html.parser")
    link_tag = soup.find(
        "a", string=lambda text: text and search_keyword in text.lower()
    )
    if not link_tag:
        logger.info("Keyword not found in text, checking hrefs...")
        link_tag = soup.find(
            "a", href=lambda href: href and search_keyword in href.lower()
        )

    if link_tag and link_tag.get("href"):
        href = link_tag["href"]
        return href if href.startswith("http") else urljoin(base_url, href)

    logger.warning(f"No PDF link found for keyword '{search_keyword}'")
    return None


def extract_raw_data_from_pdf(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """
    Extracts data using dynamic header mapping.
    """
    all_rows = []
    headers = []

    try:
        with open_pdf(pdf_bytes) as pdf:
            logger.info(f"Processing PDF with {len(pdf.pages)} pages...")

            for i, page in enumerate(pdf.pages):
                table = page.extract_table()
                if not table:
                    continue

                # --- Header Detection (Page 0 or First Table) ---
                if i == 0 or not headers:
                    raw_headers = table[0]
                    # Convert raw headers to Standard Keys using our map
                    headers = []
                    for h in raw_headers:
                        std_name = get_standard_header_name(h)
                        # Handle duplicate headers or empty ones by appending index
                        if std_name in headers or not std_name:
                            std_name = f"{std_name}_{len(headers)}"
                        headers.append(std_name)

                    logger.info(f"Detected Standardized Headers: {headers}")
                    data = table[1:]
                else:
                    # Skip repeated header rows on subsequent pages
                    # We check if the current row 0 matches our detected headers (loosely)
                    current_first_row_raw = [clean_cell(x) for x in table[0]]
                    # A simplistic check: if "Sr. No." or "Hospital Name" is in the first row
                    if any(
                        x.upper() in ["SR. NO.", "PROVIDER NAME", "HOSPITAL NAME"]
                        for x in current_first_row_raw
                    ):
                        data = table[1:]
                    else:
                        data = table

                # --- Row Extraction ---
                for row in data:
                    if not any(row):  # Skip completely empty rows
                        continue

                    # Handle rows that have more columns than headers (overflow)
                    # We add 'Extra_Col_X' keys for them so data isn't lost
                    current_headers = headers.copy()
                    if len(row) > len(headers):
                        for x in range(len(row) - len(headers)):
                            current_headers.append(f"Extra_Col_{x}")

                    # Handle rows with fewer columns (pad with None)
                    row_data = row + [None] * (len(current_headers) - len(row))

                    # Zip headers with data
                    item = dict(zip(current_headers, row_data))
                    all_rows.append(item)

        return all_rows

    except PDF_ERRORS as e:
        logger.error(f"PDF Processing error: {e}")
        return []


def merge_fragmented_rows(raw_data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Merges rows split across lines.
    Relies on 'Sr. No.' being present to identify a 'Fresh' row.
    """
    merged_data = []
    last_valid_row = None
    if not raw_data:
        return merged_data

    # Check if we have the expected key
    first_row_keys = raw_data[0].keys()
    if "Sr. No." not in first_row_keys:
        logger.error(
            f"CRITICAL: Key 'Sr. No.' not found in extracted data. Available keys: {list(first_row_keys)}"
        )
        # Optional: Try to auto-detect the ID column (the first column)
        # serial_key = list(first_row_keys)[0]
        return []

    for row in raw_data:
        # Get Sr. No. using the Standard Key
        sr_no = clean_cell(row.get("Sr. No."))

        if sr_no:
            # New Valid Record
            last_valid_row = row
            merged_data.append(last_valid_row)
        else:
            # Fragment Row (No Sr No) -> Merge into previous row
            if last_valid_row:
                fragment_text = []
                # Collect text from all columns except identifier ones
                for key, val in row.items():
                    if val and key not in ["Sr. No.", "Hospital Name"]:
                        fragment_text.append(clean_cell(val))

                # Append fragment text to a specific bucket in the parent row
                # We use a special key 'Overflow_Text' to store this soup
                if fragment_text:
                    existing = last_valid_row.get("Overflow_Text", "")
                    last_valid_row["Overflow_Text"] = (
                        existing + " " + " ".join(fragment_text)
                    )

    return merged_data


def fix_detached_last_letter(text: str) -> str:
    """
    Fixes city names like 'AHMEDABA D' -> 'AHMEDABAD' or 'KARIMNAGA R' -> 'KARIMNAGAR'.
    It looks for a word of at least 3 letters followed by a space and a single letter at the end.
    """
    if not text:
        return None
    # Pattern: Word (3+ chars) + Space + Single Letter (End of string)
    # e.g. "NAGA R" -> "NAGAR"
    return re.sub(r"([A-Za-z]{3,})\s+([A-Za-z])$", r"\1\2", text)


def fix_broken_city_names(text: str) -> str:
    """
    Fixes split city names.
    Examples handled:
    'AHMEDABA D' -> 'AHMEDABAD' (1 char)
    'MUZAFFARP UR' -> 'MUZAFFARPUR' (2 chars)
    'ATCHUTAPU RAM' -> 'ATCHUTAPURAM' (Common Suffixes)
    """
    if not text:
        return None
    text = text.strip()

    # 1. Merge specific Indian suffixes often split by OCR spaces
    # Matches: RAM, REDDY, PATNAM, ANAM, GARH, PUR, BAD, NAGAR, PET
    suffixes = r"(?:RAM|REDDY|PATNAM|ANAM|GARH|PUR|BAD|NAGAR|PETA?)"
    text = re.sub(
        r"([A-Za-z]{3,})\s+(" + suffixes + r")$", r"\1\2", text, flags=re.IGNORECASE
    )

    # 2. Merge "Word + 1-4 letters" at the end of the string
    # We ensure the first part is at least 3 chars to avoid merging valid separate words like "NEW UK"
    text = re.sub(
        r"([A-Za-z]{3,})\s+([A-Za-z]{1,4})$", r"\1\2", text, flags=re.IGNORECASE
    )

    return text


def clean_punctuation(text: str) -> str:
    """
    Collapses multiple commas/spaces: 'NOIDA, , , SECTOR 63' -> 'NOIDA, SECTOR 63'
    """
    if not text:
        return None
    # 1. Replace multiple commas/spaces (e.g. ", ," or ",,") with a single comma
    text = re.sub(r"\s*,[\s,]*", ", ", text)
    # 2. Remove repeated words (4+ letters) appearing anywhere in the line
    text = re.sub(r"\b(\w{4,})\b(?=.*\b\1\b)", "", text, flags=re.IGNORECASE)
    # 3. Remove double spaces
    text = re.sub(r"\s+", " ", text)
    # 4. Remove empty parentheses
    text = re.sub(r"\( \)", "", text)
    # 5. Strip leading/trailing punctuation
    return text.strip(" ,.-")


def normalize_records(record: dict[str, Any]) -> dict[str, Any]:
    """
    Cleans up the record by searching all available text fields for
    misplaced Dates or Pin Codes.
    """
    # 1. Regex Patterns
    date_pattern = re.compile(r"\d{1,2}[-/]\d{1,2}[-/]\d{4}")
    pin_pattern = re.compile(r"\d{6}")
    fused_pin_pattern = re.compile(r"(\d{6})([A-Za-z])")  # e.g. 110001Delhi

    # 2. Gather all text content into a 'Soup'
    # We look at standard keys + any extra/overflow keys created during extraction/merging
    values_soup = []

    # Priority fields to check for misplaced data
    keys_to_check = [
        "Address",
        "City",
        "State",
        "Pin Code",
        "Effective Date",
        "Overflow_Text",
    ]
    # Add any dynamically created extra columns
    keys_to_check += [k for k in record if k.startswith("Extra_Col")]

    for key in keys_to_check:
        val = record.get(key)
        if val:
            clean_val = clean_cell(val)
            # Fix fused pins
            clean_val = fused_pin_pattern.sub(r"\1 \2", clean_val)
            # Remove double spaces
            clean_val = re.sub(r"\s+", " ", clean_val)
            values_soup.append(clean_val)

    # 3. Init Final Record
    final_record = {
        "Hospital Name": clean_cell(record.get("Hospital Name")),
        "Address": None,
        "City": None,
        "State": None,
        "Pin Code": None,
        "Effective Date": None,
    }

    # 4. Extract Specific Types (Date, Pin) from the Soup

    # FIND DATE (Search backwards)
    for i in range(len(values_soup) - 1, -1, -1):
        match = date_pattern.search(values_soup[i])
        if match:
            final_record["Effective Date"] = match.group(0)
            # Remove date from soup so it doesn't end up in address
            values_soup[i] = values_soup[i].replace(match.group(0), "").strip()
            if not values_soup[i]:
                values_soup.pop(i)
            break

    # FIND PIN (Search backwards)
    for i in range(len(values_soup) - 1, -1, -1):
        match = pin_pattern.search(values_soup[i])
        if match:
            final_record["Pin Code"] = match.group(0)
            values_soup[i] = values_soup[i].replace(match.group(0), "").strip()
            if not values_soup[i]:
                values_soup.pop(i)
            break

    # --- 5. HEURISTIC ASSIGNMENT ---
    # Apply fix_detached_last_letter immediately when popping values
    if values_soup:
        raw_state = values_soup.pop(-1)
        final_record["State"] = fix_broken_city_names(
            fix_detached_last_letter(raw_state)
        )

    if values_soup:
        raw_city = values_soup.pop(-1)
        final_record["City"] = fix_broken_city_names(fix_detached_last_letter(raw_city))

    if values_soup:
        # Everything remaining is Address
        raw_addr = ", ".join(values_soup)
        final_record["Address"] = clean_punctuation(raw_addr)

    # Remove If we found a Pin Code (e.g. 800008) or State (e.g. BIHAR)
    addr = final_record["Address"]
    if addr:
        # Scrub Pin Code
        if final_record["Pin Code"]:
            # Remove "800008" or "-800008" or "- 800008"
            addr = re.sub(r"[-,\s]*" + final_record["Pin Code"], " ", addr)

        # Scrub State
        if final_record["State"]:
            # Case-insensitive remove of State Name
            state_pattern = re.compile(
                r"[-,\s]*" + re.escape(final_record["State"]), re.IGNORECASE
            )
            addr = state_pattern.sub(" ", addr)

        final_record["Address"] = addr

    # 6. Redundancy Cleanup (Dangling words, repeated City names)
    return cleanup_address_fields(final_record)


def cleanup_address_fields(record: dict[str, str]) -> dict[str, str]:
    """
    Removes redundant city/state names from the address field.
    """

    addr = record.get("Address")
    city = record.get("City")
    state = record.get("State")
    if not addr:
        return record

    # Helper: Case-insensitive suffix strip
    def strip_suffix(text, suffix):
        if suffix and text.upper().endswith(suffix.upper()):
            return text[: -len(suffix)]
        return text

    # --- A. CLEAN STATE ---
    if state:
        addr = strip_suffix(addr, state)
        # Abbreviations
        abbrevs = {
            "UTTAR PRADESH": ["U.P.", "UP", "U.P"],
            "WEST BENGAL": ["W.B.", "WB", "W.B"],
            "MADHYA PRADESH": ["M.P.", "MP", "M.P"],
            "MAHARASHTRA": ["MAH", "MH."],
        }
        if state.upper() in abbrevs:
            for abbr in abbrevs[state.upper()]:
                addr = strip_suffix(addr, abbr)

    # --- B. CLEAN CITY (Ghost Suffix Fix) ---
    if city:
        # 1. Standard Strip
        addr = strip_suffix(addr, city)

        # 2. Fix "DARBHANGADARBHANG A" -> Strip "DARBHANG A" if City is "DARBHANGA"
        # We try to detect if the end of the address LOOKS like the city

        # Create a "spaced" version of city (e.g. "DARBHANG A")
        if len(city) > 4:
            spaced_city = city[:-1] + " " + city[-1]
            addr = strip_suffix(addr, spaced_city)
            spaced_city = city[:-2] + " " + city[-2]
            addr = strip_suffix(addr, spaced_city)
            spaced_city = city[:-3] + " " + city[-3]
            addr = strip_suffix(addr, spaced_city)
        if addr.upper().endswith(city.upper()):
            addr = addr[: -len(city)]

        # 3. Aliases
        aliases = {
            "GURUGRAM": ["GURGAON"],
            "BENGALURU": ["BANGALORE"],
            "MUMBAI": ["BOMBAY"],
            "KOLKATA": ["CALCUTTA"],
            "CHENNAI": ["MADRAS"],
            "VARANASI": ["BANARAS"],
            "TRIVANDRUM": ["THIRUVANANTHAPURAM"],
            "COIMBATORE": ["KOVAI"],
            "THANE": ["THANA"],
            "DELHI": ["NCR", "NEW DELHI", "DELHI"],
            "NAVI MUMBAI": ["NAVI-MUMBAI"],
        }
        if city.upper() in aliases:
            for alias in aliases[city.upper()]:
                addr = strip_suffix(addr, alias)

        # 4. Check for concatenated duplicate (e.g. "ROADCOIMBATORE")
        if addr.upper().endswith(city.upper()):
            addr = addr[: -len(city)]

    # --- C. RECURSIVE DANGLING WORD CLEANUP ---
    dangling_words = [
        "NEW",
        "OLD",
        "GREATER",
        "NAVI",
        "UPPER",
        "LOWER",
        "DIST",
        "DISTRICT",
        "NEAR",
        "BEHIND",
        "NR",
    ]

    # Pre-clean punctuation before loop
    addr = clean_punctuation(addr)

    dirty = True
    while dirty:
        dirty = False
        if addr:
            addr_upper = addr.upper()

            for word in dangling_words:
                # Check suffix " WORD"
                if addr_upper.endswith(" " + word):
                    addr = addr[: -(len(word) + 1)]
                    addr = clean_punctuation(addr)  # Clean comma immediately
                    dirty = True  # Run loop again to check for next word
                    break

                # Check exact match
                elif addr_upper == word:
                    addr = ""
                    dirty = True
                    break

    record["Address"] = addr
    return record


def get_excluded_hospitals_data() -> bool:
    target_url = get_source_url(COMPANY, "excluded_url")
    if not target_url:
        return False

    with create_session({"User-Agent": USER_AGENT}) as session:
        # 1. Landing page -> PDF link
        html_content = fetch_bytes(session, target_url, timeout=30)
        if not html_content:
            return False
        parsed = urlparse(target_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        pdf_url = find_pdf_link(base_url, html_content, search_keyword="exclude")
        if not pdf_url:
            return False

        # 2. Download PDF
        pdf_content = fetch_bytes(session, pdf_url, timeout=30)
    if not pdf_content:
        return False

    # 3. Extract (with dynamic headers), merge wrapped rows, normalize
    raw_data = extract_raw_data_from_pdf(pdf_content)
    merged_data = merge_fragmented_rows(raw_data)
    logger.info(f"Rows after merging: {len(merged_data)}")
    records = [normalize_records(row) for row in merged_data]
    return save_records(COMPANY, records)


def get_network_hospitals_data() -> bool:
    """Network (cashless) hospitals: not implemented yet."""
    return True


def main() -> bool:
    excluded_ok = get_excluded_hospitals_data()
    network_ok = get_network_hospitals_data()
    return excluded_ok and network_ok


if __name__ == "__main__":
    run_script(main)
