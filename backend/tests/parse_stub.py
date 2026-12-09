"""Stands in for the parser in worker processes."""

import os
import time

from app.parsing.base import ParsedFile


def parse(path: str, source: str) -> ParsedFile:
    if path == "hang.py":
        time.sleep(60)
    if path == "crash.py":
        os._exit(1)
    return ParsedFile(path, "python")
