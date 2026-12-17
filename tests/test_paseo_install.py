"""The writing chat's commands: /ledger-start, /ledger-end and /ledger-preview.

integrations/paseo/install.py installs each command for every supported provider in the writing
folder. /ledger-preview rebuilds the private preview from the finished recording, so a writer
never needs a terminal after an update. It runs the installed CLI's `preview` once and nothing else.
Installing again adds a missing command and leaves identical ones alone. It refuses to overwrite
a command that differs.
"""
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "paseo_install", Path(__file__).parent.parent / "integrations/paseo/install.py")
paseo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(paseo)


@pytest.fixture
def folder(tmp_path):
    binary = tmp_path / "bin/ledger"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\n")
    root = tmp_path / "writing"
    root.mkdir()
    return root, binary


def bodies(root, command):
    return {p: p.read_text() for p in [*root.glob(f".*/skills/{command}/SKILL.md"),
                                       *root.glob(f".opencode/commands/{command}.md")]}


def test_three_commands_for_every_provider(folder):
    root, binary = folder
    paseo.install(root, binary, "a-post")
    for command in ("ledger-start", "ledger-end", "ledger-preview"):
        found = bodies(root, command)
        assert len(found) == 4 and len(set(found.values())) == 1


def test_preview_runs_only_the_preview(folder):
    root, binary = folder
    paseo.install(root, binary, "a-post")
    body = next(iter(bodies(root, "ledger-preview").values()))
    assert f"{binary} preview" in body
    assert "chat-end" not in body and "chat-start" not in body
    assert "@LEDGER@" not in body


def test_adding_preview_to_an_older_install(folder):
    root, binary = folder
    paseo.install(root, binary, "a-post")
    for path in bodies(root, "ledger-preview"):
        path.unlink()
    paseo.install(root, binary, "a-post")
    assert len(bodies(root, "ledger-preview")) == 4


def test_refuses_to_overwrite_a_changed_command(folder):
    root, binary = folder
    paseo.install(root, binary, "a-post")
    path = next(iter(bodies(root, "ledger-preview")))
    path.write_text("changed")
    with pytest.raises(ValueError):
        paseo.install(root, binary, "a-post")
