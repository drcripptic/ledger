"""Interactive writing in a private working directory."""
import json
import re
import subprocess
import uuid

from ledger.destination import destination
from ledger.recording import STOP, check_folder, end, running, start, wait_for

INSTRUCTIONS = """You are a writing partner. On ledger start reply only Recording.
On ledger end reply only Finished. Otherwise discuss the post with the writer.
When asked to draft or revise, always show the complete current Markdown post
inside a single pair of <draft> and </draft> tags on separate lines. Include
YAML front matter with a title. Never invent an author or publication date.
The launcher saves that text. Do not include a draft when discussing only.
A prompt beginning ledger private is a private exchange. Do not quote it later."""


def ask(session_id, prompt, *, new):
    """Only the transcript adapter depends on this provider."""
    command = [
        "claude", "--restricted", "--strict-mcp-config", "--tools", "",
        "--system-prompt", INSTRUCTIONS, "--session-id" if new else "--resume",
        session_id, "--print", "--", prompt,
    ]
    result = subprocess.run(command, text=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, timeout=180)
    if result.returncode or not result.stdout.strip():
        raise ValueError("Writing session failed. Keep the original for recovery.")
    return result.stdout.strip()


def caught_up(post):
    copies = post.parent / ".ledger/snapshots.jsonl"
    if not copies.exists():
        return False
    try:
        return json.loads(copies.read_text().splitlines()[-1])["text"] == post.read_text()
    except (IndexError, json.JSONDecodeError):
        return False


def write(slug):
    post = destination(slug)
    check_folder()
    session_id = str(uuid.uuid4())
    ask(session_id, "ledger start " + slug, new=True)
    child = start(slug, session_id)
    try:
        print("Recording. Type ledger end when finished.")
        while True:
            prompt = input("You › ").strip()
            if not prompt:
                continue
            if not running():
                raise ValueError("Watcher stopped. Preserve this folder for recovery.")
            if prompt == "ledger end":
                if not post.is_file():
                    print("No draft yet. Ask for a draft before ending.")
                    continue
                ask(session_id, prompt, new=False)
                end()
                print("Saved privately.")
                return
            if prompt.split()[:2] in (["ledger", "start"], ["ledger", "end"]):
                print("One session per post. Type ledger end to finish.")
                continue
            if post.exists():
                wait_for(lambda: caught_up(post), child)
            reply = ask(session_id, prompt, new=False)
            print(reply)
            drafts = re.findall(r"^<draft>\s*\n(.*?)^</draft>\s*$", reply, re.M | re.S)
            if len(drafts) == 1 and drafts[0].strip():
                temp = post.with_suffix(".tmp")
                temp.write_text(drafts[0])
                temp.replace(post)
                print("Draft saved.")
            elif "<draft>" in reply:
                print("Draft not saved. Ask for one complete draft.")
    finally:
        if child.poll() is None:
            STOP.touch()
        child.wait(timeout=5)
