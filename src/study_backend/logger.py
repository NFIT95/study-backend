"""Module to store global logger!"""

import logging
import logging.config
from contextvars import ContextVar
from typing import Any

# context variable for correlation ID to track requests across a log
request_id_context: ContextVar[str] = ContextVar("request_id", default="system")


class CorrelationIdFilter(logging.Filter):  # pylint: disable=too-few-public-methods
    """Injects the request UUID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = request_id_context.get()
        return True


def setup_logging() -> None:
    """Applies the global logging configuration."""

    logging_config: dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "correlation_id": {
                "()": CorrelationIdFilter,
            }
        },
        "formatters": {
            "standard": {
                "format": "%(asctime)s | [%(correlation_id)s] | %(name)s | %(levelname)s | %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "standard",
                "filters": ["correlation_id"],
            },
        },
        "loggers": {
            "study_backend": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            # library specific conf
            "uvicorn.access": {"level": "WARNING"},
            "sqlalchemy.engine": {"level": "WARNING"},
        },
    }

    logging.config.dictConfig(logging_config)
