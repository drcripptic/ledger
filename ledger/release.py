"""Prepare a private PR branch. No pushes, merges, or Pages changes."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from ledger.preview import PREVIEW, base_digest, digest, files, recording, require, source_digest
from ledger.recording import STATE


def github(route):
    result = subprocess.run(["gh", "api", "--hostname", "github.com", route],
                            text=True, capture_output=True, timeout=30)
    require(result.returncode == 0, "Could not verify publication authority on GitHub")
    return json.loads(result.stdout)


def repository(repo):
    def git(*args):
        result = subprocess.run(["git", "-C", str(repo), *args], text=True,
                                capture_output=True, timeout=15)
        require(result.returncode == 0, "Expected a private release checkout")
        return result.stdout.strip()

    require(Path(git("rev-parse", "--show-toplevel")) == repo.resolve(),
            "Use the root of the release checkout")
    origin = git("remote", "get-url", "origin")
    match = re.fullmatch(r"(?:https://github.com/|git@github.com:)([\w-]+/[\w.-]+?)(?:\.git)?", origin)
    require(match, "Expected a GitHub origin")
    name = match[1]
    info = github("repos/" + name)
    require(info["private"] and info["full_name"] == name and info["owner"]["type"] == "User",
            "Expected a private writer-owned repository")
    branch = git("branch", "--show-current")
    require(branch and branch not in ("main", info["default_branch"]) and not git("status", "--porcelain"),
            "Use a clean, separate PR branch")
    return name


def prepare(repo, comment):
    """Read approval from the writer's account, never from local candidate data."""
    require(not Path(repo).is_symlink(), "Linked release checkout")
    repo = Path(repo).resolve(strict=True)
    name = repository(repo)
    require(isinstance(comment, int) and comment > 0, "Supply the writer's GitHub comment ID")
    reply = github(f"repos/{name}/issues/comments/{comment}")
    require(reply["user"]["type"] == "User" and reply["user"]["login"] == name.split("/")[0],
            "The writer must approve this version")
    slug, transcript, post, copies = recording()
    receipt = json.loads((STATE / "review.json").read_text())
    require(receipt["source"] == source_digest(transcript, post, copies),
            "Recording changed since preview")
    require(receipt["base"] == base_digest(repo, slug), "Published files changed since preview")
    # Freeze and hash the exact bytes to be copied. Never rebuild after approval.
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        frozen = Path(tmp)
        for path in files(PREVIEW):
            relative = path.relative_to(PREVIEW)
            require(relative.parts[0] in ("docs", slug), "Unexpected release path")
            target = frozen / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
        checksum = digest(frozen)
        trace = (frozen / slug / "trace.jsonl").read_text()
        version = json.loads(trace.splitlines()[-1])["version"]
        require(reply["body"].strip() == f"Publish {slug} v{version} {checksum}",
                "No matching writer approval for this version and digest")
        require(checksum == receipt["digest"], "Preview changed")
        require((frozen / slug / "post.md").read_bytes() == post.read_bytes(),
                "Draft differs from approved copy")
        changes = []
        for path in files(frozen):
            relative = path.relative_to(frozen)
            dest = repo / relative
            require(not any(p.is_symlink() for p in (dest, *dest.parents)),
                    "Linked release path")
            if dest.exists():
                if path.read_bytes() == dest.read_bytes():
                    continue
                require(str(relative) in {"docs/index.html", f"docs/{slug}/index.html",
                                          f"docs/{slug}/trace.jsonl", f"docs/{slug}/post.md",
                                          f"{slug}/post.md", f"{slug}/trace.jsonl"},
                        "Existing version or unrelated file changed")
            changes.append((path, dest))
        for path, dest in changes:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
    print("Prepared private branch. Recheck approval, Pages source and PR diff before merge.")
