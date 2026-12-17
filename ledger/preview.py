"""Build a private, reviewable copy from exactly one finished recording."""
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from ledger.destination import destination
from ledger.publish import Refused, publish, scan
from ledger.site import build
from ledger.recording import DONE, STATE, validate_markers

CONFIG = Path(".ledger-release.json")

PREVIEW = STATE / "preview"
METADATA = {
    "session-owner", "queue-operation", "data-flow-records", "atis-latch",
    "api-request-shape", "api-request-blob", "api-request", "last-prompt",
    "cost-state", "mode",
}
ATTACHMENTS = {"environment", "model", "session_context", "date",
               "credential_org", "prompt_snapshot"}


def require(condition, message):
    if not condition:
        raise Refused(message)


def check_text(text):
    if scan([{"type": "input", "text": text}]) or re.search(
            r"(?i)(?:\.ledger/|\b(?:AGENTS|CLAUDE|CHARTER|STATUS)\.md\b|"
            r"<system-reminder>|<environment_context>|/Users/Shared/)", text):
        raise Refused("Unexpected private content. Review the recording privately.")


def inspect_session(data, post, chat_info=None):
    """Check original inputs before the importer shortens any tool data."""
    pending = set()
    lines = data.splitlines()
    if chat_info:
        require(len(lines) >= 4, "Incomplete chat")
    for index, line in enumerate(lines):
        row = json.loads(line)
        if chat_info:
            check_text(line.decode())
            require(row["sessionId"] == chat_info["session"] and
                    row["message"]["model"] == chat_info["chat"]["model"] and
                    row["type"] in ("user", "assistant"), "Unexpected chat record")
            if index in (0, len(lines) - 1):
                marker = "ledger end" if index else "ledger start " + chat_info["slug"]
                require(row["type"] == "user" and row["message"]["content"] == marker,
                        "Missing chat marker")
            elif row["type"] == "user":
                text = row["message"]["content"]
                require(isinstance(text, str) and text.split()[:2] not in
                        (["ledger", "start"], ["ledger", "end"]), "Unexpected chat prompt")
        kind = row["type"]
        require(not any(row.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary")),
                "Unrelated session context")
        if kind == "attachment":
            a = row["attachment"]
            require(a["type"] in ATTACHMENTS, "Unexpected attached context")
            if a["type"] == "session_context":
                require(set(a["context"]) <= {"userEmail"}, "Unexpected session context")
        elif kind in ("user", "assistant"):
            message = row["message"]
            content = message["content"]
            check_text(json.dumps(content, ensure_ascii=False))
            if isinstance(content, str):
                require(kind == "user" and not pending and
                        (row.get("origin") or {}).get("kind", "human") == "human",
                        "Unexpected prompt source or unfinished tool")
                continue
            for block in content:
                token = block["type"]
                if kind == "user":
                    require(token == "tool_result" and block["tool_use_id"] in pending,
                            "Unmatched tool result")
                    pending.remove(block["tool_use_id"])
                elif token == "tool_use":
                    args = block["input"]
                    if chat_info:
                        from ledger.chat_file import post_tool, RENAME
                        names = {v: k for k, v in RENAME.items()}
                        detail = {names.get(k, k): v for k, v in args.items() if k != "file_path"}
                        detail.update(type=block["name"].lower(), filePath=args["file_path"])
                        require(post_tool(detail, post) == (block["name"], args), "Invalid post tool")
                        continue
                    require(block["name"] == "Read" and args == {"file_path": str(post)}
                            and block["id"] not in pending, "Unexpected tool or file access")
                    pending.add(block["id"])
                else:
                    require(token in ("text", "thinking"), "Unexpected reply content")
        else:
            require(kind in METADATA, "Unrecognized session record")
    require(not pending, "Unfinished tool call")


def files(tree):
    require(not tree.is_symlink(), "Linked folder")
    for p in sorted(tree.rglob("*")):
        require(not p.is_symlink(), "Linked file in bundle")
        if not p.is_dir():
            require(p.is_file(), "Unexpected file in bundle")
            yield p


def digest(tree):
    entries = [(str(p.relative_to(tree)), hashlib.sha256(p.read_bytes()).hexdigest())
               for p in files(tree)]
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def recording():
    require(not STATE.is_symlink() and not DONE.is_symlink() and
            not (STATE / "session").is_symlink(), "Linked session state")
    info = json.loads((STATE / "session").read_text())
    slug = info["slug"]
    post = destination(slug)
    folder = STATE / "transcripts"
    path = folder / (info["session"] + ".jsonl")
    require(not folder.is_symlink() and
            list(folder.iterdir()) == [path], "Ambiguous session")
    if "chat" in info:
        require(not path.is_symlink(), "Linked chat history")
        data = path.read_bytes()
    else:
        data = validate_markers(path, slug)
    require(DONE.read_text() == hashlib.sha256(data).hexdigest(), "Recording changed")
    inspect_session(data, post, info if "chat" in info else None)
    snapshots = post.parent / ".ledger/snapshots.jsonl"
    require(not any(p.is_symlink() for p in (post.parent, post, snapshots.parent, snapshots)),
            "Linked recording")
    copies = [json.loads(line) for line in snapshots.read_text().splitlines()]
    require(copies and all(c.get("event") == "save" and set(c) == {"event", "at", "text"}
                           for c in copies), "Missing or unexpected draft history")
    require(copies[-1]["text"] == post.read_text(), "Post changed after recording")
    for copy in copies:
        check_text(copy["text"])
    marks = [line for line in post.read_text().splitlines()
             if re.match(r"""^\s*["']?private["']?\s*:""", line, re.I)]
    require(len(marks) <= 1 and all(line.startswith("private:") for line in marks),
            "Ambiguous private mark. Use one private: [x1] line.")
    return slug, path, post, snapshots


def source_digest(*paths):
    return [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]


def base_digest(repo, slug):
    empty = hashlib.sha256(b"[]").hexdigest()
    if repo is None:
        return [empty, None]
    private = repo / slug
    return [digest(repo / "docs"), digest(private) if private.exists() else None]


def append_revision(stage, slug, old):
    """Map fresh local IDs onto the end of the existing published trace."""
    trace = stage / slug / "trace.jsonl"
    previous = list(map(json.loads, old.splitlines()))
    version = previous[-1]["version"] + 1

    new = list(map(json.loads, trace.read_text().splitlines()))[1:]
    new[-1]["version"] = version
    trace.write_bytes(old + b"".join((json.dumps(r, ensure_ascii=False) + "\n").encode() for r in new))
    build(stage, stage / "docs")
    return version


def preview(repo=None):
    slug, transcript, post, snapshots = recording()
    source = source_digest(transcript, post, snapshots)
    info = json.loads((STATE / "session").read_text())
    provider = info.get("chat", {}).get("provider")
    origin = "paseo-" + provider if provider else "claude-code"
    if repo is None and CONFIG.exists():
        from ledger.publishing import sync, config
        sync(config()["repo"])
        repo = Path(config()["repo"])
    base = base_digest(repo, slug)
    old = None
    require(not PREVIEW.is_symlink(), "Linked preview")
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        stage = Path(tmp) / "candidate"
        draft = stage / slug
        draft.mkdir(parents=True)
        if repo is not None and (repo / "docs").exists():
            # Only already published posts participate in the existing index.
            docs = repo / "docs"
            list(files(docs))
            if (docs / slug).exists():
                old = (docs / slug / "trace.jsonl").read_bytes()
                require(old == (repo / slug / "trace.jsonl").read_bytes(),
                        "Published and private history differ")
            shutil.copytree(docs, stage / "docs")
            for item in docs.iterdir():
                if item.name != slug and item.is_dir() and (item / "trace.jsonl").exists():
                    destination(item.name)
                    existing = stage / item.name
                    existing.mkdir()
                    for name in ("post.md", "trace.jsonl"):
                        shutil.copyfile(item / name, existing / name)
        shutil.copyfile(post, draft / "post.md")
        (draft / ".ledger").mkdir()
        shutil.copyfile(snapshots, draft / ".ledger/snapshots.jsonl")
        if repo is not None and (repo / slug).exists():
            require(old is not None and (repo / slug / "post.md").read_bytes() ==
                    (repo / "docs" / slug / "post.md").read_bytes(),
                    "Existing private draft would be overwritten")
        if old:
            # Build the fresh span away from the previous immutable version pages.
            previous = map(json.loads, old.splitlines())
            offset = sum(1 if r.get("type") == "exchange" else len(r.get("ids", []))
                         for r in previous)
            publish(slug, stage, [transcript], out=Path(tmp) / "scratch", offset=offset, source=origin)
            version = append_revision(stage, slug, old)
        else:
            version = publish(slug, stage, [transcript], source=origin)
        shutil.rmtree(draft / ".ledger")
        for item in list(stage.iterdir()):
            if item.name not in ("docs", slug):
                # Only the index needs other posts. Preserve their served bytes exactly.
                public = stage / "docs" / item.name
                shutil.rmtree(public)
                shutil.copytree(repo / "docs" / item.name, public)
                shutil.rmtree(item)
        for candidate in files(stage):
            check_text(candidate.read_text())
        if PREVIEW.exists():
            shutil.rmtree(PREVIEW)
        stage.rename(PREVIEW)
    checksum = digest(PREVIEW)
    (STATE / "review.json").write_text(json.dumps(dict(digest=checksum, source=source, base=base)))
    return slug, version, checksum


def show(repo=None):
    slug, version, checksum = preview(repo)
    print("Private preview:", (PREVIEW / "docs" / slug / "index.html").resolve().as_uri())
    print(f"{slug} v{version} SHA-256 {checksum}")
