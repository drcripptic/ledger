"""One clean directory per writing session. No discovery by modification time."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from ledger.claude_code import exchanges
from ledger.destination import destination
from ledger.watch import watch

STATE = Path(".ledger")
ACTIVE = STATE / "active"
STOP = STATE / "stop"
DONE = STATE / "completed"


def transcript_path(session):
    if not session or str(UUID(session)) != session:
        raise ValueError("Invalid session identifier")
    project = re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd()))
    return Path.home() / ".claude/projects" / project / (session + ".jsonl")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check_folder():
    if (Path.cwd() == Path.home() or any(Path.cwd().iterdir())):
        raise ValueError("Start in an empty writing folder outside the checkout")
    if any((parent / ".git").exists() for parent in Path.cwd().parents):
        raise ValueError("Use a writing folder outside the checkout")


def running():
    try:
        with ACTIVE.open() as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    except FileNotFoundError:
        pass
    return False


def wait_for(predicate, child=None):
    deadline = time.monotonic() + 5
    while not predicate():
        if time.monotonic() > deadline or child and child.poll() is not None:
            raise ValueError("The watcher did not respond. Preserve this folder for recovery.")
        time.sleep(.025)


def worker():
    """Only the worker owns the lock. Never send a signal to a PID from disk."""
    slug = json.loads((STATE / "session").read_text())["slug"]
    with ACTIVE.open("x") as lock:
        lock.write(str(os.getpid()))
        lock.flush()
        fcntl.flock(lock, fcntl.LOCK_EX)
        closing = False

        def pause(seconds):
            nonlocal closing
            if closing:
                return
            until = time.monotonic() + seconds
            while time.monotonic() < until and not STOP.exists():
                time.sleep(.05)
            closing = STOP.exists()

        # A stop request wakes the poll early. One more read flushes the last edit.
        flushed = False

        def finished():
            nonlocal flushed
            if flushed:
                return True
            flushed = closing
            return False

        watch(slug, Path.cwd(), utc, pause, finished)
        (STATE / "flushed").touch(exist_ok=False)
    ACTIVE.unlink()


def validate_markers(path, slug, *, starting=False):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing session transcript")
    data = path.read_bytes()
    rows = [json.loads(line) for line in data.splitlines()]
    if not rows or not data.endswith(b"\n") or any(
        r.get("sessionId") != path.stem or r.get("cwd", str(Path.cwd())) != str(Path.cwd())
        for r in rows
    ):
        raise ValueError("Incomplete or mismatched session transcript")
    final = next((r for r in reversed(rows) if r["type"] in ("user", "assistant")), {})
    if final.get("type") != "assistant" or final["message"].get("stop_reason") != "end_turn":
        raise ValueError("Incomplete final reply")
    turns = exchanges(path)
    prompts = [turn["prompt"] for turn in turns]
    if not prompts or prompts[0] != "ledger start " + slug:
        raise ValueError("Missing start marker")
    if starting:
        if len(prompts) != 1:
            raise ValueError("Expected only the start marker")
    elif (len(prompts) < 3 or prompts[-1] != "ledger end" or
          any(p.split()[:2] in (["ledger", "start"], ["ledger", "end"]) for p in prompts[1:-1])):
        raise ValueError("Expected one complete span and an end marker")
    if any(not turn["reply"] or not turn["model"] for turn in turns):
        raise ValueError("Incomplete reply in session")
    if data != path.read_bytes():
        raise ValueError("Session changed during capture")
    return data


def start(slug, session):
    post = destination(slug)
    check_folder()
    try:
        path = transcript_path(session)
    except ValueError:
        raise ValueError("Supply the writing session UUID with --session") from None
    validate_markers(path, slug, starting=True)
    return start_worker(slug, session)


def start_worker(slug, session, **metadata):
    post = destination(slug)
    STATE.mkdir(mode=0o700)
    post.parent.mkdir(mode=0o700)
    (STATE / "session").write_text(json.dumps(dict(slug=slug, session=session, **metadata)))
    with (STATE / "watch.log").open("x") as log:
        child = subprocess.Popen([sys.executable, "-m", "ledger.recording"],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                 start_new_session=True)
    try:
        wait_for(running, child)
    except ValueError:
        STOP.touch()
        raise
    return child


def end():
    if not running():
        raise ValueError("No live watcher. Retain the original transcript and drafts for recovery.")
    info = json.loads((STATE / "session").read_text())
    post = destination(info["slug"])
    if post.is_symlink() or post.parent.is_symlink() or not post.is_file():
        raise ValueError("No regular post to finish")
    if "chat" in info:
        raise ValueError("Use /ledger-end in the original chat")
    source = transcript_path(info["session"])
    data = validate_markers(source, info["slug"])
    finish_worker(post)
    if source.read_bytes() != data:
        raise ValueError("Transcript changed while closing")
    store_transcript(source.name, data)


def finish_worker(post):
    STOP.touch(exist_ok=False)
    wait_for(lambda: not ACTIVE.exists())
    if not (STATE / "flushed").exists():
        raise ValueError("Incomplete recording. Preserve the original for recovery.")
    copies = post.parent / ".ledger/snapshots.jsonl"
    if json.loads(copies.read_text().splitlines()[-1])["text"] != post.read_text():
        raise ValueError("Final edit was not recorded")



def store_transcript(name, data):
    folder = STATE / "transcripts"
    folder.mkdir(mode=0o700)
    (folder / name).write_bytes(data)
    DONE.write_text(hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    worker()
