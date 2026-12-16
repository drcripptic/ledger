"""Acceptance tests for private rehearsal. No network or real publication."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_recording import run, turn


TEXT = "A window reflected the old apple tree."
POST = Path("sample/post.md")
BUNDLE = Path(".ledger/preview")
PAGE = BUNDLE / "docs/sample/index.html"


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state = Path('.ledger')
    folder = state / 'transcripts'
    folder.mkdir(parents=True)
    path = folder / (str(uuid4()) + '.jsonl')
    (state / 'session').write_text(json.dumps(dict(slug='sample', session=path.stem)))
    turn(path, 'ledger start sample', 'Recording.')
    turn(path, 'write a sentence', TEXT, tools=[
        dict(type='tool_use', name='Read', input={'file_path': str(POST)}, id='a')])
    turn(path, 'ledger private a-hidden-sentinel', 'a-hidden-sentinel')
    turn(path, 'ledger end', 'Finished.')
    rows = list(map(json.loads, path.read_text().splitlines()))
    rows.insert(4, dict(type="user", sessionId=path.stem, message={
        "content": [dict(type="tool_result", tool_use_id="a", content="draft")]}))
    for i, row in enumerate(rows):
        row['timestamp'] = f'2026-01-01T00:00:0{i}.000Z'
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    seal(path)
    (POST.parent / '.ledger').mkdir(parents=True)
    POST.write_text(TEXT + ' My ending.')
    copies = POST.parent / '.ledger/snapshots.jsonl'
    copies.write_text(json.dumps(dict(event='save', at='2026-01-01T00:00:03Z',
                                      text=POST.read_text())) + '\n')
    return path


def seal(path):
    Path('.ledger/completed').write_text(hashlib.sha256(path.read_bytes()).hexdigest())


def test_replay_is_private_and_complete(recorded):
    run('preview')
    page = PAGE.read_text()
    for word in ['Previous', 'Next', 'write a sentence', 'example', '2026-01-01',
                 'estimated', '1 exchange withheld', 'Published', '✎', '<details']:
        assert word in page
    assert not Path('docs').exists()
    assert not (POST.parent / 'trace.jsonl').exists()
    for f in BUNDLE.rglob('*'):
        if f.is_file():
            assert not any(x in f.read_text() for x in ('a-hidden-sentinel', '.ledger/', recorded.stem))
    records = list(map(json.loads, (BUNDLE / 'sample/trace.jsonl').read_text().splitlines()))
    last = [r for r in records if r.get('type') == 'snapshot'][-1]
    assert last['text'] == POST.read_text()
    assert last['ai']


@pytest.mark.parametrize('change', [
    'outside', 'secret', 'injection', 'ambiguous', 'private', 'missing', 'extra',
    'tamper', 'link', 'truncated', 'home', 'hidden-tool', 'unfinished', 'metadata',
])
def test_refuse_contaminated_or_incomplete_recording(recorded, change):
    rows = list(map(json.loads, recorded.read_text().splitlines()))
    tool = rows[3]['message']['content'][1]
    if change == 'outside':
        tool['input']['file_path'] = '../notes.md'
    if change == 'home':
        rows[2]['message']['content'] = '/home/someone/private'
    if change == 'ambiguous':
        tool['input'] = {}
    if change == 'secret':
        tool['input'] = {'file_path': str(POST), 'content': 'x'*4100 + 'sk-' + 'a'*30}
    if change == 'hidden-tool':
        tool['input']['file_path'] = '.ledger/session'
    if change == 'injection':
        rows[2]['isMeta'] = True
    if change == 'metadata':
        rows.insert(1, dict(type='attachment', sessionId=recorded.stem,
                            attachment=dict(type='session_context', context={'notes':'private'})))
    if change == 'unfinished':
        rows.pop()
    recorded.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    seal(recorded)
    if change == 'private':
        POST.write_text('---\nprivate: [x77]\n---\n'+TEXT)
    if change == 'missing':
        Path('.ledger/completed').unlink()
    if change == 'extra':
        (recorded.parent / 'second.jsonl').touch()
    if change == 'tamper':
        recorded.write_text(recorded.read_text().replace('a sentence', 'two sentences'))
    if change == 'link':
        POST.unlink()
        POST.symlink_to(recorded)
    if change == 'truncated':
        with recorded.open('a') as stream:
            stream.write('{')
        seal(recorded)
    run('preview', success=False)
    assert not BUNDLE.exists()
    assert not Path('docs').exists()


def test_new_recording_cannot_bypass_review_with_old_commands(recorded):
    for command in (('publish', 'sample'), ('site', '.'), ('import-claude-code', 'sample')):
        run(*command, success=False)
    assert not Path('docs').exists()
    assert not Path('sample/trace.jsonl').exists()


def test_unsafe_snapshot_cannot_hide_behind_a_private_gap(recorded):
    copies = POST.parent / '.ledger/snapshots.jsonl'
    with copies.open('a') as out:
        for text in ("/home/other/notes", POST.read_text()):
            print(json.dumps(dict(event="save", text=text, at="2026-01-01T00:00:06Z")), file=out)
    run("preview", success=False)


def test_ambiguous_private_mark_blocks_preview(recorded):
    text = "---\ntitle: Draft\n  private: [x77]\n---\nA new draft"
    POST.write_text(text)
    copies = POST.parent / '.ledger/snapshots.jsonl'
    copies.write_text(json.dumps(dict(event="save", text=text, at="2026-01-01T00:00:03Z"))+"\n")
    run("preview", success=False)


def test_sampled_drafts_have_readable_navigation(recorded):
    run("preview")
    page = PAGE.read_text()
    assert ">Draft 1</a>" in page
    assert "Blue" in page and "orange" in page


def test_replay_marks_do_not_confuse_ai_with_writer(recorded):
    run("preview")
    page = PAGE.read_text()
    assert "ins.ai { text-decoration:none;" in page
    assert ".post span.writer::before" in page
    assert "Writer addition" in page
    assert "Exchange 1" in page
