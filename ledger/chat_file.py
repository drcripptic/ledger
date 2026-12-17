"""Allow only structured native file actions on the one draft."""
from pathlib import Path

FIELDS = {
    "read": (set(), {"content"}, {"content", "offset", "limit"}),
    "write": ({"content"},),
    "edit": ({"newString"}, {"unifiedDiff"}, {"oldString", "newString"},
             {"oldString", "newString", "unifiedDiff"}),
}
RENAME = {"oldString": "old_string", "newString": "new_string"}


def post_tool(detail, post):
    if not isinstance(detail, dict) or not isinstance(detail.get("filePath"), str):
        raise ValueError("Missing file detail")
    path = Path(detail["filePath"])
    if path not in (post, post.absolute()):
        raise ValueError("Unexpected file access")
    kind = detail.get("type")
    fields = set(detail) - {"type", "filePath"}
    if not isinstance(kind, str) or fields not in FIELDS.get(kind, ()):
        raise ValueError("Unsupported file operation")
    data = {"file_path": str(post)}
    for field in sorted(fields):
        expected = int if field in ("offset", "limit") else str
        if type(detail[field]) is not expected:
            raise ValueError("Invalid file detail")
        data[RENAME.get(field, field)] = detail[field]
    return kind.title(), data
