"""
shared/logger.py
================
Logging factory used by both the price engine and the sentiment engine.

Usage
-----
    from shared.logger import get_logger
    log = get_logger(__name__)
    log.info("ready")
"""

import logging
import sys
from datetime import date
from pathlib import Path


def get_logger(
    name: str,
    log_dir: str | Path = "logs",
    level: int = logging.INFO,
) -> logging.Logger:
    """Return a named logger writing to both console and a daily log file.

    Calling this function multiple times with the same *name* always returns
    the same logger instance (Python logging is a global registry).
    """
    logger = logging.getLogger(name)

    if logger.handlers:          # already configured – don't add duplicate handlers
        return logger

    logger.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s [%(name)s] %(levelname)s – %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(
        log_path / f"sentiment_{date.today().isoformat()}.log",
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return logger
