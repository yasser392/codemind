"""A parser module that is slow to import, like a heavy main module in a new process."""

import time

from tests.parse_stub import parse  # noqa: F401

time.sleep(1.5)
