import threading
import time

import pytest

from app.parsing import workers
from app.parsing.workers import parse_files


def test_results_keep_order_and_report_progress() -> None:
    files = [(f"f{i}.py", f"def f{i}(): pass") for i in range(5)]
    seen: list[int] = []
    results = parse_files(files, timeout=10, max_workers=2, on_progress=seen.append)
    assert [r.symbols[0].name for r in results] == [f"f{i}" for i in range(5)]
    assert sorted(seen) == [1, 2, 3, 4, 5]


def test_hanging_and_crashing_files_do_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workers, "PARSE_FUNCTION", "tests.parse_stub:parse")
    files = [("hang.py", ""), ("crash.py", ""), ("ok.py", "")]
    results = parse_files(files, timeout=0.5, max_workers=1)
    assert [r.error for r in results] == [
        "Parsing took longer than 0.5 s",
        "The parser crashed on this file",
        None,
    ]


def test_cancel_stops_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workers, "PARSE_FUNCTION", "tests.parse_stub:parse")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    started = time.monotonic()
    parse_files([("hang.py", "")] * 20, timeout=30, max_workers=2, cancel=cancel)
    assert time.monotonic() - started < 5


def test_slow_worker_start_does_not_count_against_the_file_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(workers, "PARSE_FUNCTION", "tests.slow_start_stub:parse")
    results = parse_files([("ok.py", "")], timeout=0.5, max_workers=1)
    assert results[0].error is None
