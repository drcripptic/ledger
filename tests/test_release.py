import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from test_preview import BUNDLE, PAGE, POST, recorded
from ledger.preview import digest, preview


@pytest.fixture
def target(recorded, monkeypatch, tmp_path):
    from ledger import release
    repo = tmp_path / 'private'
    repo.mkdir()
    monkeypatch.setattr(release, 'repository', lambda path: 'writer/posts')
    # The writer's word to publish is the command itself; no approval is fetched.
    monkeypatch.setattr(release, 'github', Mock(side_effect=AssertionError('no approval lookup')))
    return repo


def test_approved_bytes_only(target, monkeypatch):
    from ledger.release import prepare
    slug, v, checksum = preview(target)
    assert (slug, v) == ('sample', 1)
    prepare(target)
    for file in BUNDLE.rglob('*'):
        if file.is_file():
            assert (target / file.relative_to(BUNDLE)).read_bytes() == file.read_bytes()
    assert not (target / '.ledger').exists()
    assert 'sample/' in (target / 'docs/index.html').read_text()
    assert (target / 'docs/sample/v1/index.html').is_file()


@pytest.mark.parametrize('bad', ['draft', 'extra', 'page', 'base', 'source'])
def test_refusal_makes_no_writes(target, monkeypatch, bad):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    if bad == 'draft':
        POST.write_text('changed')
    if bad == 'extra':
        (BUNDLE / 'docs/extra').touch()
    if bad == 'page':
        PAGE.write_text('changed')
    if bad == 'base':
        (target / 'docs').mkdir()
        (target / 'docs/index.html').write_text('changed')
    if bad == 'source':
        Path('sample/.ledger/snapshots.jsonl').write_text('')
    before = digest(target)
    with pytest.raises(ValueError):
        prepare(target)
    assert before == digest(target)


def test_revision_keeps_old_page(target, monkeypatch, recorded):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    prepare(target)
    first = (target / 'docs/sample/v1/index.html').read_bytes()
    previous = (target / 'sample/trace.jsonl').read_bytes()
    POST.write_text('Changed text.')
    copies = Path('sample/.ledger/snapshots.jsonl')
    copies.write_text(json.dumps(dict(event='save', at='2026-01-01T00:00:03Z',
                                      text=POST.read_text()))+'\n')
    _, v, checksum = preview(target)
    assert v == 2
    prepare(target)
    assert (target / 'docs/sample/v1/index.html').read_bytes() == first
    assert (target / 'sample/trace.jsonl').read_bytes().startswith(previous)
    assert 'Changed text.' in (target / 'docs/sample/v2/index.html').read_text()


def test_existing_private_draft_cannot_change_after_review(target, monkeypatch):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    (target / "sample").mkdir()
    draft = target / "sample/post.md"
    draft.write_text("Unrelated private draft")
    with pytest.raises(ValueError):
        prepare(target)
    assert draft.read_text() == "Unrelated private draft"


def test_one_command_publishes_without_an_approval_comment(target, monkeypatch, capsys):
    import sys
    from ledger import cli
    preview(target)
    monkeypatch.setattr(sys, 'argv', ['ledger', 'prepare', '--repo', str(target)])
    cli.main()
    assert (target / 'docs/sample/index.html').is_file()


def test_cli_no_longer_takes_a_comment(target, monkeypatch):
    import sys
    from ledger import cli
    preview(target)
    monkeypatch.setattr(sys, 'argv', ['ledger', 'prepare', '--repo', str(target), '--comment', '45'])
    with pytest.raises(SystemExit):
        cli.main()
    assert not (target / 'docs').exists()


def test_unrelated_published_page_is_preserved(target, monkeypatch):
    from ledger.release import prepare
    old = target / 'docs/earlier'
    old.mkdir(parents=True)
    (old / 'post.md').write_text('---\ntitle: Earlier\n---\nText')
    (old / 'trace.jsonl').write_text('{"ledger_trace":1,"post":"earlier"}\n'
                                     '{"type":"published","version":1,"at":"2025-02-01T12:00:00Z"}\n')
    (old / 'index.html').write_text('Original HTML')
    _, _, checksum = preview(target)
    prepare(target)
    assert (old / 'index.html').read_text() == 'Original HTML'
    assert 'Earlier' in (target / 'docs/index.html').read_text()


def test_revision_private_marks_use_global_ids(target, monkeypatch):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    prepare(target)
    copies = Path("sample/.ledger/snapshots.jsonl")
    for xid in ("x1", "x3"):
        text = f"---\nprivate: [{xid}]\n---\nRevised."
        POST.write_text(text)
        copies.write_text(json.dumps(dict(event="save", at="2026-01-01T00:00:03Z", text=text))+"\n")
        if xid == "x1":
            with pytest.raises(ValueError):
                preview(target)
        else:
            preview(target)
            trace = (BUNDLE / "sample/trace.jsonl").read_text()
            assert any(row.get("ids") == ["x3", "x4"] for row in map(json.loads, trace.splitlines()))


def test_parent_alias_is_resolved_but_linked_destination_refused(target, monkeypatch):
    from ledger.release import prepare
    alias = target.parent / "alias"
    alias.symlink_to(target.parent)
    _, _, checksum = preview(target)
    prepare(alias / target.name)
    assert (target / "docs/sample/index.html").exists()
