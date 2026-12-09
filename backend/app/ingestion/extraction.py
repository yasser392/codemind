"""Safe extraction of untrusted tar archives."""

import errno
import gzip
import tarfile
import zlib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.errors import AppError
from app.ingestion.filters import FileFilter, SkipReason


@dataclass(frozen=True)
class ExtractionLimits:
    max_files: int
    max_total_bytes: int
    # All archive entries, including skipped ones.
    max_members: int = 100_000


@dataclass
class ExtractionResult:
    files: list[str] = field(default_factory=list)
    skipped: Counter[SkipReason] = field(default_factory=Counter)


def _relative_path(name: str) -> PurePosixPath | None:
    """Drop GitHub's top folder. Any attempt to leave the target rejects the archive."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or "\0" in name:
        raise AppError("unsafe_archive", "The repository archive contains unsafe paths.", 422)
    return PurePosixPath(*path.parts[1:]) if len(path.parts) > 1 else None


class _LimitedReader:
    """Counts every decompressed byte, including skipped files and archive headers."""

    def __init__(self, stream: gzip.GzipFile, limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.total = 0

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.total += len(data)
        if self.total > self.limit:
            megabytes = self.limit // (1024 * 1024)
            raise AppError(
                "repository_too_large",
                f"The repository is larger than {megabytes} MB unpacked.",
                413,
            )
        return data


def _members(archive: Path, max_bytes: int) -> Iterator[tuple[tarfile.TarFile, tarfile.TarInfo]]:
    # "r|" reads once, front to back, in small blocks.
    try:
        with (
            gzip.open(archive, "rb") as stream,
            tarfile.open(fileobj=_LimitedReader(stream, max_bytes), mode="r|") as tar,
        ):
            for member in tar:
                yield tar, member
    except (tarfile.TarError, EOFError, zlib.error, OSError) as error:
        raise AppError("invalid_archive", "The repository archive could not be read.", 422) from (
            error
        )


def extract_archive(
    archive: Path, target: Path, file_filter: FileFilter, limits: ExtractionLimits
) -> ExtractionResult:
    """Write supported regular files under target. Never creates links or special files."""
    result = ExtractionResult()
    root = target.resolve()
    root.mkdir(parents=True, exist_ok=True)

    for count, (tar, member) in enumerate(_members(archive, limits.max_total_bytes), start=1):
        if count > limits.max_members:
            raise _too_many_files(limits.max_members)
        path = _relative_path(member.name)
        if path is None or member.isdir():
            continue
        if not member.isreg():
            result.skipped[SkipReason.SPECIAL] += 1
            continue

        name = path.as_posix()
        reason = file_filter.check_path(name) or file_filter.check_size(member.size)
        if reason is None:
            source = tar.extractfile(member)
            content = source.read() if source else b""
            reason = file_filter.check_content(content)
        if reason is not None:
            result.skipped[reason] += 1
            continue

        if len(result.files) >= limits.max_files:
            raise _too_many_files(limits.max_files)
        destination = root / path
        if not destination.resolve().is_relative_to(root):
            raise AppError("unsafe_archive", "The repository archive contains unsafe paths.", 422)
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as file:  # "x" never overwrites
                file.write(content)
        except OSError as error:
            # Name collisions, or names the filesystem cannot store. Anything else (a full
            # disk, for example) must fail the analysis rather than drop files silently.
            if error.errno not in (errno.EEXIST, errno.ENOTDIR, errno.ENAMETOOLONG):
                raise
            result.skipped[SkipReason.SPECIAL] += 1
            continue
        result.files.append(name)

    result.files.sort()
    return result


def _too_many_files(limit: int) -> AppError:
    return AppError("too_many_files", f"The repository has more than {limit:,} files.", 413)
