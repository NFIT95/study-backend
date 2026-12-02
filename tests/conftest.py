"""Module to store global pytest configuration and cross-cutting fixtures."""

import logging
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def enable_study_backend_log_propagation() -> Iterator[None]:
    """Enables log propagation on the ``study_backend`` logger for ``caplog``.

    Temporarily overrides ``propagate = False`` set by application logging
    configuration so that ``pytest``'s ``caplog`` fixture can capture records
    emitted under ``study_backend.*``, restoring the original value on
    teardown.

    Yields:
        None: Control to the test while log propagation is enabled.
    """
    pkg_logger = logging.getLogger("study_backend")
    original_propagate = pkg_logger.propagate
    pkg_logger.propagate = True
    try:
        yield
    finally:
        pkg_logger.propagate = original_propagate
