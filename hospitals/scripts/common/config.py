"""Project paths and shared constants."""

from pathlib import Path

# hospitals/scripts/common/config.py -> hospitals/scripts
SCRIPT_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = SCRIPT_DIR.parent  # hospitals/
DATA_DIR = PROJECT_ROOT / "data"
SOURCES_FILE = DATA_DIR / "sources.json"

EXCLUDED_SUFFIX = " Excluded_Hospitals_List.json"
NETWORK_SUFFIX = " Network_Hospitals_List.json"

# Default desktop browser User-Agent for sites that reject bare clients.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36"
)

DATA_DIR.mkdir(parents=True, exist_ok=True)


def excluded_output_path(company: str) -> Path:
    """Path of the per-insurer excluded list, e.g. 'data/Tata AIG Excluded_Hospitals_List.json'."""
    return DATA_DIR / f"{company}{EXCLUDED_SUFFIX}"


def network_output_path(company: str) -> Path:
    """Path of the per-insurer network list (not produced yet)."""
    return DATA_DIR / f"{company}{NETWORK_SUFFIX}"
