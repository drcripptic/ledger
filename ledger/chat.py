"""Record a bounded portion of the current Paseo agent's timeline, read-only."""
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import UUID

from ledger import recording
from ledger.destination import destination
from ledger.preview import require, check_text


def identity():
    agent = os.environ.get("PASEO_AGENT_ID", "")
    require(agent and str(UUID(agent)) == agent, "Run the command in a Paseo chat")
    require(os.environ.get("PASEO_AGENT_CWD") == str(Path.cwd()), "Wrong writing workspace")
    home = Path(os.environ.get("PASEO_HOME") or Path.home() / ".paseo")
    key = str(Path.cwd()).strip("/").replace("/", "-")
    info = json.loads((home / "agents" / key / (agent + ".json")).read_text())
    model = (info.get("runtimeInfo") or {}).get("model") or info["config"].get("model")
    require(info["id"] == agent and info["cwd"] == str(Path.cwd()) and
            info["provider"] and model, "Cannot identify this chat and model")
    return agent, info["provider"], model


def marker(text, action):
    name = "ledger-" + action
    return text.strip() in ("/" + name, "$" + name) or bool(
        re.fullmatch(r"\[\$" + name + r"\]\([^\n]+/ledger-" + action + r"/SKILL.md\)", text.strip()))


def timeline(agent, action, previous=None):
    # The CLI log strips event times. Keep the schema dependency in this adapter.
    home = Path(os.environ.get("PASEO_HOME") or Path.home() / ".paseo")
    uri = (home / "paseo.db").resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
            db.execute("BEGIN")
            scope = db.execute(
                "SELECT id,epoch,min_seq,retirement_count FROM timeline_scopes "
                "WHERE agent_id=? AND subagent_id IS NULL", (agent,)).fetchone()
            require(scope, "Missing chat history")
            sid, epoch, first, retired = scope
            last = db.execute(
                "SELECT seq_start,row FROM timeline_rows WHERE scope_id=? AND retired_by IS NULL "
                "AND item_type='user_message' ORDER BY seq_start DESC LIMIT 1", (sid,)).fetchone()
            require(last, "Run the command from the chat composer")
            seq, raw = last
            text = json.loads(raw)["item"]["text"].strip()
            require(marker(text, action), f"Expected /ledger-{action} in this chat")
            if previous is None:
                return {"epoch": epoch, "retired": retired, "seq": seq}
            require(previous["epoch"] == epoch and previous["retired"] == retired
                    and first <= previous["seq"] < seq, "Chat history was replaced or truncated")
            rows = []
            for start, raw in db.execute(
                "SELECT seq_start,row FROM timeline_rows WHERE scope_id=? AND retired_by IS NULL "
                "AND seq_start>=? AND seq_start<=? ORDER BY seq_start",
                (sid, previous["seq"], seq)):
                row = json.loads(raw)
                item = row["item"]
                if rows and item["type"] == "user_message" and marker(item.get("text", ""), action):
                    # The span ends at the first end marker; a retry after a refusal adds nothing.
                    rows.append(row)
                    break
                if item["type"] == "assistant_message" and not item.get("text"):
                    item["text"] = "".join(json.loads(part) for (part,) in db.execute(
                        "SELECT text_json FROM timeline_text WHERE scope_id=? AND seq_start=? "
                        "ORDER BY seq", (sid, start)))
                rows.append(row)
            return rows
    except sqlite3.Error:
        raise ValueError("Cannot read the timestamped timeline for this chat") from None


def begin(slug):
    post = destination(slug)
    agent, provider, model = identity()
    require(not recording.STATE.exists() and not post.parent.exists() and
            not post.parent.is_symlink(), "This folder already holds a recording or draft")
    require(Path.cwd() != Path.home() and
            not any((p / ".git").exists() for p in Path.cwd().parents),
            "Use a dedicated writing workspace outside the checkout")
    allowed = {".agents", ".claude", ".codex", ".opencode", "AGENTS.md", "CLAUDE.md"}
    require(all(p.name in allowed for p in Path.cwd().iterdir()), "Use a dedicated writing workspace")
    chat = timeline(agent, "start")
    chat.update(provider=provider, model=model)
    recording.start_worker(slug, agent, chat=chat)
    print(f"Recording. Draft: {post}")


