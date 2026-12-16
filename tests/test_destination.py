from pathlib import Path

import pytest

from ledger.destination import destination


@pytest.mark.parametrize("slug", ["a", "summer-2", "3", "a" * 64])
def test_relative_destination(slug):
    assert destination(slug) == Path(slug) / "post.md"


@pytest.mark.parametrize("slug", [
    "", "../p", "/p", "a/b", "Docs", "é", "a\n", "a--b", "-q", "x-", "a" * 65,
    "docs", "index", None, 1,
])
def test_invalid_destination(slug):
    with pytest.raises(ValueError):
        destination(slug)
