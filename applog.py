"""
Diagnostics logging for Whereisit.

The app ships as a windowed EXE with no console, so anything that raises in a Tk
callback or on the indexer thread used to vanish without a trace. Every logged
line lands in a rotating file under the app data folder:

    %USERPROFILE%\\.whereisit\\logs\\whereisit.log      (1 MB x 3)

Set WHEREISIT_DEBUG=1 to log at DEBUG level, or WHEREISIT_DATA_DIR to move the
app data folder (used by the test scripts).
"""
from __future__ import annotations

import logging
import os
import platform
import sqlite3
import sys
import threading

from logging.handlers import RotatingFileHandler
from version import __version__

APP_DATA = os.environ.get("WHEREISIT_DATA_DIR") or os.path.join(
    os.path.expanduser("~"), ".whereisit"
)
LOG_DIR = os.path.join(APP_DATA, "logs")
LOG_PATH = os.path.join(LOG_DIR, "whereisit.log")

_FORMAT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"
_MAX_BYTES = 1_000_000
_BACKUPS = 3
_ROOT_NAME = "whereisit"

_configured = False


def log_paths():
    """The active log and its numbered backups, excluding unrelated files."""
    return [LOG_PATH, *(f"{LOG_PATH}.{i}" for i in range(1, _BACKUPS + 1))]


def setup_logging(level: int | None = None) -> str:
    """Install the rotating file handler (+ console when one exists). Idempotent."""
    global _configured
    if _configured:
        return LOG_PATH

    if level is None:
        level = logging.DEBUG if os.environ.get("WHEREISIT_DEBUG") else logging.INFO

    root = logging.getLogger(_ROOT_NAME)
    root.setLevel(level)
    root.propagate = False
    fmt = logging.Formatter(_FORMAT)

    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        handler = RotatingFileHandler(
            LOG_PATH, maxBytes=_MAX_BYTES, backupCount=_BACKUPS, encoding="utf-8"
        )
        handler.setFormatter(fmt)
        root.addHandler(handler)
    except OSError:
        # Never let logging setup stop the app from starting.
        pass

    if sys.stderr is not None:      # python main.py keeps console output
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)

    _configured = True
    root.info("-" * 70)
    root.info(
        "Whereisit %s starting — python %s on %s, sqlite %s",
        __version__, platform.python_version(), platform.platform(),
        sqlite3.sqlite_version,
    )
    return LOG_PATH


def close_logging() -> None:
    """
    Detach and close the file handler.

    Windows keeps a file locked while a handler holds it open, so the "delete app
    data" action must release the log before removing it. setup_logging() can be
    called again afterwards.
    """
    global _configured
    root = logging.getLogger(_ROOT_NAME)
    for handler in list(root.handlers):
        try:
            handler.close()
        except Exception:
            pass
        root.removeHandler(handler)
    _configured = False


def get_logger(name: str) -> logging.Logger:
    """A child logger; safe to call before setup_logging()."""
    return logging.getLogger(f"{_ROOT_NAME}.{name}")


def install_excepthooks() -> None:
    """Log uncaught exceptions from the main thread and worker threads."""
    logger = get_logger("excepthook")

    def _hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.error("uncaught exception", exc_info=(exc_type, exc_value, exc_tb))

    sys.excepthook = _hook
    threading.excepthook = lambda args: _hook(
        args.exc_type, args.exc_value, args.exc_traceback
    )


def diagnostics(extra: dict | None = None) -> str:
    """A paste-into-the-ticket block: versions, paths, and caller-supplied state."""
    lines = [
        f"Whereisit {__version__}",
        f"Python {platform.python_version()} ({platform.machine()})",
        f"SQLite {sqlite3.sqlite_version}",
        f"OS {platform.system()} {platform.release()} ({platform.version()})",
        f"App data {APP_DATA}",
        f"Log {LOG_PATH}",
    ]
    for key, value in (extra or {}).items():
        lines.append(f"{key} {value}")
    return "\n".join(lines)
