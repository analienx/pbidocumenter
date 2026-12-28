"""PyPI shows docs/PYPI.md on its own site, where links into the repository lead nowhere."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = re.compile(
    r"https://(?:github\.com/analienx/pbidocumenter/(?:blob|raw)|raw\.githubusercontent\.com/analienx/pbidocumenter)"
    r"/main/([^#]+)"
)


def test_the_pypi_page_has_only_full_addresses_of_files_that_exist() -> None:
    assert 'readme = "docs/PYPI.md"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", (ROOT / "docs/PYPI.md").read_text(encoding="utf-8"))
    assert links and all(link.startswith("https://") for link in links)
    files = [match[1] for link in links if (match := REPOSITORY.match(link))]
    assert files and [path for path in files if not (ROOT / path).is_file()] == []
