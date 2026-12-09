import pytest

from app.ingestion.filters import FileFilter, SkipReason

file_filter = FileFilter(max_file_bytes=100)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("src/app.py", None),
        ("web/index.tsx", None),
        ("README.md", None),
        ("src/environment.py", None),
        ("src/build_tools.py", None),
        ("src/credentials_form.py", None),
        ("node_modules/x/index.js", SkipReason.IGNORED),
        ("web/node_modules/x/index.js", SkipReason.IGNORED),
        ("dist/app.js", SkipReason.IGNORED),
        ("pkg/__pycache__/a.py", SkipReason.IGNORED),
        ("static/app.min.js", SkipReason.IGNORED),
        ("static/app.js.map", SkipReason.IGNORED),
        ("package-lock.json", SkipReason.IGNORED),
        ("uv.lock", SkipReason.IGNORED),
        ("logo.PNG", SkipReason.BINARY),
        ("data.tar.gz", SkipReason.BINARY),
        (".env", SkipReason.SECRET),
        ("config/.env.production", SkipReason.SECRET),
        ("certs/server.PEM", SkipReason.SECRET),
        ("id_rsa", SkipReason.SECRET),
        ("credentials.json", SkipReason.SECRET),
        (".aws/credentials", SkipReason.SECRET),
        ("main.go", SkipReason.UNSUPPORTED),
        ("Dockerfile", SkipReason.UNSUPPORTED),
    ],
)
def test_path_rules(path: str, reason: SkipReason | None) -> None:
    assert file_filter.check_path(path) is reason


def test_size_limit_is_inclusive() -> None:
    assert file_filter.check_size(100) is None
    assert file_filter.check_size(101) is SkipReason.TOO_LARGE


def test_null_bytes_mean_binary() -> None:
    assert file_filter.check_content(b"print('ok')") is None
    assert file_filter.check_content(b"abc\x00def") is SkipReason.BINARY


def test_extra_patterns_are_ignored() -> None:
    custom = FileFilter(max_file_bytes=100, extra_ignores=["legacy", "*.generated.ts"])
    assert custom.check_path("src/legacy/a.py") is SkipReason.IGNORED
    assert custom.check_path("src/api.generated.ts") is SkipReason.IGNORED
