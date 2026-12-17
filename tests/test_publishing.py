"""/ledger-publish: one writer command releases the reviewed preview. No network."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_preview import BUNDLE, POST, recorded
from ledger.preview import preview


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(recorded, tmp_path, monkeypatch):
    """A bare 'GitHub' remote with an empty docs/ site and a private note, and a sparse release clone."""
    for key, value in dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                           GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1").items():
        monkeypatch.setenv(key, value)
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "docs").mkdir()
    (seed / "docs/.nojekyll").write_text("")
    (seed / "NOTES.md").write_text("private notes")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "seed")
    git(seed, "push", "-q", str(remote), "main")
    repo = tmp_path / "posts"
    subprocess.run(["git", "clone", "-q", "--sparse", str(remote), str(repo)], check=True)
    # Non-cone patterns: cone mode always checks out top-level files such as private notes.
    git(repo, "sparse-checkout", "set", "--no-cone", "/docs/")
    from ledger import publishing, release

    def repository(path):
        # Like the real check: a Path, on a separate branch, never a detached HEAD or main.
        assert isinstance(path, Path)
        branch = git(path, "branch", "--show-current")
        if not branch or branch == "main":
            raise ValueError("Use a clean, separate PR branch")
        return "writer/posts"

    monkeypatch.setattr(release, "repository", repository)
    calls = []
    github = dict(state="MERGED", head=None, files=None)

    def gh(*args, binary="gh"):
        """A stand-in GitHub: creates PR 7 for the pushed branch and reports it back."""
        calls.append(dict(args=args, binary=binary))
        if args[:2] == ("pr", "create"):
            return "https://github.com/writer/posts/pull/7"
        assert args[:3] == ("pr", "view", "7")
        branch = "publish/sample-v1"
        head = github["head"] or git(remote, "rev-parse", branch)
        files = github["files"] or git(remote, "diff", "--name-only", "main", branch).splitlines()
        return json.dumps(dict(state=github["state"], headRefOid=head,
                               files=[dict(path=f) for f in files]))

    monkeypatch.setattr(publishing, "gh", gh)
    record = tmp_path / "merged.txt"
    merge = [sys.executable, "-c",
             "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(' '.join(sys.argv[2:]))",
             str(record), "{repo}", "{pr}"]
    Path(".ledger-release.json").write_text(json.dumps(dict(repo=str(repo), merge=merge)))
    return dict(repo=repo, remote=remote, record=record, calls=calls, github=github)


def test_one_command_publishes_the_reviewed_preview(clone, capsys):
    from ledger.publishing import release
    _, version, _ = preview()
    assert version == 1
    release()
    remote = clone["remote"]
    files = git(remote, "ls-tree", "-r", "--name-only", "publish/sample-v1").splitlines()
    assert "docs/sample/index.html" in files and "sample/post.md" in files
    assert "NOTES.md" in files
    shown = git(remote, "show", "publish/sample-v1:docs/sample/index.html")
    assert shown == (BUNDLE / "docs/sample/index.html").read_text().rstrip("\n")
    assert git(remote, "log", "-1", "--format=%s", "publish/sample-v1") == "Publish sample v1"
    assert clone["record"].read_text() == "writer/posts 7"
    create = clone["calls"][0]["args"]
    assert create[:2] == ("pr", "create")
    body = create[create.index("--body") + 1]
    # The PR states what was checked and how to undo it.
    assert "Tested: source, base and preview digests match." in body
    assert "Undo: revert this PR and redeploy the previous site." in body
    assert ("pr", "view", "7") == clone["calls"][1]["args"][:3]
    out = capsys.readouterr().out
    assert "https://writer.github.io/posts/sample/" in out
    # The private notes never reach the release clone's working tree.
    assert not (clone["repo"] / "NOTES.md").exists()


def test_preview_uses_the_configured_clone(clone):
    """A preview built from the writing folder already includes the release clone's site."""
    git(clone["repo"], "checkout", "-q", "--detach", "HEAD")
    _, _, _ = preview()
    receipt = json.loads(Path(".ledger/review.json").read_text())
    empty = __import__("hashlib").sha256(b"[]").hexdigest()
    assert receipt["base"][0] != empty  # docs/.nojekyll from the clone was counted


def test_refusal_commits_and_pushes_nothing(clone):
    from ledger.publishing import release
    preview()
    POST.write_text("changed after review")
    with pytest.raises(ValueError):
        release()
    branches = git(clone["remote"], "branch", "--list").split()
    assert branches == ["*", "main"] or branches == ["main"]
    assert not clone["record"].exists()
    assert not clone["calls"]
    assert git(clone["repo"], "status", "--porcelain") == ""


def test_failed_merge_is_reported(clone):
    from ledger.publishing import release
    config = json.loads(Path(".ledger-release.json").read_text())
    config["merge"] = [sys.executable, "-c", "import sys; sys.exit(3)"]
    Path(".ledger-release.json").write_text(json.dumps(config))
    preview()
    with pytest.raises(ValueError, match="(?i)merge"):
        release()


def test_without_configuration_nothing_runs(recorded):
    from ledger.publishing import release
    preview()
    with pytest.raises(ValueError, match="(?i)not set up"):
        release()


def test_cli_release(clone, monkeypatch):
    from ledger import cli
    preview()
    monkeypatch.setattr(sys, "argv", ["ledger", "release"])
    cli.main()
    assert clone["record"].read_text() == "writer/posts 7"


def test_merge_refusal_reports_stdout_and_stderr(clone):
    from ledger.publishing import release
    config = json.loads(Path(".ledger-release.json").read_text())
    config["merge"] = [sys.executable, "-c",
                       "import sys; print('reason on stdout'); print('reason on stderr', file=sys.stderr); sys.exit(1)",
                       "{repo}", "{pr}"]
    Path(".ledger-release.json").write_text(json.dumps(config))
    preview()
    with pytest.raises(ValueError) as refused:
        release()
    assert "reason on stdout" in str(refused.value) and "reason on stderr" in str(refused.value)


@pytest.mark.parametrize("bad", ["state", "head", "files"])
def test_merge_is_confirmed_on_github(clone, capsys, bad):
    """A zero exit isn't enough: GitHub must say MERGED, for the pushed commit, with only this post's files."""
    from ledger.publishing import release
    if bad == "state":
        clone["github"]["state"] = "OPEN"
    if bad == "head":
        clone["github"]["head"] = "0" * 40
    if bad == "files":
        clone["github"]["files"] = ["docs/sample/index.html", "NOTES.md"]
    preview()
    with pytest.raises(ValueError):
        release()
    assert "github.io" not in capsys.readouterr().out
    if bad != "state":
        # A wrong head or a stray file is caught before the merge, so nothing is published.
        assert not clone["record"].exists()


def test_configured_gh_is_used(clone):
    from ledger.publishing import release
    config = json.loads(Path(".ledger-release.json").read_text())
    config["gh"] = "/opt/wrapper/gh"
    Path(".ledger-release.json").write_text(json.dumps(config))
    preview()
    release()
    assert {c["binary"] for c in clone["calls"]} == {"/opt/wrapper/gh"}
