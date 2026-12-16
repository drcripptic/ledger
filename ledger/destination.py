import re
from pathlib import Path


def destination(slug: str) -> Path:
    if not isinstance(slug, str):
        raise ValueError("Slug must be a string")
    if not slug or len(slug) > 64:
        raise ValueError("Slug must be 1-64 characters")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise ValueError("Slug must be lowercase ASCII letters and digits, separated by single hyphens")
    if slug in ("docs", "index"):
        raise ValueError("Reserved name")
    return Path(slug) / "post.md"
