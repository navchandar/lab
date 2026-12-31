"""HTTP helpers: one retrying session factory and a safe download function."""

from collections.abc import Iterable

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from common.logs import get_logger

logger = get_logger(__name__)

# Everything a request + response.json() can raise for reasons outside our code:
# connection/HTTP errors (RequestException) and bad JSON bodies (ValueError).
NETWORK_ERRORS = (requests.RequestException, ValueError)

RETRY_STATUSES = (500, 502, 503, 504)


def create_session(
    headers: dict[str, str] | None = None,
    retries: int = 3,
    backoff: float = 1,
    retry_post: bool = False,
    statuses: Iterable[int] = RETRY_STATUSES,
) -> requests.Session:
    """
    A requests.Session that retries server errors with exponential backoff.
    Set retry_post=True for APIs where POST is a read (search/list endpoints).
    """
    session = requests.Session()
    if headers:
        session.headers.update(headers)
    retry_kwargs = {
        "total": retries,
        "backoff_factor": backoff,
        "status_forcelist": list(statuses),
    }
    if retry_post:
        retry_kwargs["allowed_methods"] = ["HEAD", "GET", "POST"]
    session.mount("https://", HTTPAdapter(max_retries=Retry(**retry_kwargs)))
    return session


def fetch_bytes(
    session: requests.Session,
    url: str,
    timeout: float = 60,
    retry_without_ssl_verify: bool = False,
) -> bytes | None:
    """
    GETs a URL and returns the body, or None (logged) on any network/HTTP error.
    retry_without_ssl_verify: retry once with certificate checks off, for sites
    with broken certificate chains.
    """
    logger.info(f"Downloading {url}")
    try:
        try:
            response = session.get(url, timeout=timeout)
        except requests.exceptions.SSLError:
            if not retry_without_ssl_verify:
                raise
            logger.warning("SSL error. Retrying without certificate verification...")
            requests.packages.urllib3.disable_warnings()
            response = session.get(url, timeout=timeout, verify=False)
        response.raise_for_status()
        return response.content
    except requests.RequestException as e:
        logger.error(f"Download failed for {url}: {e}")
        return None
