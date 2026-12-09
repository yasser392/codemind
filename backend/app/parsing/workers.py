"""Parses files in separate processes, so a hostile file can be stopped or can crash alone."""

import importlib
import multiprocessing
import threading
import warnings
from collections.abc import Callable
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess

from app.ingestion.filters import language_for
from app.parsing.base import ParsedFile

# "module:function" so that tests can swap in a stub.
PARSE_FUNCTION = "app.parsing.registry:parse_source"
MEMORY_LIMIT_BYTES = 2 * 1024**3
_POLL_SECONDS = 0.1
# A new process re-imports the main module, which can be slow. Not part of the file timeout.
START_TIMEOUT_SECONDS = 120
_READY = "ready"


def _worker(connection: Connection, function_path: str) -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except (ImportError, ValueError, OSError):
        pass  # not available on this platform
    module, name = function_path.split(":")
    parse: Callable[[str, str], ParsedFile] = getattr(importlib.import_module(module), name)
    warnings.simplefilter("ignore")
    connection.send(_READY)
    while (item := connection.recv()) is not None:
        path, source = item
        try:
            result = parse(path, source)
        except RecursionError:
            result = _failed(path, "The file is too deeply nested to analyze")
        except MemoryError:
            result = _failed(path, "The file needs too much memory to analyze")
        except Exception as error:
            result = _failed(path, f"The parser failed: {type(error).__name__}")
        connection.send(result)


def _failed(path: str, message: str) -> ParsedFile:
    return ParsedFile(path, language_for(path) or "text", error=message)


class _Worker:
    def __init__(self) -> None:
        self.process: BaseProcess | None = None
        self.connection: Connection | None = None

    def start(self, cancel: threading.Event) -> Connection | None:
        """Start a worker and wait until it can parse. None if cancelled or it failed."""
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        self.process = context.Process(target=_worker, args=(child, PARSE_FUNCTION), daemon=True)
        self.process.start()
        child.close()
        self.connection = parent
        waited = 0.0
        try:
            while not parent.poll(_POLL_SECONDS):
                waited += _POLL_SECONDS
                if cancel.is_set() or waited >= START_TIMEOUT_SECONDS:
                    self.stop(kill=True)
                    return None
            if parent.recv() == _READY:
                return parent
        except (EOFError, OSError):
            pass
        self.stop(kill=True)
        return None

    def stop(self, kill: bool = False) -> None:
        if self.process is None:
            return
        if not kill and self.connection is not None:
            try:
                self.connection.send(None)
                self.process.join(timeout=2)
            except OSError:
                pass
        if self.process.is_alive():
            self.process.kill()
            self.process.join()
        if self.connection is not None:
            self.connection.close()
        self.process = self.connection = None


def parse_files(
    files: list[tuple[str, str]],
    *,
    timeout: float,
    max_workers: int,
    on_progress: Callable[[int], None] | None = None,
    cancel: threading.Event | None = None,
) -> list[ParsedFile]:
    """Parse (path, source) pairs. Results keep the input order; failures carry an error."""
    results: list[ParsedFile | None] = [None] * len(files)
    cancel = cancel or threading.Event()
    lock = threading.Lock()
    next_index = 0
    done = 0

    def take() -> int | None:
        nonlocal next_index
        with lock:
            if cancel.is_set() or next_index >= len(files):
                return None
            next_index += 1
            return next_index - 1

    def finished(index: int, result: ParsedFile) -> None:
        nonlocal done
        results[index] = result
        with lock:
            done += 1
            count = done
        if on_progress:
            on_progress(count)

    def run() -> None:
        worker = _Worker()
        try:
            while (index := take()) is not None:
                path, source = files[index]
                connection = worker.connection or worker.start(cancel)
                if connection is None:
                    if not cancel.is_set():
                        finished(index, _failed(path, "The parser could not start"))
                    return
                result = _parse_one(connection, path, source, timeout, cancel)
                if result is None or result.error in (_TIMEOUT, _CRASH):
                    worker.stop(kill=True)
                if result is None:
                    return
                if result.error == _TIMEOUT:
                    result.error = f"Parsing took longer than {timeout:g} s"
                finished(index, result)
        finally:
            worker.stop(kill=cancel.is_set())

    count = max(1, min(max_workers, (len(files) + 19) // 20))
    threads = [threading.Thread(target=run, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return [
        result
        or _failed(
            path, "Parsing was cancelled" if cancel.is_set() else "The parser could not start"
        )
        for result, (path, _) in zip(results, files, strict=True)
    ]


_TIMEOUT = "timeout"
_CRASH = "The parser crashed on this file"


def _parse_one(
    connection: Connection, path: str, source: str, timeout: float, cancel: threading.Event
) -> ParsedFile | None:
    """None means cancelled."""
    try:
        connection.send((path, source))
        waited = 0.0
        while not connection.poll(_POLL_SECONDS):
            waited += _POLL_SECONDS
            if cancel.is_set():
                return None
            if waited >= timeout:
                return _failed(path, _TIMEOUT)
        return connection.recv()
    except (EOFError, OSError):
        return _failed(path, _CRASH)
