"""Playwright setup shared by the scripts that need a real browser."""

from collections.abc import Generator, Iterable
from contextlib import contextmanager

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

from common.config import USER_AGENT
from common.logs import get_logger

logger = get_logger(__name__)

# Page timeouts, missing elements, crashed browsers. TimeoutError is a subclass.
BROWSER_ERRORS = (PlaywrightError, OSError)

# Makes headless Chromium look less like automation to bot filters.
STEALTH_ARGS = ["--disable-blink-features=AutomationControlled"]
HIDE_WEBDRIVER_SCRIPT = (
    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
)


@contextmanager
def open_page(
    headless: bool = True,
    user_agent: str | None = USER_AGENT,
    extra_args: Iterable[str] = (),
    stealth: bool = True,
    accept_downloads: bool = False,
    block_resources: Iterable[str] = (),
) -> Generator[Page]:
    """
    Yields a ready Playwright page and always closes the browser afterwards.

    block_resources: resource types to skip loading, e.g. ("image", "font").
    """
    args = (STEALTH_ARGS if stealth else []) + list(extra_args)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=args)
        try:
            context_kwargs = {"accept_downloads": accept_downloads}
            if user_agent:
                context_kwargs["user_agent"] = user_agent
            context = browser.new_context(**context_kwargs)
            if stealth:
                context.add_init_script(HIDE_WEBDRIVER_SCRIPT)
            page = context.new_page()

            blocked = set(block_resources)
            if blocked:

                def skip_blocked(route):
                    if route.request.resource_type in blocked:
                        route.abort()
                    else:
                        route.continue_()

                page.route("**/*", skip_blocked)
            yield page
        finally:
            browser.close()
