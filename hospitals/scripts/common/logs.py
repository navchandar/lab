"""One logging format for every script."""

import logging

_configured = False


def get_logger(name: str) -> logging.Logger:
    """Returns a logger, configuring the root handler on first use."""
    global _configured
    if not _configured:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s - %(levelname)s - %(message)s",
            datefmt="%H:%M:%S",
        )
        _configured = True
    return logging.getLogger(name)
