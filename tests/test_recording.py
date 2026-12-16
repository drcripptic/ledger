"""A dedicated workspace and a real recorder with synthetic Claude Code events."""
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

CLI = str(Path(sys.executable).with_name('ledger'))


def run(*args, success=True):
    result = subprocess.run([CLI, *args], text=True, capture_output=True, timeout=10)
    assert (result.returncode == 0) == success, result
    assert 'Traceback' not in result.stderr
    return result.stdout if success else result.stderr


def turn(path, prompt, reply, *, tools=()):
    with path.open('a') as stream:
        for role, content in [('user', prompt), ('assistant', [
            {'type': 'text', 'text': reply}, *tools
        ])]:
            print(json.dumps(dict(type=role, sessionId=path.stem, cwd=str(Path.cwd()),
                                  timestamp='2026-01-01T00:00:00.000Z',
                                  message=dict(model='example', content=content,
                                               stop_reason='end_turn'))), file=stream)


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    folder = tmp_path / 'writing'
    folder.mkdir()
    monkeypatch.chdir(folder)
    from ledger.recording import transcript_path
    path = transcript_path(str(uuid4()))
    path.parent.mkdir(parents=True)
    turn(path, 'ledger start sample', 'Recording.')
    return path


def launch(path):
    assert run('start', 'sample', '--session', path.stem).strip() == 'Recording.'


def test_start_rejects_existing_checkout_or_draft(session):
    Path('notes.md').touch()
    assert 'empty' in run('start', 'sample', '--session', session.stem, success=False)
    Path('notes.md').unlink()
    Path('sample').mkdir()
    assert 'empty' in run('start', 'sample', '--session', session.stem, success=False)


def test_start_rejects_wrong_source(session):
    assert 'session' in run('start', 'sample', '--session', '../bad', success=False)
    turn(session, 'second prompt', 'reply')
    assert 'marker' in run('start', 'sample', '--session', session.stem, success=False)


def test_last_edit_and_exact_session(session):
    other = session.with_name(str(uuid4()) + '.jsonl')
    turn(other, 'ledger start sample', 'wrong')
    launch(session)
    assert 'empty' in run('start', 'sample', '--session', session.stem, success=False)
    turn(session, 'draft', 'draft response')
    post = Path('sample/post.md')
    post.write_text('first')
    post.write_text('final')
    assert 'marker' in run('end', success=False)
    turn(session, 'ledger end', 'Finished.')
    run('end')
    assert list(Path('.ledger/transcripts').iterdir()) == [Path('.ledger/transcripts') / session.name]
    assert (Path('.ledger/transcripts') / session.name).read_bytes() == session.read_bytes()
    snapshots = Path('sample/.ledger/snapshots.jsonl')
    assert json.loads(snapshots.read_text().splitlines()[-1])['text'] == 'final'
    run('end', success=False)
    assert not Path('.ledger/active').exists()


def test_dead_watcher(session):
    launch(session)
    import os
    import signal
    import time
    pid = int(Path('.ledger/active').read_text())
    os.kill(pid, signal.SIGKILL)
    turn(session, 'write', 'draft')
    Path('sample/post.md').write_text('draft')
    turn(session, 'ledger end', 'Finished.')
    for _ in range(100):
        from ledger.recording import running
        if not running():
            break
        time.sleep(.01)
    assert 'watcher' in run('end', success=False)
    assert not Path('.ledger/completed').exists()


def test_writer_supplies_markers_and_saves_draft(session, monkeypatch):
    from ledger import writer
    from ledger.recording import transcript_path
    prompts = []

    def assistant(session_id, prompt, *, new):
        prompts.append(prompt)
        assert new == (len(prompts) == 1)
        text = "Here is the draft.\n<draft>\nA sentence.\n</draft>" if prompt == "draft" else "OK"
        turn(transcript_path(session_id), prompt, text)
        return text

    monkeypatch.setattr(writer, 'ask', assistant)
    monkeypatch.setattr('builtins.input', lambda _: next(inputs))
    inputs = iter(['draft', 'ledger end'])
    writer.write('sample')
    assert prompts == ['ledger start sample', 'draft', 'ledger end']
    assert Path('sample/post.md').read_text() == 'A sentence.\n'
    assert Path('.ledger/completed').exists()


def test_refuse_unfinished_reply(session):
    from ledger.recording import validate_markers
    turn(session, 'a question', 'a draft')
    turn(session, 'ledger end', 'end')
    data = session.read_text().splitlines()
    last = json.loads(data[-1])
    last['message']['stop_reason'] = 'max_tokens'
    session.write_text('\n'.join(data[:-1] + [json.dumps(last)]) + '\n')
    with pytest.raises(ValueError, match="Incomplete"):
        validate_markers(session, 'sample')


def test_watch_never_reads_link_target(tmp_path):
    from ledger.watch import watch
    folder = tmp_path / 'q'
    folder.mkdir()
    (folder / 'post.md').symlink_to(__file__)
    with pytest.raises(ValueError, match='link'):
        watch('q', tmp_path, lambda: '', lambda _: pytest.fail(), lambda: False)


def test_write_command_shows_preview(session, monkeypatch, capsys):
    from ledger import cli, writer
    from ledger.recording import transcript_path

    def assistant(session_id, prompt, *, new):
        text = "<draft>\nA sentence.\n</draft>" if prompt == "draft" else "OK"
        turn(transcript_path(session_id), prompt, text)
        return text

    monkeypatch.setattr(writer, "ask", assistant)
    inputs = iter(["draft", "ledger end"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    monkeypatch.setattr(sys, "argv", ["ledger", "write", "sample"])
    cli.main()
    assert "Private preview:" in capsys.readouterr().out
    assert Path(".ledger/preview/docs/sample/index.html").is_file()
