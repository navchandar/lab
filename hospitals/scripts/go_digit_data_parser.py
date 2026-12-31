"""Go Digit: excluded hospitals rendered client-side, so read from a real browser."""

from common import clean_text, get_logger, get_source_url, run_script, save_records
from common.browser import BROWSER_ERRORS, open_page

COMPANY = "Go Digit"
logger = get_logger(__name__)

# Resources we don't need to load to get the data
BLOCKED_RESOURCES = ("image", "font", "media", "stylesheet", "other")

# textContent (not innerText) is faster and still works if CSS hides cells.
EXTRACT_ROWS_JS = """() => {
    const results = [];
    document.querySelectorAll('#hospitalTableBody tr').forEach(row => {
        const cols = row.querySelectorAll('td');
        if (cols.length >= 7) {
            results.push({
                'Hospital Name': cols[1].textContent,
                'Address': cols[2].textContent,
                'City': cols[3].textContent,
                'State': cols[4].textContent,
                'Pin Code': cols[5].textContent,
                'Effective Date': cols[6].textContent
            });
        }
    });
    return results;
}"""

FIELDS = ("Hospital Name", "Address", "City", "State", "Pin Code", "Effective Date")


def scrape_godigit_hospitals(target_url: str) -> list[dict]:
    """Loads the page, waits for the table to be decrypted and rendered, reads it."""
    logger.info(f"Launching browser for {COMPANY}...")
    try:
        with open_page(block_resources=BLOCKED_RESOURCES) as page:
            logger.info(f"Navigating to {target_url}")
            page.goto(target_url, wait_until="domcontentloaded", timeout=60000)

            # Once a <tr> exists, the data has been decrypted and rendered.
            logger.info("Waiting for table render...")
            page.wait_for_selector("#hospitalTableBody tr", timeout=30000)

            logger.info("Extracting data from DOM...")
            raw_data = page.evaluate(EXTRACT_ROWS_JS)
    except BROWSER_ERRORS as e:
        logger.error(f"Error during scraping: {e}")
        return []

    logger.info(f"Extracted {len(raw_data)} rows.")
    return raw_data


def transform_data(raw_data: list[dict]) -> list[dict]:
    """Cleans and standardizes the scraped rows."""
    records = []
    for item in raw_data:
        record = {field: clean_text(item.get(field)) for field in FIELDS}
        if record["Hospital Name"]:
            records.append(record)
    return records


def main() -> bool:
    target_url = get_source_url(COMPANY, "excluded_url")
    if not target_url:
        return False
    raw_data = scrape_godigit_hospitals(target_url)
    return save_records(
        COMPANY,
        transform_data(raw_data),
        empty_message="No data extracted. Check network or site changes.",
    )


if __name__ == "__main__":
    run_script(main)
