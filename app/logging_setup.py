"""Structured (JSON) logging.

Every log line is printed to stdout as ONE JSON object, for example:

    {"timestamp": "2026-12-05T10:00:00Z", "level": "INFO", "message": "expense created",
     "service": "expense-tracker", "owner": "Oguz Cicek (20222022406)", "amount": 120.5}

Why JSON? Log tools (Grafana Loki here) can parse the fields, so we can
filter by `level`, search by `path`, etc. instead of grepping free text.
Why stdout? Inside a container the convention is to log to stdout; Docker
collects it and Grafana Alloy ships it to Loki. The app never talks to Loki.
"""

import json
import logging
import os
import sys
from datetime import UTC, datetime

SERVICE_NAME = os.getenv("SERVICE_NAME", "expense-tracker")
# Name + student ID appear in every log line (required as evidence in the report).
APP_OWNER = os.getenv("APP_OWNER", "Oguz Cicek (20222022406)")


class JsonFormatter(logging.Formatter):
    """Turns a LogRecord into a single-line JSON string."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": SERVICE_NAME,
            "owner": APP_OWNER,
        }
        # Extra key/value pairs: logger.info("msg", extra={"fields": {...}})
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            entry.update(fields)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup_logging() -> logging.Logger:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Uvicorn's own access log would duplicate our request log in plain text.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = [handler]
        logging.getLogger(name).propagate = False

    return logging.getLogger("expense_tracker")
