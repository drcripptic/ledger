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
    return repo


def approval(monkeypatch, checksum, version=1, login='writer'):
    from ledger import release
    response = {'user': {'login': login, 'type': 'User'},
                'body': f'Publish sample v{version} {checksum}'}
    monkeypatch.setattr(release, 'github', Mock(return_value=response))


def test_approved_bytes_only(target, monkeypatch):
    from ledger.release import prepare
    slug, v, checksum = preview(target)
    assert (slug, v) == ('sample', 1)
    approval(monkeypatch, checksum)
    prepare(target, 45)
    for file in BUNDLE.rglob('*'):
        if file.is_file():
            assert (target / file.relative_to(BUNDLE)).read_bytes() == file.read_bytes()
    assert not (target / '.ledger').exists()
    assert 'sample/' in (target / 'docs/index.html').read_text()
    assert (target / 'docs/sample/v1/index.html').is_file()


@pytest.mark.parametrize('bad', ['actor', 'digest', 'draft', 'extra', 'page', 'base', 'version', 'source'])
def test_refusal_makes_no_writes(target, monkeypatch, bad):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    approval(monkeypatch, 'abc' if bad == 'digest' else checksum,
             version=2 if bad == 'version' else 1,
             login='agent' if bad == 'actor' else 'writer')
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
        prepare(target, 45)
    assert before == digest(target)


def test_revision_keeps_old_page(target, monkeypatch, recorded):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    approval(monkeypatch, checksum)
    prepare(target, 45)
    first = (target / 'docs/sample/v1/index.html').read_bytes()
    previous = (target / 'sample/trace.jsonl').read_bytes()
    POST.write_text('Changed text.')
    copies = Path('sample/.ledger/snapshots.jsonl')
    copies.write_text(json.dumps(dict(event='save', at='2026-01-01T00:00:03Z',
                                      text=POST.read_text()))+'\n')
    _, v, checksum = preview(target)
    assert v == 2
    approval(monkeypatch, checksum, v)
    prepare(target, 46)
    assert (target / 'docs/sample/v1/index.html').read_bytes() == first
    assert (target / 'sample/trace.jsonl').read_bytes().startswith(previous)
    assert 'Changed text.' in (target / 'docs/sample/v2/index.html').read_text()


def test_existing_private_draft_cannot_change_after_review(target, monkeypatch):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    approval(monkeypatch, checksum)
    (target / "sample").mkdir()
    draft = target / "sample/post.md"
    draft.write_text("Unrelated private draft")
    with pytest.raises(ValueError):
        prepare(target, 45)
    assert draft.read_text() == "Unrelated private draft"


def test_approval_requires_an_independent_source(target, monkeypatch):
    from ledger.release import prepare
    from ledger import release
    _, _, checksum = preview(target)
    Path('approval.json').write_text(json.dumps({'digest': checksum}))
    monkeypatch.setattr(release, 'github', Mock(side_effect=AssertionError))
    with pytest.raises(ValueError):
        prepare(target, None)


def test_unrelated_published_page_is_preserved(target, monkeypatch):
    from ledger.release import prepare
    old = target / 'docs/earlier'
    old.mkdir(parents=True)
    (old / 'post.md').write_text('---\ntitle: Earlier\n---\nText')
    (old / 'trace.jsonl').write_text('{"ledger_trace":1,"post":"earlier"}\n'
                                     '{"type":"published","version":1,"at":"2025-02-01T12:00:00Z"}\n')
    (old / 'index.html').write_text('Original HTML')
    _, _, checksum = preview(target)
    approval(monkeypatch, checksum)
    prepare(target, 45)
    assert (old / 'index.html').read_text() == 'Original HTML'
    assert 'Earlier' in (target / 'docs/index.html').read_text()


def test_revision_private_marks_use_global_ids(target, monkeypatch):
    from ledger.release import prepare
    _, _, checksum = preview(target)
    approval(monkeypatch, checksum)
    prepare(target, 45)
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
    approval(monkeypatch, checksum)
    prepare(alias / target.name, 1)
    assert (target / "docs/sample/index.html").exists()
