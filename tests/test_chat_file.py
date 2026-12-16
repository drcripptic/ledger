from pathlib import Path
import pytest

from ledger.chat_file import post_tool

POST = Path("example/post.md")


@pytest.mark.parametrize("kind,extra", [
    ("read", {"content": "Draft", "offset": 1, "limit": 20}),
    ("write", {"content": "Draft"}),
    ("edit", {"newString": "Draft"}),
    ("edit", {"unifiedDiff": "diff"}),
    ("edit", {"oldString": "one", "newString": "two", "unifiedDiff": "diff"}),
])
def test_keep_payload_normalize_path(kind, extra):
    for path in [POST, POST.absolute()]:
        name, data = post_tool({"type": kind, "filePath": str(path), **extra}, POST)
        assert name == kind.title()
        assert data == {"file_path": str(POST), **{
            {"oldString": "old_string", "newString": "new_string"}.get(k, k): v
            for k, v in extra.items()}}


@pytest.mark.parametrize("detail", [
    None, [], {}, {"type": "read"}, {"type": "read", "filePath": None},
    {"type": "read", "filePath": "other/post.md"},
    {"type": "read", "filePath": "other/../example/post.md"},
    {"type": "shell", "filePath": str(POST)},
    {"type": "edit", "filePath": str(POST), "secondPath": "other"},
    {"type": "read", "filePath": str(POST), "content": ["not text"]},
    {"type": "write", "filePath": str(POST), "content": "x", "limit": 3},
])
def test_reject_unrelated_or_ambiguous_details(detail):
    with pytest.raises(ValueError):
        post_tool(detail, POST)
