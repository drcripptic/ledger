"""Publish the reviewed preview via a private PR branch. No network in tests."""
import json
import subprocess
from pathlib import Path

CONFIG = Path(".ledger-release.json")


def gh(*args, binary="gh"):
    """Run `gh` with these args, return stripped stdout, raise ValueError on failure."""
    result = subprocess.run([binary] + list(args), capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(result.stderr.strip())
    return result.stdout.strip()


def git(repo, *args):
    """Run `git -C repo ...` and return stripped stdout; raise ValueError on failure."""
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(result.stderr.strip())
    return result.stdout.strip()


def config():
    """Return the parsed CONFIG, or raise ValueError if it's missing."""
    if not CONFIG.exists():
        raise ValueError("Publishing is not set up in this writing folder")
    return json.loads(CONFIG.read_text())


def sync(repo):
    """`git fetch -q origin`, then `git checkout -q --detach origin/main`. Refuse if uncommitted changes."""
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True).stdout.strip()
    if status:
        raise ValueError("Refusing to sync with uncommitted changes")
    git(repo, "fetch", "-q", "origin")
    git(repo, "checkout", "-q", "--detach", "origin/main")


def release():
    """Publish the reviewed preview: branch, prepare, commit, push, open the PR and merge it."""
    from ledger.release import repository, prepare
    cfg = config()
    gh_binary = cfg.get("gh", "gh")
    repo = Path(cfg["repo"])
    slug, version, _ = recording()
    sync(repo)
    sparse = subprocess.run(["git", "-C", str(repo), "sparse-checkout", "list"],
                            capture_output=True, text=True)
    if sparse.returncode == 0:
        # A non-cone pattern, so only this post's own top-level folder is added.
        git(repo, "sparse-checkout", "add", f"/{slug}/")
    branch = f"publish/{slug}-v{version}"
    git(repo, "checkout", "-q", "-B", branch, "--no-track", "origin/main")
    try:
        repo_name = repository(repo)
        prepare(repo)
    except Exception:
        git(repo, "reset", "-q", "--hard", "origin/main")
        git(repo, "checkout", "-q", "--detach", "origin/main")
        subprocess.run(["git", "-C", str(repo), "branch", "-D", branch],
                       capture_output=True, text=True)
        subprocess.run(["git", "-C", str(repo), "clean", "-fdq"], capture_output=True, text=True)
        raise

    git(repo, "add", "-A", "docs", slug)
    git(repo, "commit", "-q", "-m", f"Publish {slug} v{version}")
    git(repo, "push", "-q", "origin", "HEAD")

    pr_body = "Tested: source, base and preview digests match.\nUndo: revert this PR and redeploy the previous site."
    url = gh("pr", "create", "--repo", repo_name, "--base", "main", "--head", branch,
             "--title", f"Publish {slug} v{version}", "--body", pr_body, binary=gh_binary)
    pr_number = url.split("/")[-1]

    pushed_commit = git(repo, "rev-parse", "HEAD")

    def pull_request():
        data = json.loads(gh("pr", "view", pr_number, "--repo", repo_name,
                             "--json", "state,headRefOid,files", binary=gh_binary))
        if data.get("headRefOid") != pushed_commit:
            raise ValueError(f"PR head {data.get('headRefOid')} is not the pushed commit {pushed_commit}")
        for entry in data.get("files", []):
            if not (entry["path"].startswith("docs/") or entry["path"].startswith(slug + "/")):
                raise ValueError(f"PR changes an unexpected file: {entry['path']}")
        return data

    # Check the PR before merging: merging is what makes the post public.
    pull_request()
    merge_argv = [a.replace("{repo}", repo_name).replace("{pr}", pr_number)
                  for a in cfg["merge"]]
    result = subprocess.run(merge_argv, capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"Merge failed: stdout={result.stdout.strip()}, stderr={result.stderr.strip()}")
    # A zero exit isn't proof: GitHub must say MERGED.
    if pull_request()["state"] != "MERGED":
        raise ValueError(f"PR {pr_number} is not merged on GitHub")

    owner = repo_name.split("/")[0].lower()
    name = repo_name.split("/")[1]
    url = f"https://{owner}.github.io/{name}/{slug}/"
    print(url)
    return url


def recording():
    """Get the slug and version from the current preview."""
    from ledger.preview import PREVIEW, STATE
    info = json.loads((STATE / "session").read_text())
    slug = info["slug"]
    trace = PREVIEW / slug / "trace.jsonl"
    lines = trace.read_text().strip().splitlines()
    last_entry = json.loads(lines[-1])
    version = last_entry["version"]
    return slug, version, None
