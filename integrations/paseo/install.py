"""Install the writing chat's workspace-local commands, without editing provider settings."""
import argparse
from pathlib import Path
import re
import shlex


def install(root, binary, slug):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 64 or slug in ("docs", "index"):
        raise ValueError("Invalid post slug")
    if not binary.is_file() or not root.is_dir():
        raise ValueError("Provide the installed CLI and an existing writing directory")
    writes = {}
    for command in ("ledger-start", "ledger-end", "ledger-preview"):
        template = (Path(__file__).parent / command / "SKILL.md").read_text()
        body = template.replace("@LEDGER@", shlex.quote(str(binary.absolute()))).replace("@POST@", slug)
        for provider in (".agents", ".claude", ".codex"):
            writes[root / provider / "skills" / command / "SKILL.md"] = body
        writes[root / ".opencode" / "commands" / (command + ".md")] = body
    for path, body in writes.items():
        if not path.resolve().is_relative_to(root.resolve()) or (path.exists() and path.read_text() != body):
            raise ValueError(f"Refusing to overwrite {path}")
    for path, body in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("slug")
    args = parser.parse_args()
    install(args.folder, args.binary, args.slug)
