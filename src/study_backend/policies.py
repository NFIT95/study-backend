"""Module to store reusable REST API retry policies!"""

import logging

from sqlalchemy.exc import OperationalError
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

logger = logging.getLogger(__name__)

db_retry_policy = retry(
    retry=retry_if_exception_type(OperationalError),
    stop=stop_after_attempt(3),
    wait=wait_random_exponential(multiplier=1, max=20),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
