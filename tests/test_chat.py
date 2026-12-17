"""Drive an existing chat against a temporary Paseo timeline."""
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

from ledger import chat, recording
from ledger.preview import preview, PREVIEW


@pytest.fixture
def timeline(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    home = tmp_path / 'daemon'
    home.mkdir()
    monkeypatch.setenv("PASEO_HOME", str(home))
    folder = tmp_path / 'writing'
    folder.mkdir()
    monkeypatch.chdir(folder)
    agent = str(uuid4())
    monkeypatch.setenv("PASEO_AGENT_ID", agent)
    monkeypatch.setenv("PASEO_AGENT_CWD", str(folder))
    meta = home / "agents" / str(folder).strip("/").replace("/", "-")
    meta.mkdir(parents=True)
    (meta / (agent + ".json")).write_text(json.dumps(dict(
        id=agent, cwd=str(folder), provider="example", config={"model": "model-a"})))
    db = sqlite3.connect(home / 'paseo.db')
    db.executescript("""
        CREATE TABLE timeline_scopes(id, agent_id, subagent_id, epoch, min_seq, retirement_count);
        CREATE TABLE timeline_text(scope_id, seq_start, seq, text_json);
        CREATE TABLE timeline_rows(scope_id, seq_start, seq_end, item_type, retired_by, row);
    """)
    db.execute("INSERT INTO timeline_scopes VALUES(1,?,NULL,'first',0,0)", (agent,))
    db.execute("INSERT INTO timeline_scopes VALUES(2,'other',NULL,'other',0,0)")
    counter = 0

    def emit(kind, text="", scope=1, **fields):
        nonlocal counter
        counter += 1
        if kind == "assistant_message":
            for i, fragment in enumerate((text[:2], text[2:])):
                db.execute("INSERT INTO timeline_text VALUES(1,?,?,?)",
                           (counter, i, json.dumps(fragment)))
            text = ""
        row = dict(timestamp=f"2026-01-01T00:00:{counter:02d}.000Z",
                   provider="example", item=dict(type=kind, text=text, **fields))
        db.execute("INSERT INTO timeline_rows VALUES(?,?,?,?,NULL,?)",
                   (scope, counter, counter, kind, json.dumps(row)))
        db.commit()

    emit("user_message", "earlier-secret")
    emit("assistant_message", "earlier-secret")
    emit("user_message", "/ledger-start")
    try:
        yield emit
    finally:
        if recording.running():
            recording.STOP.touch()
            recording.wait_for(lambda: not recording.running())
        db.close()


def test_chat_stays_in_one_agent_and_preserves_hand_edit(timeline):
    chat.begin('example')
    timeline('assistant_message', 'Recording.')
    timeline('user_message', 'other-secret', scope=2)
    timeline('user_message', 'Draft a sentence.')
    post = Path('example/post.md')
    draft = 'Rain falls gently on the winter garden.'
    timeline('tool_call', name='Write', status='completed', callId='c',
             detail=dict(type='write', filePath=str(post.absolute()), content=draft))
    timeline('assistant_message', draft)
    post.write_text(draft)
    copies = post.parent / '.ledger/snapshots.jsonl'
    recording.wait_for(copies.exists)
    post.write_text(draft + ' My edit.')
    timeline('user_message', '/ledger-end')
    chat.finish()
    timeline('user_message', 'later-secret')
    preview()
    text = (PREVIEW / 'example/trace.jsonl').read_text()
    assert all(word not in text for word in ('secret', 'Recording.', str(Path.cwd())))
    rows = list(map(json.loads, text.splitlines()))
    assert rows[1]['source'] == 'paseo-example'
    assert rows[1]['model'] == 'model-a'
    assert rows[1]['reply'] == draft
    assert rows[1]['prompt'] == 'Draft a sentence.'
    assert rows[1]['tools'][0]['name'] == 'Write'
    assert [row['text'] for row in rows if row.get('type')=='snapshot'] == [draft, post.read_text()]
    assert not recording.running()


@pytest.mark.parametrize('case', ['wrong-agent', 'duplicate', 'incomplete', 'read', 'rewind', 'missing-end'])
def test_reject_mixed_history(timeline, case, monkeypatch):
    chat.begin('example')
    Path('example/post.md').write_text('Draft.')
    if case == 'duplicate':
        with pytest.raises(ValueError):
            chat.begin('example')
        return
    timeline('user_message', 'Draft')
    if case == 'wrong-agent':
        monkeypatch.setattr(chat, 'identity', lambda: (str(uuid4()), 'example', 'model-a'))
    if case == 'read':
        timeline('tool_call', name='Read', status='completed', callId='c',
                 detail=dict(type='read', filePath='../notes.md'))
    if case == 'rewind':
        with sqlite3.connect('../daemon/paseo.db') as db:
            db.execute('update timeline_scopes set retirement_count=1')
    if case != 'incomplete':
        timeline('assistant_message', 'Draft.')
    if case != 'missing-end':
        timeline('user_message', '/ledger-end')
    with pytest.raises(ValueError):
        chat.finish()
    assert not recording.DONE.exists()
    assert not PREVIEW.exists()


@pytest.mark.parametrize("text", ["/ledger-start", "$ledger-start",
                                  "[$ledger-start](/path/ledger-start/SKILL.md)"])
def test_explicit_marker(text):
    assert chat.marker(text, "start")
    assert not chat.marker(text, "end")
    assert not chat.marker(text + " some prose", "start")
    assert not chat.marker("ledger start", "start")


def test_empty_end_stops_watcher(timeline):
    chat.begin('example')
    timeline('user_message', '$ledger-end')
    with pytest.raises(ValueError, match="stopped"):
        chat.finish()
    assert not recording.running()
    assert not PREVIEW.exists()


def write_draft(timeline, draft='Rain falls gently on the winter garden.'):
    post = Path('example/post.md')
    timeline('tool_call', name='Write', status='completed', callId='w',
             detail=dict(type='write', filePath=str(post.absolute()), content=draft))
    timeline('assistant_message', draft)
    post.write_text(draft)
    recording.wait_for(lambda: (post.parent / '.ledger/snapshots.jsonl').exists())
    return post


def test_failed_read_of_missing_draft_is_kept(timeline):
    """An agent checking whether the draft exists yet is part of the history, not a refusal."""
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    timeline('tool_call', name='read_file', status='failed', callId='r', error='file does not exist',
             detail=dict(type='read', filePath=str(Path('example/post.md').absolute())))
    write_draft(timeline)
    # Some providers record a read without its content.
    timeline('tool_call', name='read_file', status='completed', callId='r2',
             detail=dict(type='read', filePath=str(Path('example/post.md').absolute())))
    timeline('user_message', '/ledger-end')
    chat.finish()
    assert recording.DONE.exists()
    preview()
    rows = [json.loads(r) for r in (PREVIEW / 'example/trace.jsonl').read_text().splitlines()]
    assert [t['name'] for t in rows[1]['tools']] == ['Read', 'Write', 'Read']


@pytest.mark.parametrize('case', ['other-file', 'failed-write', 'external'])
def test_other_failed_tools_still_refused(timeline, case):
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    path = '../notes.md' if case == 'other-file' else str(Path('example/post.md').absolute())
    detail = dict(type='read', filePath=path)
    if case == 'failed-write':
        detail = dict(type='write', filePath=path, content='x')
    timeline('tool_call', name='t', status='failed', callId='r', error='no', mcp=case == 'external',
             detail=detail)
    write_draft(timeline)
    timeline('user_message', '/ledger-end')
    with pytest.raises(ValueError):
        chat.finish()
    assert not recording.DONE.exists()


def test_second_end_finishes_a_stopped_recording(timeline, monkeypatch):
    """A refused /ledger-end leaves the watcher stopped; sending it again finishes the same span."""
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    post = write_draft(timeline)
    timeline('user_message', '/ledger-end')
    real = chat.normalize
    monkeypatch.setattr(chat, 'normalize', lambda *a: (_ for _ in ()).throw(ValueError('refused')))
    with pytest.raises(ValueError, match='refused'):
        chat.finish()
    assert not recording.running() and not recording.DONE.exists()
    # The agent's own attempt to finish, then the writer's retry.
    timeline('tool_call', name='read_file', status='completed', callId='s',
             detail=dict(type='read', filePath='/somewhere/ledger-end/SKILL.md'))
    timeline('tool_call', name='run_command', status='completed', callId='x',
             detail=dict(type='shell', command='ledger chat-end', exitCode=2, output='error'))
    timeline('assistant_message', 'It failed.')
    timeline('user_message', '/ledger-end')
    monkeypatch.setattr(chat, 'normalize', real)
    chat.finish()
    assert recording.DONE.exists()
    preview()
    text = (PREVIEW / 'example/trace.jsonl').read_text()
    assert 'SKILL.md' not in text and 'It failed.' not in text
    with pytest.raises(ValueError):
        chat.finish()


def test_second_end_refuses_an_edit_after_stopping(timeline, monkeypatch):
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    post = write_draft(timeline)
    timeline('user_message', '/ledger-end')
    monkeypatch.setattr(chat, 'normalize', lambda *a: (_ for _ in ()).throw(ValueError('refused')))
    with pytest.raises(ValueError):
        chat.finish()
    post.write_text('Changed after the recording stopped.')
    timeline('user_message', '/ledger-end')
    monkeypatch.undo()
    with pytest.raises(ValueError):
        chat.finish()
    assert not recording.DONE.exists()


@pytest.mark.parametrize('link', ['file://{}', '{}'])
def test_reply_link_to_draft_becomes_relative(timeline, link):
    """A reply linking the draft by its local path keeps its words; only the link target changes."""
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    post = write_draft(timeline)
    timeline('assistant_message', 'See [example/post.md](' + link.format(post.absolute()) + ').')
    timeline('user_message', '/ledger-end')
    chat.finish()
    preview()
    text = (PREVIEW / 'example/trace.jsonl').read_text()
    assert 'See [example/post.md](example/post.md).' in text
    assert str(Path.cwd()) not in text


def test_reply_with_other_local_path_still_refused(timeline):
    chat.begin('example')
    timeline('user_message', 'Draft a sentence.')
    post = write_draft(timeline)
    timeline('assistant_message', 'See file:///Users/someone/notes/other.md')
    timeline('user_message', '/ledger-end')
    with pytest.raises(ValueError):
        chat.finish()
    assert not recording.DONE.exists()
