"""Module to store global logger!"""

import logging
import logging.config
from contextvars import ContextVar
from typing import Any

request_id_context: ContextVar[str] = ContextVar("request_id", default="system")

logger = logging.getLogger(__name__)


class CorrelationIdFilter(logging.Filter):  # pylint: disable=too-few-public-methods
    """A logging filter that injects a correlation ID into log records!"""

    def filter(self, record: logging.LogRecord) -> bool:
        """Modifies the log record to include the current correlation ID.

        Args:
            record: The standard library log record being processed.

        Returns:
            bool: Always True to ensure the log record is successfully emitted.
        """
        record.correlation_id = request_id_context.get()
        return True


def setup_logging() -> None:
    """Configures structured JSON logging with correlation ID enrichment.

    Applies a ``logging.config.dictConfig`` configuration (preserving existing
    loggers) that formats logs as JSON via
    ``pythonjsonlogger.jsonlogger.JsonFormatter`` with ``asctime``,
    ``correlation_id``, ``name``, ``levelname``, and ``message`` fields.

    A ``console`` ``StreamHandler`` is attached with ``CorrelationIdFilter`` so
    every emitted record includes the active ``request_id_context`` value. The
    ``study_backend`` logger is set to ``INFO`` (without propagation), while
    ``uvicorn.access``, ``sqlalchemy.engine``, and the ``root`` logger are set
    to ``WARNING``.
    """
    logging_config: dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "correlation_id": {
                "()": CorrelationIdFilter,
            }
        },
        "formatters": {
            "json": {
                "()": "pythonjsonlogger.jsonlogger.JsonFormatter",
                "format": "%(asctime)s %(correlation_id)s %(name)s %(levelname)s %(message)s",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "json",
                "filters": ["correlation_id"],
            },
        },
        "loggers": {
            "study_backend": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "uvicorn.access": {"level": "WARNING"},
            "sqlalchemy.engine": {"level": "WARNING"},
        },
        "root": {
            "handlers": ["console"],
            "level": "WARNING",
        },
    }

    logging.config.dictConfig(logging_config)
