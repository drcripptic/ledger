"""CLI for ledger - replay of exchanges."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time

from ledger.snapshot import hook as snapshot_hook
from ledger.importer import import_claude_code
from ledger.site import build, index
from ledger.watch import watch
from pathlib import Path


def cmd_snapshot(args):
    """Handle snapshot prompt/stop hooks."""
    try:
        event = args.event
        payload_str = sys.stdin.read()

        if not payload_str.strip():
            sys.stdout.write("")
            return

        try:
            payload = json.loads(payload_str)
        except json.JSONDecodeError:
            sys.stdout.write("")
            return

        root = os.environ.get("CLAUDE_PROJECT_DIR")
        if not root:
            root = payload.get("cwd", ".")

        result = snapshot_hook(event, payload, Path(root))
        sys.stdout.write(result)

    except Exception:
        pass


def cmd_start(args):
    from ledger.recording import start
    if not args.slug:
        raise ValueError("start requires a slug")
    start(args.slug, args.session)
    print("Recording.")


def cmd_end(args):
    from ledger.recording import end
    end()
    print("Saved privately.")


def cmd_private(args):
    raise ValueError("Use ledger private at the start of the prompt in your writing chat")


def cmd_import_claude_code(args):
    """Import Claude Code transcripts for a post."""
    if not args.slug:
        print("Error: import-claude-code requires a slug argument", file=sys.stderr)
        sys.exit(1)
    try:
        count = import_claude_code(args.slug, args.transcripts, args.root)
        print(f"Added {count} exchanges")
        sys.exit(0)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_publish(args):
    """Publish one post: import, scan, record the version, build the site."""
    from ledger.publish import publish
    try:
        version = publish(args.slug, ".", args.transcripts, args.out)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"Published {args.slug} v{version}.")


def cmd_site(args):
    """Build the site from a posts folder."""
    try:
        build(args.posts, args.out)
        sys.exit(0)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_watch(args):
    """Watch post.md for changes."""
    if not args.slug:
        print("Error: watch requires a slug argument", file=sys.stderr)
        sys.exit(1)

    root = os.getcwd()
    
    def now():
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    stopped = {"value": False}
    
    def stop():
        return stopped["value"]

    def handler(sig, frame):
        stopped["value"] = True

    signal.signal(signal.SIGINT, handler)
    watch(args.slug, root, now, time.sleep, stop)
    sys.exit(0)


def main():
    parser = argparse.ArgumentParser(
        prog="ledger",
        description="CLI for ledger - replay of exchanges"
    )
    
    subparsers = parser.add_subparsers(dest="command", metavar="command")
    
    from ledger.release import prepare
    release = subparsers.add_parser("prepare", help="Copy an approved preview to a private PR branch")
    release.add_argument("--repo", type=Path, required=True)
    release.set_defaults(func=lambda args: prepare(args.repo))

    from ledger.publishing import release as publish_release
    publish_cmd = subparsers.add_parser("release", help="Publish the reviewed preview")
    publish_cmd.set_defaults(func=lambda args: publish_release())

    from ledger.preview import show
    review = subparsers.add_parser("preview", help="Build a private Replay from a finished session")
    review.add_argument("--repo", type=Path, help="Private repository with existing published posts")
    review.set_defaults(func=lambda args: show(args.repo))

    from ledger import chat
    begin = subparsers.add_parser("chat-start", help="Record the current chat")
    begin.add_argument("slug")
    begin.set_defaults(func=lambda args: chat.begin(args.slug))
    finish = subparsers.add_parser("chat-end", help="End the current recording and preview")
    finish.add_argument("--repo", type=Path)

    def end_and_preview(args):
        chat.finish()
        show(args.repo)

    finish.set_defaults(func=end_and_preview)

    from ledger.writer import write
    writer = subparsers.add_parser("write", help="Start a new private writing chat")
    writer.add_argument("slug")
    writer.add_argument("--repo", type=Path, help="Include the existing public index in preview")

    def write_and_preview(args):
        write(args.slug)
        show(args.repo)

    writer.set_defaults(func=write_and_preview)

    # start subcommand
    start_parser = subparsers.add_parser("start", help="Start recording for a post")
    start_parser.add_argument("slug", nargs="?", default="", help="Post slug")
    start_parser.add_argument("--session", help="Writing session UUID")
    start_parser.set_defaults(func=cmd_start)
    
    # end subcommand
    end_parser = subparsers.add_parser("end", help="End recording")
    end_parser.set_defaults(func=cmd_end)
    
    # private subcommand
    private_parser = subparsers.add_parser("private", help="Mark as private")
    private_parser.set_defaults(func=cmd_private)

    # import-claude-code subcommand
    import_parser = subparsers.add_parser("import-claude-code", help="Import Claude Code transcripts for a post")
    import_parser.add_argument("slug", nargs="?", default="", help="Post slug")
    import_parser.add_argument("transcripts", nargs="*", default=[], help="Transcript paths")
    import_parser.add_argument("--root", default=".", help="Root directory")
    import_parser.set_defaults(func=cmd_import_claude_code)

    # site subcommand
    site_parser = subparsers.add_parser("site", help="Build the site from a posts folder")
    site_parser.add_argument("posts", default="posts", nargs="?", help="Posts folder")
    site_parser.add_argument("--out", default="docs", help="Output directory")
    site_parser.set_defaults(func=cmd_site)

    # publish subcommand
    publish_parser = subparsers.add_parser("publish", help="Publish one post")
    publish_parser.add_argument("slug", help="Post slug")
    publish_parser.add_argument("transcripts", nargs="*", default=[], help="Transcript paths")
    publish_parser.add_argument("--out", default="docs", help="Output directory")
    publish_parser.set_defaults(func=cmd_publish)

    # snapshot subcommand (for hooks)
    snapshot_parser = subparsers.add_parser("snapshot", help="Handle snapshot hooks")
    snapshot_parser.add_argument("event", help="Hook event type")
    snapshot_parser.set_defaults(func=cmd_snapshot)

    # watch subcommand
    watch_parser = subparsers.add_parser("watch", help="Watch post.md for changes")
    watch_parser.add_argument("slug", nargs="?", default="", help="Post slug")
    watch_parser.set_defaults(func=cmd_watch)

    # index subcommand
    def cmd_index(args):
        """Rewrite the homepage."""
        try:
            index(args.repo / "docs")
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

    index_parser = subparsers.add_parser("index", help="Rewrite the homepage")
    index_parser.add_argument("--repo", type=Path, required=True, help="Repository with docs/")
    index_parser.set_defaults(func=cmd_index)

    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        return
    
    if args.command in {"publish", "site", "import-claude-code"}:
        root = Path(getattr(args, "root", getattr(args, "posts", ".")))
        if any((p / ".ledger/session").exists() for p in (Path.cwd(), root)):
            parser.error("Use preview in a dedicated writing session")
    try:
        args.func(args)
    except (EOFError, KeyboardInterrupt):
        parser.error("Interrupted. Retain this folder and transcript for recovery.")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
