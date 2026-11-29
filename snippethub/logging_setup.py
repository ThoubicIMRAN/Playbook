"""Logging configuration (text or JSON), safe to call on every Streamlit rerun."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

_HANDLER_FLAG = "_snipo_handler"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str = "INFO", fmt: str = "TEXT") -> None:
    logger = logging.getLogger("snippethub")
    logger.setLevel(level)
    logger.propagate = False
    if any(getattr(h, _HANDLER_FLAG, False) for h in logger.handlers):
        return
    handler = logging.StreamHandler()
    setattr(handler, _HANDLER_FLAG, True)
    handler.setFormatter(
        JsonFormatter() if fmt == "JSON" else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logger.addHandler(handler)
