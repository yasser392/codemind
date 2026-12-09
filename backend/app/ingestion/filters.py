"""Decides which repository files are indexed."""

from collections.abc import Iterable
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

SOURCE_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescript",
}
DOC_LANGUAGES = {".md": "markdown", ".mdx": "markdown", ".rst": "text", ".txt": "text"}
# Read for import resolution, not searched as code.
CONFIG_FILES = {"tsconfig.json": "json", "jsconfig.json": "json", "package.json": "json"}

IGNORE_PATTERNS = [
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "bower_components",
    ".venv",
    "venv",
    "site-packages",
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "coverage",
    "htmlcov",
    "vendor",
    "*.egg-info",
    "*.min.js",
    "*.min.css",
    "*.map",
    "*.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "npm-shrinkwrap.json",
]

SECRET_PATTERNS = [
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    "credentials",
    "credentials.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".htpasswd",
]

BINARY_SUFFIXES = frozenset(
    [
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".tiff",
        ".avif",
        ".mp3",
        ".mp4",
        ".wav",
        ".ogg",
        ".webm",
        ".mov",
        ".avi",
        ".zip",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".tar",
        ".jar",
        ".whl",
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".so",
        ".dll",
        ".dylib",
        ".exe",
        ".bin",
        ".o",
        ".a",
        ".class",
        ".pyc",
        ".wasm",
        ".db",
        ".sqlite",
        ".npy",
        ".npz",
        ".pkl",
        ".pt",
        ".onnx",
        ".parquet",
    ]
)


class SkipReason(StrEnum):
    IGNORED = "ignored"
    SECRET = "secret"  # noqa: S105
    BINARY = "binary"
    TOO_LARGE = "too_large"
    UNSUPPORTED = "unsupported"
    SPECIAL = "special"


def language_for(path: str) -> str | None:
    pure = PurePosixPath(path)
    suffix = pure.suffix.lower()
    return CONFIG_FILES.get(pure.name) or SOURCE_LANGUAGES.get(suffix) or DOC_LANGUAGES.get(suffix)


def _matches(name: str, patterns: Iterable[str]) -> bool:
    return any(fnmatchcase(name, pattern) for pattern in patterns)


class FileFilter:
    def __init__(self, *, max_file_bytes: int, extra_ignores: Iterable[str] = ()) -> None:
        self.max_file_bytes = max_file_bytes
        self.ignores = [*IGNORE_PATTERNS, *(pattern.lower() for pattern in extra_ignores)]

    def check_path(self, path: str) -> SkipReason | None:
        pure = PurePosixPath(path)
        name = pure.name.lower()
        # credentials.py is source code, so only non-source files count as secrets there.
        is_source = pure.suffix.lower() in SOURCE_LANGUAGES
        if _matches(name, SECRET_PATTERNS) and not (is_source and name.startswith("credentials.")):
            return SkipReason.SECRET
        if any(_matches(part.lower(), self.ignores) for part in pure.parts):
            return SkipReason.IGNORED
        if pure.suffix.lower() in BINARY_SUFFIXES:
            return SkipReason.BINARY
        return None if language_for(path) else SkipReason.UNSUPPORTED

    def check_size(self, size: int) -> SkipReason | None:
        return SkipReason.TOO_LARGE if size > self.max_file_bytes else None

    def check_content(self, content: bytes) -> SkipReason | None:
        return SkipReason.BINARY if b"\0" in content else None
