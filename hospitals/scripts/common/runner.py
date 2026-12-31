"""Entry point wrapper so every script fails the same, visible way."""

import sys
from collections.abc import Callable

from common.logs import get_logger

logger = get_logger(__name__)


def run_script(main: Callable[[], bool | None]) -> None:
    """
    Runs a script's main() and exits with a status code:
    0 = success, 1 = main() returned False or crashed, 130 = Ctrl+C.

    Expected failures (site down, PDF changed) are handled inside the scripts
    and make main() return False. Anything else is a bug: it is logged here
    with the full traceback instead of being silently swallowed.
    """
    try:
        ok = main()
    except KeyboardInterrupt:
        logger.warning("Interrupted.")
        sys.exit(130)
    except Exception:
        logger.exception("Unexpected error")
        sys.exit(1)
    sys.exit(0 if ok is not False else 1)
