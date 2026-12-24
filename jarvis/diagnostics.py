"""Local diagnostic logging with bounded retention and secret redaction."""

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re

_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(api[_ -]?key|client[_ -]?secret|access[_ -]?token|refresh[_ -]?token|password|authorization)"
    r"(\s*[=:]\s*|\"\s*:\s*\")([^\s,;&\"']+)"
)
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*")


def configure_logging(data_dir: Path) -> logging.Logger:
    """Log to stderr and a 1 MB rotating file with three retained backups."""
    logger = logging.getLogger("jarvis")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    log_path = data_dir / "logs" / "jarvis.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler) and handler.baseFilename != str(log_path):
            logger.removeHandler(handler)
            handler.close()
    if not any(getattr(handler, "baseFilename", None) == str(log_path) for handler in logger.handlers):
        file_handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(file_handler)
    if not any(getattr(handler, "_jarvis_stderr", False) for handler in logger.handlers):
        stream_handler = logging.StreamHandler()
        stream_handler._jarvis_stderr = True
        stream_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(stream_handler)
    return logger


def safe_error_text(error: BaseException) -> str:
    """Keep useful failure context while removing credential-shaped values."""
    message = str(error)
    sensitive_values = {
        value for name, value in os.environ.items()
        if value and len(value) >= 4 and any(word in name.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD"))
    }
    for value in sorted(sensitive_values, key=len, reverse=True):
        message = message.replace(value, "[redacted]")
    message = _SECRET_ASSIGNMENT.sub(r"\1\2[redacted]", message)
    return _BEARER.sub(r"\1[redacted]", message)


def log_error(logger: logging.Logger, operation: str, error: BaseException) -> None:
    logger.error("%s failed (%s): %s", operation, type(error).__name__, safe_error_text(error))
