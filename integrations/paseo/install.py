"""Install the writing chat's workspace-local commands, without editing provider settings."""
import argparse
from pathlib import Path
import json
import re
import shlex


def install(root, binary, slug, release=None, merge=None, gh=None):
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
    if release is not None:
        if merge is None or not isinstance(merge, list):
            raise ValueError("Merge must be a list of strings")
        if "{repo}" not in merge or "{pr}" not in merge:
            raise ValueError("Merge must contain both {repo} and {pr}")
        for provider in (".agents", ".claude", ".codex"):
            cmd_path = root / provider / "skills" / "ledger-publish" / "SKILL.md"
            template = (Path(__file__).parent / "ledger-publish" / "SKILL.md").read_text()
            body = template.replace("@LEDGER@", shlex.quote(str(binary.absolute())))
            writes[cmd_path] = body
        opencode_path = root / ".opencode" / "commands" / "ledger-publish.md"
        writes[opencode_path] = body
        config_data = {"repo": str(release.resolve()), "merge": merge}
        if gh is not None:
            config_data["gh"] = gh
        config_path = root / ".ledger-release.json"
        if config_path.exists():
            existing = json.loads(config_path.read_text())
            if existing != config_data:
                raise ValueError(f"Refusing to overwrite {config_path}")
    for path, body in writes.items():
        if not path.resolve().is_relative_to(root.resolve()) or (path.exists() and path.read_text() != body):
            raise ValueError(f"Refusing to overwrite {path}")
    for path, body in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    if release is not None:
        config_path = root / ".ledger-release.json"
        if not config_path.exists():
            config_path.write_text(json.dumps(config_data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("slug")
    parser.add_argument("--release", type=Path, default=None)
    parser.add_argument("--merge", nargs="*", default=[])
    parser.add_argument("--gh", default=None)
    args = parser.parse_args()
    install(args.folder, args.binary, args.slug, release=args.release, merge=args.merge or None, gh=args.gh)
