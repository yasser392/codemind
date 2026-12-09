import io
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest

from app.errors import AppError
from app.ingestion.extraction import ExtractionLimits, extract_archive
from app.ingestion.filters import FileFilter, SkipReason

Member = tuple[str, bytes | Callable[[tarfile.TarInfo], None]]
LIMITS = ExtractionLimits(max_files=10, max_total_bytes=100_000)


def link(kind: bytes, target: str) -> Callable[[tarfile.TarInfo], None]:
    def apply(info: tarfile.TarInfo) -> None:
        info.type = kind
        info.linkname = target

    return apply


def make_archive(path: Path, members: list[Member]) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        for name, content in members:
            info = tarfile.TarInfo(name)
            if callable(content):
                content(info)
                tar.addfile(info)
            else:
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    return path


def extract(tmp_path: Path, members: list[Member], limits: ExtractionLimits = LIMITS):
    archive = make_archive(tmp_path / "a.tar.gz", members)
    target = tmp_path / "out"
    return extract_archive(archive, target, FileFilter(max_file_bytes=1000), limits), target


def files_in(target: Path) -> list[str]:
    return sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())


def test_extracts_supported_files_without_the_top_folder(tmp_path: Path) -> None:
    result, target = extract(
        tmp_path, [("repo-abc/src/a.py", b"x = 1\n"), ("repo-abc/README.md", b"# Hi\n")]
    )
    assert files_in(target) == ["README.md", "src/a.py"]
    assert (target / "src/a.py").read_bytes() == b"x = 1\n"
    assert result.files == ["README.md", "src/a.py"]


def test_counts_skipped_files_by_reason(tmp_path: Path) -> None:
    result, target = extract(
        tmp_path,
        [
            ("r/a.py", b"ok"),
            ("r/.env", b"KEY=1"),
            ("r/b.py", b"a\x00b"),
            ("r/c.py", b"x" * 1001),
            ("r/main.go", b"package main"),
        ],
    )
    assert files_in(target) == ["a.py"]
    assert result.skipped == {
        SkipReason.SECRET: 1,
        SkipReason.BINARY: 1,
        SkipReason.TOO_LARGE: 1,
        SkipReason.UNSUPPORTED: 1,
    }


@pytest.mark.parametrize(
    "name", ["r/../../evil.py", "/r/evil.py", "r/a/../../../evil.py", "../evil.py", "r/..\\evil.py"]
)
def test_path_escape_fails_the_whole_archive(tmp_path: Path, name: str) -> None:
    with pytest.raises(AppError) as error:
        extract(tmp_path, [(name, b"bad")])
    assert error.value.code == "unsafe_archive"
    assert not list(tmp_path.rglob("*evil.py"))


@pytest.mark.parametrize(
    "kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE]
)
def test_links_and_devices_are_skipped(tmp_path: Path, kind: bytes) -> None:
    result, target = extract(tmp_path, [("r/a.py", link(kind, "/etc/passwd")), ("r/b.py", b"ok")])
    assert files_in(target) == ["b.py"]
    assert result.skipped == {SkipReason.SPECIAL: 1}


def test_file_cannot_be_written_through_a_symlink(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    extract(tmp_path, [("r/dir", link(tarfile.SYMTYPE, str(outside))), ("r/dir/a.py", b"bad")])
    assert list(outside.iterdir()) == []


def test_file_count_limit_counts_skipped_files_too(tmp_path: Path) -> None:
    limits = ExtractionLimits(max_files=2, max_total_bytes=100_000, max_members=5)
    with pytest.raises(AppError) as error:
        extract(tmp_path, [(f"r/{i}.py", b"x") for i in range(3)], limits)
    assert error.value.code == "too_many_files"
    with pytest.raises(AppError) as error:
        extract(tmp_path, [(f"r/{i}.go", b"x") for i in range(6)], limits)
    assert error.value.code == "too_many_files"


def test_total_size_limit_includes_skipped_content(tmp_path: Path) -> None:
    # A huge skipped member still has to be decompressed, so it counts.
    with pytest.raises(AppError) as error:
        extract(tmp_path, [("r/zeros.bin", b"\0" * 200_000)])
    assert error.value.code == "repository_too_large"


def test_corrupt_archive_is_a_clear_error(tmp_path: Path) -> None:
    archive = tmp_path / "bad.tar.gz"
    archive.write_bytes(b"not an archive")
    with pytest.raises(AppError) as error:
        extract_archive(archive, tmp_path / "out", FileFilter(max_file_bytes=10), LIMITS)
    assert error.value.code == "invalid_archive"


def test_case_or_name_collision_does_not_crash(tmp_path: Path) -> None:
    result, _ = extract(tmp_path, [("r/a.py", b"1"), ("r/a.py/b.py", b"2"), ("r/a.py", b"3")])
    assert result.files == ["a.py"]


def test_oversized_header_is_stopped_before_it_is_loaded(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.gz"
    info = tarfile.TarInfo("r/a.py")
    info.pax_headers = {"comment": "x" * 300_000}
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        tar.addfile(info)
    with pytest.raises(AppError) as error:
        extract_archive(archive, tmp_path / "out", FileFilter(max_file_bytes=10), LIMITS)
    assert error.value.code == "repository_too_large"


def test_overlong_file_name_is_skipped_not_fatal(tmp_path: Path) -> None:
    long_name = "r/" + "a" * 300 + ".py"
    result, target = extract(tmp_path, [(long_name, b"x"), ("r/ok.py", b"ok")])
    assert files_in(target) == ["ok.py"]
    assert result.skipped == {SkipReason.SPECIAL: 1}