def normalize(rows, info):
    """Translate the two control prompts and the intervening turns into import records."""
    from ledger.chat_file import post_tool

    slug = info["slug"]
    model = info["chat"]["model"]
    events = []

    def add(role, content):
        events.append(dict(type=role, timestamp=at, sessionId=info["session"],
                           message=dict(content=content, model=model)))

    require(len(rows) >= 4, "No completed writing exchange")
    inside = False
    answered = False
    for i, row in enumerate(rows):
        at = row["timestamp"]
        require(at.endswith("Z") and datetime.fromisoformat(at[:-1]), "Missing UTC time")
        require(row["provider"] == info["chat"]["provider"], "Agent provider changed")
        for metric in row.get("turnMetrics") or []:
            if metric.get("label") == "Model":
                require(metric["value"] == model, "Model changed during recording")
        item = row["item"]
        kind = item["type"]
        if i == 0 or i == len(rows) - 1:
            require(kind == "user_message" and marker(item["text"], "start" if i == 0 else "end"),
                    "Missing chat marker")
            add("user", "ledger start " + slug if i == 0 else "ledger end")
        elif kind == "user_message":
            text = item["text"]
            require(text.strip() and not item.get("attachments") and not item.get("images") and
                    not any(marker(text, command) for command in ("start", "end")) and
                    not re.match(r"^(?:[/\$]ledger-|/?ledger )(?:start|end)\b", text.strip()),
                    "Unsupported attachment or overlapping marker")
            require(not inside or answered, "Incomplete writing turn")
            check_text(text)
            inside, answered = True, False
            add("user", text)
        elif not inside or kind == "reasoning":
            # The start command's own invocation and acknowledgement precede the writing.
            continue
        elif kind == "assistant_message":
            # A reply may link the draft by its local path: point the link at the post instead.
            # The words are unchanged; any other local path is still refused below.
            local = str(destination(slug).absolute())
            item["text"] = item["text"].replace("file://" + local, str(destination(slug)))
            item["text"] = item["text"].replace(local, str(destination(slug)))
            check_text(item["text"])
            add("assistant", [dict(type="text", text=item["text"])])
            answered |= bool(item["text"].strip())
        elif kind == "tool_call":
            # An agent may check for the draft before writing it: a failed read of the draft only.
            missing = (item["status"] == "failed" and (item.get("detail") or {}).get("type") == "read")
            require((item["status"] == "completed" and not item.get("error") or missing)
                    and not item.get("mcp"), "Incomplete or external tool")
            name, args = post_tool(item["detail"], destination(slug))
            check_text(json.dumps(args, ensure_ascii=False))
            add("assistant", [dict(type="tool_use", name=name, input=args, id=item["callId"])])
        else:
            raise ValueError("Unsupported chat event. The private recording has been retained.")
    require(inside and answered, "No completed writing exchange")
    return b"".join((json.dumps(e, ensure_ascii=False) + "\n").encode() for e in events)


def stopped_after_refusal():
    """A refused /ledger-end has already stopped and flushed the watcher, and stored nothing."""
    return (not recording.running() and recording.STOP.exists() and
            (recording.STATE / "flushed").exists() and not recording.DONE.exists())


def finish():
    retry = stopped_after_refusal()
    require(retry or recording.running(), "No live watcher in this workspace")
    info = json.loads((recording.STATE / "session").read_text())
    agent, provider, model = identity()
    chat = info.get("chat", {})
    require(agent == info["session"] and (provider, model) == (chat.get("provider"), chat.get("model")),
            "Finish in the same agent and model")
    post = destination(info["slug"])
    rows = timeline(agent, "end", chat)
    if retry:
        require(post.is_file() and not post.is_symlink() and not post.parent.is_symlink(),
                "No draft has been saved yet")
        copies = post.parent / ".ledger/snapshots.jsonl"
        require(json.loads(copies.read_text().splitlines()[-1])["text"] == post.read_text(),
                "Final edit was not recorded")
        recording.store_transcript(agent + ".jsonl", normalize(rows, info))
        return
    if not post.is_file():
        recording.STOP.touch(exist_ok=False)
        recording.wait_for(lambda: not recording.running())
        raise ValueError("Recording stopped without a saved draft")
    require(post.is_file() and not post.is_symlink() and not post.parent.is_symlink(),
            "No draft has been saved yet")
    recording.finish_worker(post)
    data = normalize(rows, info)
    recording.store_transcript(agent + ".jsonl", data)
