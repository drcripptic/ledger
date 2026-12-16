"""Slice 1 (issue #13): an installed `ledger` command, with recording markers."""

import subprocess
import sys
from pathlib import Path

LEDGER = Path(sys.executable).parent / "ledger"


def run(*args, cwd="/"):
    return subprocess.run([str(LEDGER), *args], capture_output=True, text=True, cwd=cwd)


def test_installed_as_a_command():
    assert LEDGER.exists()


def test_help_from_any_folder(tmp_path):
    r = run("--help", cwd=tmp_path)
    assert r.returncode == 0
    for sub in ("start", "end", "private"):
        assert sub in r.stdout


def test_unbound_markers_never_claim_to_record(tmp_path):
    for args in (("start", "a-post"), ("end",), ("private",)):
        result = run(*args, cwd=tmp_path)
        assert result.returncode != 0
        assert "Recording." not in result.stdout
        assert "Traceback" not in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_start_needs_a_slug(tmp_path):
    result = run("start", cwd=tmp_path)
    assert result.returncode != 0
    assert "slug" in result.stderr
    assert "Traceback" not in result.stderr
