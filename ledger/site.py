"""site.diff: diff by author."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import html
import json
import re
import shutil
from difflib import SequenceMatcher


@dataclass
class Run:
    """A run of text with an author and state."""
    text: str
    by: str
    state: str


def _tokenize(text: str) -> list[str]:
    """Split text into tokens: each word with its trailing whitespace, plus standalone whitespace."""
    return re.findall(r"^\s+|\S+\s*", text)


def _word(token: str) -> str:
    """Extract the word from a token (whitespace stripped)."""
    return token.strip()


def diff(before: list[Run], after_text: str, by: str) -> list[Run]:
    r"""Diff the before runs against after_text, returning new runs with authorship preserved.

    - Text is split into tokens with re.findall(r"^\s+|\S+\s*", text). Each word has trailing whitespace; standalone whitespace is its own token.
    - Tokens are compared by their word alone and aligned with difflib.SequenceMatcher.
    - Runs in `before` with state "removed" are dropped first.
    - equal: keep the by of matching old tokens, state "kept".
    - delete: keep their by, state "removed".
    - insert: new tokens with the given by, state "added".
    - replace: removed old tokens, then added new tokens.
    - Neighbouring tokens with the same by and state are joined.
    """
    after_tokens = _tokenize(after_text)
    after_words = [_word(t) for t in after_tokens]

    # Drop removed runs from before
    kept_runs = [r for r in before if r.state != "removed"]
    before_text = "".join(r.text for r in kept_runs)
    before_tokens = _tokenize(before_text)
    before_words = [_word(t) for t in before_tokens]

    # Map each character position to its run's by value
    char_to_by: list[str] = []
    for run in kept_runs:
        char_to_by.extend([run.by] * len(run.text))

    # Determine each token's by from the run holding its first character
    token_to_by: list[str] = []
    pos = 0
    for token in before_tokens:
        if pos < len(char_to_by):
            token_to_by.append(char_to_by[pos])
        pos += len(token)

    matcher = SequenceMatcher(None, before_words, after_words, autojunk=False)

    result: list[Run] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i1, i2):
                result.append(Run(after_tokens[k - i1 + j1], token_to_by[k], "kept"))
        elif tag == "delete":
            for k in range(i1, i2):
                result.append(Run(before_tokens[k], token_to_by[k], "removed"))
        elif tag == "insert":
            for k in range(j1, j2):
                result.append(Run(after_tokens[k], by, "added"))
        elif tag == "replace":
            for k in range(i1, i2):
                result.append(Run(before_tokens[k], token_to_by[k], "removed"))
            for k in range(j1, j2):
                result.append(Run(after_tokens[k], by, "added"))

    # Join neighbouring tokens with the same by and state
    if not result:
        return []

    joined: list[Run] = [result[0]]
    for run in result[1:]:
        prev = joined[-1]
        if run.by == prev.by and run.state == prev.state:
            joined[-1] = Run(prev.text + run.text, prev.by, prev.state)
        else:
            joined.append(run)

    return joined


@dataclass
class Step:
    """A step in the replay."""
    kind: str
    id: str
    label: str
    exchange: dict | None
    runs: list[Run]
    saves: int = 1


def _settle(runs: list[Run]) -> list[Run]:
    """Drop removed runs, set all state to kept, join neighbouring same-by runs."""
    kept = [r for r in runs if r.state != "removed"]
    settled: list[Run] = []
    for run in kept:
        run = Run(run.text, run.by, "kept")
        if settled and run.by == settled[-1].by:
            settled[-1] = Run(settled[-1].text + run.text, run.by, "kept")
        else:
            settled.append(run)
    return settled


def steps(records: list[dict]) -> list[Step]:
    """Turn trace records into replay steps."""
    result: list[Step] = []
    post: list[Run] = []
    edit_count = 0
    withheld_idx = 0
    withheld_count_val = 0
    in_withheld = False
    last_exchange: dict | None = None

    for record in records:
        if record["type"] == "exchange":
            if in_withheld:
                withheld_post = _settle(post)
                result.append(Step("withheld", f"withheld-{withheld_idx}",
                                  f"{withheld_count_val} withheld", None, withheld_post))
                in_withheld = False

            last_exchange = record
            settled = _settle(post)
            result.append(Step("exchange", record["id"], record["id"], record, settled))

        elif record["type"] == "snapshot":
            by = record["by"]
            text = record["text"]

            if in_withheld:
                if by == "ai":
                    post = diff(post, text, "ai")
                elif by == "writer":
                    post = diff(post, text, "writer")
                elif by == "mixed":
                    ai_ranges = record.get("ai") or []
                    post = _apply_mixed_diff(post, text, ai_ranges)

            else:
                if last_exchange is None and not in_withheld:
                    if by == "ai":
                        post = diff(post, text, "ai")
                    elif by == "writer":
                        edit_count += 1
                        new_post = diff(post, text, "writer")
                        result.append(Step("writer", f"edit-{edit_count}", "✎", None, new_post))
                        post = new_post
                    elif by == "mixed":
                        edit_count += 1
                        ai_ranges = record.get("ai") or []
                        new_post = _apply_mixed_diff(post, text, ai_ranges)
                        result.append(Step("mixed", f"edit-{edit_count}", "✎", None, new_post))
                        post = new_post

                elif last_exchange is not None:
                    if by == "ai":
                        post = diff(post, text, "ai")
                        for st in result:
                            if st.kind == "exchange" and st.exchange == last_exchange:
                                st.runs = list(post)
                                break
                    elif by == "writer":
                        edit_count += 1
                        new_post = diff(post, text, "writer")
                        result.append(Step("writer", f"edit-{edit_count}", "✎", None, new_post))
                        post = new_post
                    elif by == "mixed":
                        edit_count += 1
                        ai_ranges = record.get("ai") or []
                        new_post = _apply_mixed_diff(post, text, ai_ranges)
                        result.append(Step("mixed", f"edit-{edit_count}", "✎", None, new_post))
                        post = new_post

        elif record["type"] == "withheld":
            if in_withheld:
                withheld_post = _settle(post)
                result.append(Step("withheld", f"withheld-{withheld_idx}",
                                  f"{withheld_count_val} withheld", None, withheld_post))
            withheld_idx += 1
            withheld_count_val = record["count"]
            in_withheld = True

        elif record["type"] == "published":
            if in_withheld:
                withheld_post = _settle(post)
                result.append(Step("withheld", f"withheld-{withheld_idx}",
                                  f"{withheld_count_val} withheld", None, withheld_post))
                in_withheld = False

            settled = _settle(post)
            version = record["version"]
            result.append(Step("published", f"v{version}", f"Published v{version}", None, settled))

    if in_withheld:
        withheld_post = _settle(post)
        result.append(Step("withheld", f"withheld-{withheld_idx}",
                         f"{withheld_count_val} withheld", None, withheld_post))

    return result


def _token_authors(runs: list[Run]) -> tuple[list[str], list[str]]:
    """Tokens of the runs' text, each with the author of its first character."""
    text = "".join(r.text for r in runs)
    chars: list[str] = []
    for run in runs:
        chars.extend([run.by] * len(run.text))
    tokens = _tokenize(text)
    authors, pos = [], 0
    for token in tokens:
        authors.append(chars[pos])
        pos += len(token)
    return tokens, authors


def _join(result: list[Run]) -> list[Run]:
    joined: list[Run] = []
    for run in result:
        if joined and run.by == joined[-1].by and run.state == joined[-1].state:
            joined[-1] = Run(joined[-1].text + run.text, run.by, run.state)
        else:
            joined.append(run)
    return joined


def _between(before: list[Run], after: list[Run]) -> list[Run]:
    """The change from one settled post to another, keeping each word's author from both."""
    old, old_by = _token_authors(before)
    new, new_by = _token_authors(after)
    matcher = SequenceMatcher(None, [_word(t) for t in old], [_word(t) for t in new], autojunk=False)
    result: list[Run] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            result += [Run(new[k], new_by[k], "kept") for k in range(j1, j2)]
            continue
        result += [Run(old[k], old_by[k], "removed") for k in range(i1, i2)]
        result += [Run(new[k], new_by[k], "added") for k in range(j1, j2)]
    return _join(result)


def coalesce(step_list: list[Step]) -> list[Step]:
    """Show each stretch of writer and mixed saves between two other steps as one draft."""
    result: list[Step] = []
    stretch: list[Step] = []
    drafts = 0

    def close():
        nonlocal drafts
        if not stretch:
            return
        drafts += 1
        last = stretch[-1]
        if len(stretch) == 1:
            result.append(Step(last.kind, f"edit-{drafts}", last.label, None, last.runs, last.saves))
        else:
            base = _settle(result[-1].runs) if result else []
            kind = "mixed" if any(s.kind == "mixed" for s in stretch) else "writer"
            result.append(Step(kind, f"edit-{drafts}", "✎", None, _between(base, _settle(last.runs)),
                               sum(s.saves for s in stretch)))
        stretch.clear()

    for step in step_list:
        added = {r.by for r in step.runs if r.state == "added" and r.text.strip()}
        if step.kind in ("writer", "mixed") and added != {"ai"}:
            stretch.append(step)
        else:
            # Any other step, or a save whose new text is all AI, stands on its own.
            close()
            if step.kind in ("writer", "mixed"):
                stretch.append(step)
                close()
            else:
                result.append(step)
    close()
    return result


def _prompt_word(token: str) -> str:
    return re.sub(r"\W", "", token.lower())


def prompt_words(runs: list[Run], prompts: list[str], n: int = 4) -> list[Run]:
    """Mark AI text that repeats n or more words in a row from the writer's prompts."""
    grams = set()
    for prompt in prompts:
        words = [w for w in map(_prompt_word, prompt.split()) if w]
        grams.update(tuple(words[i:i + n]) for i in range(len(words) - n + 1))
    if not grams:
        return runs
    result: list[Run] = []
    for run in runs:
        if run.by != "ai":
            result.append(run)
            continue
        tokens = _tokenize(run.text)
        words = [_prompt_word(t) for t in tokens]
        marked = [False] * len(tokens)
        for i in range(len(tokens) - n + 1):
            if all(words[i:i + n]) and tuple(words[i:i + n]) in grams:
                marked[i:i + n] = [True] * n
        result += [Run(t, "writer-prompt" if m else "ai", run.state) for t, m in zip(tokens, marked)]
    return _join(result)


def _apply_mixed_diff(before: list[Run], text: str, ai_ranges: list[list[int]]) -> list[Run]:
    """Apply a mixed diff, splitting added text by ai ranges.

    ai_ranges are [start, end) character offsets into `text` (the after text).
    Added text inside an ai range has by "ai", outside has by "writer".
    """
    before_text = "".join(r.text for r in before if r.state != "removed")
    base_runs = diff(before, text, "writer")

    result: list[Run] = []
    text_pos = 0

    def is_ai(pos: int) -> bool:
        """Check if a position in `text` falls within an ai range."""
        for start, end in ai_ranges:
            if start <= pos < end:
                return True
        return False

    def next_ai_start_after(pos: int) -> float:
        """Find the next ai range start after pos, or inf if none."""
        next_start = float('inf')
        for start, _ in ai_ranges:
            if start > pos:
                next_start = min(next_start, start)
        return next_start

    def end_of_ai_range(pos: int) -> int:
        """Find the end of an ai range that contains pos."""
        for start, end in ai_ranges:
            if start <= pos < end:
                return end
        return 0

    for run in base_runs:
        if run.state == "removed":
            result.append(run)
        elif run.state == "kept":
            result.append(Run(run.text, run.by, "kept"))
            text_pos += len(run.text)
        elif run.state == "added":
            remaining = run.text
            run_text_pos = 0

            while remaining:
                abs_pos = text_pos + run_text_pos
                if is_ai(abs_pos):
                    ai_end = end_of_ai_range(abs_pos)
                    chunk_len = min(ai_end - abs_pos, len(remaining))
                    result.append(Run(remaining[:chunk_len], "ai", "added"))
                    remaining = remaining[chunk_len:]
                    run_text_pos += chunk_len
                else:
                    next_start = next_ai_start_after(abs_pos)
                    if next_start == float('inf'):
                        result.append(Run(remaining, "writer", "added"))
                        break
                    else:
                        end_of_this_run_abs = text_pos + len(run.text)
                        chunk_len = min(int(next_start - abs_pos), len(remaining))
                        result.append(Run(remaining[:chunk_len], "writer", "added"))
                        remaining = remaining[chunk_len:]
                        run_text_pos += chunk_len

            text_pos += len(run.text)

    if not result:
        return []

    joined: list[Run] = [result[0]]
    for run in result[1:]:
        if run.by == joined[-1].by and run.state == joined[-1].state:
            joined[-1] = Run(joined[-1].text + run.text, run.by, run.state)
        else:
            joined.append(run)

    return joined


def _parse_title(md: str) -> str:
    """Extract title from front matter, or 'Untitled' if not present."""
    lines = md.split("\n")
    if not lines[0].strip() == "---":
        return "Untitled"
    i = 1
    while i < len(lines) and lines[i].strip() != "---":
        line = lines[i]
        if line.lower().startswith("title:"):
            value = line[len("title:"):]
            value = value.strip()
            if (value.startswith('"') and value.endswith('"')) or \
               (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            return value
        i += 1
    return "Untitled"


def _get_front_matter(text: str) -> str:
    """Return the front matter block including trailing newlines, or empty string."""
    lines = text.split("\n")
    if not lines[0].strip() == "---":
        return ""
    i = 1
    while i < len(lines) and lines[i].strip() != "---":
        i += 1
    if i >= len(lines):
        return ""
    # Front matter is lines[0..i] plus the newlines between them.
    # If there are blank lines after line i, include those too (with their newlines).
    end = i + 1  # Start from the line after closing ---
    while end < len(lines) and lines[end].strip() == "":
        end += 1  # Include all blank lines after closing ---
    # Reconstruct: lines[0..end-1] joined with \n, plus trailing \n if original had content after
    fm_lines = lines[:end]
    result = "\n".join(fm_lines) + "\n"
    return result

def _strip_front_matter(text: str) -> str:
    """Remove front matter block from text if present."""
    fm = _get_front_matter(text)
    if not fm:
        return text
    lines = text.split("\n")
    i = 1
    while i < len(lines) and lines[i].strip() != "---":
        i += 1
    if i >= len(lines):
        return text
    i += 1
    while i < len(lines) and lines[i].strip() == "":
        i += 1
    return "\n".join(lines[i:]) if i < len(lines) else ""


def render(post_md: str, records: list[dict]) -> str:
    """Render a post as a complete HTML page."""
    title = _parse_title(post_md)

    styles = """<style>
.step { display: none; }
.step:target, .step:last-of-type { display: block; }
.step:target ~ .step:last-of-type { display: none; }
.ai { color: blue; }
.writer { color: orange; text-decoration: underline; }
del { text-decoration: line-through; }
del.earlier { opacity: 0.5; }
ins.earlier.ai { opacity: 0.7; }
ins.earlier.writer { opacity: 0.7; }
.row { margin-bottom: 1em; }
.move { margin-top: 1em; }
body { color:#202a30; background:#f9f8f4; max-width:1120px; padding:4vw; margin:auto; font:17px/1.55 system-ui,sans-serif; }
h1 { font: bold clamp(2rem,5vw,3.5rem)/1.1 Georgia,serif; margin:.6em 0; }
body>p, time, .model { color:#53616b; font-size:.92rem; }
.row, .move { display:flex; gap:.45em; flex-wrap:wrap; padding:.8em 0; clear:both; }
a { color:#234fa5; background:white; border:1px solid #d5dadd; border-radius:6px; text-decoration:none; padding:.35em .8em; }
a:hover, a:focus { background:#e5edff; }
.step { scroll-margin-top:10em; }
.step>div { box-sizing:border-box; padding:1.5em; overflow-wrap:anywhere; }
.step>.exchange { background:#edf0ef; border-radius:10px; }
.post { white-space:pre-wrap; font:1.28rem/1.65 Georgia,serif; }
.prompt { font-weight:600; margin:1em 0; }
.reply, .prompt, pre { white-space:pre-wrap; }
details { margin-top:1em; }
summary { cursor:pointer; }
.ai { color:#184fbd; }
.writer { color:#a74405; }
.post span.writer::before { content:"✎ "; }
ins.ai { text-decoration:none; background:#deebff; }
ins.writer { background:#ffe8d3; }
.writer-prompt { color:#a74405; text-decoration:underline dotted; }
ins.writer-prompt { background:#fff1e3; }
.post:empty::before { content:"No saved draft yet. Choose Next to see the first draft."; color:#53616b; }
.step:not(.exchange)>.exchange { background:transparent; color:#53616b; }
body>p { font-size:1rem; max-width:74ch; }
.model::before { content:"Model · "; }
.prompt::before { content:"Prompt"; display:block; font-weight:400; color:#53616b; }
.reply::before { content:"Reply"; display:block; font-weight:600; }
@media (min-width:760px) {
  .step>.exchange { float:left; width:44%; }
  .post { margin-left:46%; }
}
</style>"""

    recs = records[1:] if records and "ledger_trace" in records[0] else records
    stripped = []
    for r in recs:
        if r.get("type") == "snapshot":
            r = dict(r)
            fm = _get_front_matter(r["text"])
            if fm:
                r["text"] = _strip_front_matter(r["text"])
                # Adjust AI ranges for removed front matter
                if "ai" in r:
                    fm_len = len(fm)
                    adjusted = []
                    for start, end in r["ai"]:
                        # Drop ranges entirely within the front matter
                        if end <= fm_len:
                            continue
                        # Shift range past the front matter
                        new_start = max(start, fm_len) - fm_len
                        new_end = end - fm_len
                        if new_end > 0:
                            adjusted.append([new_start, new_end])
                    r["ai"] = adjusted
        stripped.append(r)
    step_list = coalesce(steps(stripped))
    prompts: list[str] = []
    for step in step_list:
        if step.kind == "exchange":
            prompts.append(step.exchange["prompt"])
        step.runs = prompt_words(step.runs, prompts)
    quoted = any(r.by == "writer-prompt" for step in step_list for r in step.runs)

    # Count published records and get the last one's date
    published_records = [r for r in recs if r.get("type") == "published"]
    revised_note = ""
    if len(published_records) > 1:
        revision_count = len(published_records) - 1
        time_word = "time" if revision_count == 1 else "times"
        last_pub = published_records[-1]
        at = last_pub.get("at", "")
        date_part = at[:10]
        day, month_num, year = int(date_part[8:10]), int(date_part[5:7]), date_part[:4]
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        formatted_date = f"{day} {months[month_num - 1]} {year}"
        revised_note = f'<p class="revised">Revised {revision_count} {time_word}, last on {formatted_date}.</p>'

    sampled = any(step.kind == "mixed" for step in step_list)
    nav_links = []
    for step in step_list:
        label_esc = html.escape(step.label)
        if step.kind == "mixed":
            label_esc = "Draft " + step.id.removeprefix("edit-")
        if sampled and step.kind == "exchange":
            label_esc = "Exchange " + html.escape(step.id.removeprefix("x"))
        nav_links.append(f'<a href="#{step.id}">{label_esc}</a>')
    nav_row = '<nav class="row">' + " ".join(nav_links) + '</nav>'

    section_lines = []
    for i, step in enumerate(step_list):
        prev_link = f'<a href="#{step_list[i - 1].id}">Previous</a>' if i > 0 else ""
        next_link = f'<a href="#{step_list[i + 1].id}">Next</a>' if i < len(step_list) - 1 else ""
        move_nav_parts = [p for p in [prev_link, next_link] if p]
        move_nav = ' '.join(move_nav_parts)

        step_html = render_step(step)
        step_html = step_html.replace("</section>", f'<nav class="move">{move_nav}</nav>\n</section>')
        section_lines.append(step_html)

    sections = "\n".join(section_lines)
    if sampled:
        active = ", ".join(
            f'body:has(#{step.id}:target) .row a[href="#{step.id}"]'
            for step in step_list if step.id.replace("-", "").isalnum()
        )
        styles = styles.replace("</style>", active + ', body:not(:has(:target)) .row a:last-child '
                                '{ color:white; background:#234fa5; }\n</style>')

    escaped_title = html.escape(title)

    header_after = "" if not revised_note else revised_note + "\n"

    if any(r.get("by") == "mixed" for r in recs):
        header_after += ('<p>Authorship is estimated. Blue marks AI text and orange underlining marks writer edits. '
                         'Matches of six or more words count as AI text. '
                         'Short or repeated phrases can be misattributed.</p>')
    if quoted:
        header_after += ('<p>Orange text with a dotted underline is AI text that repeats four or more words '
                         'in a row from the writer&#x27;s prompts.</p>')
    page = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escaped_title}</title>
{styles}
</head>
<body>
<h1>{escaped_title}</h1>
{header_after}{nav_row}
<main>
{sections}
</main>
</body>
</html>'''

    return page


def render_step(step: Step) -> str:
    """Render a step as HTML."""
    esc = lambda t: html.escape(t, quote=True)

    lines = []
    lines.append(f'<section id="{esc(step.id)}" class="step {esc(step.kind)}">')
    lines.append('<div class="exchange">')

    if step.kind == "exchange":
        exchange = step.exchange
        if exchange["model"] is not None:
            lines.append(f'<div class="model">{esc(exchange["model"])}</div>')
        if exchange.get("at"):
            lines.append(f'<time>{esc(exchange["at"])}</time>')
        lines.append(f'<div class="prompt">{esc(exchange["prompt"])}</div>')
        lines.append(f'<div class="reply">{esc(exchange["reply"])}</div>')

        for tool in exchange.get("tools") or []:
            summary = esc(tool["summary"])
            detail = esc(tool["detail"])
            lines.append(f'<details class="tool"><summary>{summary}</summary><pre>{detail}</pre></details>')
    else:
        if step.kind == "writer":
            text = "The writer&#x27;s own editing."
        elif step.kind == "mixed":
            added = {run.by for run in step.runs if run.state == "added" and run.text.strip()}
            if added == {"ai"}:
                text = "This draft adds text matching the AI reply."
            elif added and added <= {"ai", "writer-prompt"}:
                text = "This draft adds AI text. Dotted orange marks words it took from the writer&#x27;s prompts."
            elif added == {"writer"}:
                text = "Writer addition. The new words did not match the AI reply."
            elif added:
                text = "Writer additions and text matching the AI reply appear together."
            else:
                text = "Saved draft."
        elif step.kind == "withheld":
            n = int(step.label.split()[0])
            suffix = "exchange" if n == 1 else "exchanges"
            text = f"{n} {suffix} withheld by the writer."
        elif step.kind == "published":
            text = step.label + "."
        else:
            text = ""
        if step.kind in ("writer", "mixed") and step.saves > 1:
            text += f" {step.saves} saves shown together."
        lines.append(f'<p class="note">{text}</p>')

    lines.append("</div>")

    post_runs = []
    for run in step.runs:
        by = esc(run.by)
        text = esc(run.text)
        if run.state == "kept":
            post_runs.append(f'<span class="{by}">{text}</span>')
        elif run.state == "added":
            if run.by == "writer":
                post_runs.append(f'<ins class="{by}"><span class="mark">✎</span>{text}</ins>')
            else:
                post_runs.append(f'<ins class="{by}">{text}</ins>')
        elif run.state == "removed":
            post_runs.append(f'<del class="{by}">{text}</del>')

    lines.append('<div class="post">' + "".join(post_runs) + '</div>')
    lines.append('</section>')

    return "\n".join(lines)


def attribute(before_text: str, after_text: str, corpus: str) -> list[list[int]]:
    r"""Return character ranges of added text that repeat at least 6 words from corpus.

    - Tokens are re.findall(r"^\s+|\S+\s*", text). Added tokens are those marked "added" by diff.
    - A token's words are re.findall(r"\w+", token.lower()). Corpus words likewise, from corpus.
    - A stretch is a run of added tokens next to each other in after_text. Within a stretch, every
      6 words in a row (across its tokens) that also appear 6 in a row in the corpus mark the tokens
      from the one holding the first of the 6 words to the one holding the last.
    - A range is the span of marked tokens next to each other (whole tokens, with their whitespace).
    - An added token is marked too when 6 words in a row of after_text holding it (kept words
      included) appear 6 in a row in the corpus and it holds a word new to the text: a small AI
      edit inside existing text. A change of punctuation or case alone is never marked this way.
    """
    # Tokenize after_text and identify which tokens are added via diff
    after_tokens = _tokenize(after_text)

    # Build a map from character position to token index in after_text
    pos_to_token: list[int] = []
    pos = 0
    for i, token in enumerate(after_tokens):
        for _ in range(len(token)):
            pos_to_token.append(i)
        pos += len(token)

    # Use diff to find added text spans
    added_runs = diff([Run(before_text, "writer", "kept")], after_text, "ai")

    # Build list of added runs with their positions in after_text
    # Only count position for non-removed runs since removed text is not in after_text
    pos_in_after = 0
    added_runs_with_pos: list[tuple[int, str]] = []  # (start_pos_in_after, text)
    
    for run in added_runs:
        if run.state == "added":
            added_runs_with_pos.append((pos_in_after, run.text))
            pos_in_after += len(run.text)
        elif run.state == "kept":
            pos_in_after += len(run.text)
        # removed runs don't contribute to after_text positions

    # Build list of consecutive added tokens in order from the added runs
    added_with_pos: list[tuple[int, str]] = []
    for start_pos, run_text in added_runs_with_pos:
        # Tokenize the run text and compute token positions within it
        run_tokens = _tokenize(run_text)
        pos_in_run = 0
        for token in run_tokens:
            added_with_pos.append((start_pos + pos_in_run, token))
            pos_in_run += len(token)

    if not added_with_pos:
        return []

    # Extract all words from corpus (lowercase only)
    corpus_words = re.findall(r"\w+", corpus.lower())

    # Build a set of all 6-word sequences in corpus
    corpus_sequences = set()
    for i in range(len(corpus_words) - 5):
        seq = tuple(corpus_words[i:i+6])
        corpus_sequences.add(seq)

    # Group added tokens into stretches (runs of added text separated by non-added)
    stretches: list[list[tuple[int, str]]] = []
    current_stretch: list[tuple[int, str]] = []

    for start, token in added_with_pos:
        if not current_stretch or start == current_stretch[-1][0] + len(current_stretch[-1][1]):
            # This token is adjacent to the previous one
            current_stretch.append((start, token))
        else:
            # Gap - save current stretch and start a new one
            if current_stretch:
                stretches.append(current_stretch)
            current_stretch = [(start, token)]

    if current_stretch:
        stretches.append(current_stretch)

    # For each stretch, find which tokens contain matching 6-word sequences
    marked_ranges: list[list[int]] = []

    for stretch in stretches:
        # Extract all words from this stretch (lowercase), tracking which token each word comes from
        stretch_words: list[tuple[str, int]] = []  # (word, token_idx)
        for i, (start, token) in enumerate(stretch):
            words = re.findall(r"\w+", token.lower())
            for w in words:
                stretch_words.append((w, i))

        # Find 6-word sequences that match corpus
        matched_tokens: set[int] = set()
        for i in range(len(stretch_words) - 5):
            seq = tuple(stretch_words[j][0] for j in range(i, i+6))
            if seq in corpus_sequences:
                # Mark tokens from first to last word of this match
                first_token_idx = stretch_words[i][1]
                last_token_idx = stretch_words[i+5][1]
                for t in range(first_token_idx, last_token_idx + 1):
                    matched_tokens.add(t)

        if not matched_tokens:
            continue

        # Group consecutive matched tokens into ranges
        sorted_matched = sorted(matched_tokens)
        current_range_tokens: list[int] = []

        for idx, i in enumerate(sorted_matched):
            if not current_range_tokens or i == current_range_tokens[-1] + 1:
                # Consecutive token - add to current range
                current_range_tokens.append(i)
            else:
                # Gap - output current range and start new one
                if current_range_tokens:
                    start_pos = stretch[current_range_tokens[0]][0]
                    end_pos = stretch[current_range_tokens[-1]][0] + len(stretch[current_range_tokens[-1]][1])
                    marked_ranges.append([start_pos, end_pos])
                current_range_tokens = [i]

        # Output final range
        if current_range_tokens:
            start_pos = stretch[current_range_tokens[0]][0]
            end_pos = stretch[current_range_tokens[-1]][0] + len(stretch[current_range_tokens[-1]][1])
            marked_ranges.append([start_pos, end_pos])

    # A small AI edit inside existing text (a typo fix, a new word) adds fewer than 6 words in a
    # row. Such an added token is the AI's too when a 6-word run of after_text holding it, kept
    # words included, appears 6 in a row in the corpus: the AI wrote that run.
    added_starts = {start for start, _ in added_with_pos}
    spans, pos = [], 0
    for token in _tokenize(after_text):
        spans.append((pos, token))
        pos += len(token)
    words = [(w, i) for i, (_, token) in enumerate(spans) for w in re.findall(r"\w+", token.lower())]
    # Only a token holding a new word counts: matching ignores punctuation and case, so it can't
    # say who changed only those.
    old_words = re.findall(r"\w+", before_text.lower())
    new_words = SequenceMatcher(None, old_words, [w for w, _ in words], autojunk=False)
    fresh = {words[j][1] for tag, _, _, j1, j2 in new_words.get_opcodes()
             if tag in ("insert", "replace") for j in range(j1, j2)}
    extra: set[int] = set()
    for i in range(len(words) - 5):
        if tuple(w for w, _ in words[i:i + 6]) in corpus_sequences:
            extra.update(t for t in range(words[i][1], words[i + 5][1] + 1)
                         if spans[t][0] in added_starts and t in fresh)
    if not extra:
        return marked_ranges
    ranges = marked_ranges + [[spans[t][0], spans[t][0] + len(spans[t][1])] for t in sorted(extra)]
    merged: list[list[int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def build(posts: Path, out: Path) -> list[str]:
    """Build the published site from a posts folder into out.

    Returns the slugs it wrote, in index order (newest first by last published record's "at", then by slug).

    - A post is a folder <posts>/<slug> holding trace.jsonl. Folders starting with "." are skipped.
    - A post is published if its trace has a record with type "published"; others are skipped.
    - For each published post: <out>/<slug>/index.html, <out>/<slug>/post.md (if exists), <out>/<slug>/trace.jsonl
    - Creates <out>/index.html listing published posts newest first
    - Creates <out>/.nojekyll (empty)
    - Nothing from .ledger/ is copied. Nothing else is written outside out.
    """
    posts = Path(posts)
    out = Path(out)

    # Create output directory if needed
    out.mkdir(parents=True, exist_ok=True)

    # Collect published posts with their last published record's "at" for sorting
    published_posts: list[tuple[str, str]] = []  # (slug, last_published_at)

    if not posts.exists():
        slugs = []
    else:
        for entry in posts.iterdir():
            if not entry.is_dir():
                continue
            slug = entry.name
            if slug.startswith("."):
                continue

            trace_path = entry / "trace.jsonl"
            if not trace_path.exists():
                continue

            # Read trace records
            records = []
            with open(trace_path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        records.append(json.loads(line))

            # Check if published and find last published record's "at"
            last_published_at = None
            has_published = False
            for r in records:
                if r.get("type") == "published":
                    has_published = True
                    at = r.get("at", "")
                    if last_published_at is None or at > last_published_at:
                        last_published_at = at

            if not has_published:
                continue

            published_posts.append((slug, last_published_at))

        # Proper sort: newest first by "at", then alphabetically by slug for ties
        sorted_posts = []
        grouped = {}
        for slug, at in published_posts:
            if at not in grouped:
                grouped[at] = []
            grouped[at].append(slug)
        
        # Sort groups by at descending
        for at in sorted(grouped.keys(), reverse=True):
            # Within each group, sort slugs alphabetically (ascending)
            for slug in sorted(grouped[at]):
                sorted_posts.append((slug, at))
        
        published_posts = sorted_posts

    slugs = [p[0] for p in published_posts]

    # Build each published post
    for slug in slugs:
        post_dir = posts / slug
        out_slug = out / slug
        out_slug.mkdir(parents=True, exist_ok=True)

        trace_path = post_dir / "trace.jsonl"
        records = []
        with open(trace_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    records.append(json.loads(line))

        # Copy trace.jsonl byte-for-byte
        shutil.copy2(trace_path, out_slug / "trace.jsonl")

        # Copy post.md if it exists (byte-for-byte)
        post_md_path = post_dir / "post.md"
        if post_md_path.exists():
            shutil.copy2(post_md_path, out_slug / "post.md")

        # Find all published records and their version numbers
        published_records = [r for r in records if r.get("type") == "published"]
        
        # Generate index.html for each version, never overwriting an existing one
        for pub_record in published_records:
            version = pub_record["version"]
            version_records = []
            for r in records:
                version_records.append(r)
                if r.get("type") == "published" and r.get("version") == version:
                    break
            
            v_dir = out_slug / f"v{version}"
            v_dir.mkdir(parents=True, exist_ok=True)
            
            # Don't rewrite existing version files
            index_path = v_dir / "index.html"
            if not index_path.exists():
                post_md_text = ""
                if post_md_path.exists():
                    with open(post_md_path, "rb") as f:
                        post_md_bytes = f.read()
                    post_md_text = post_md_bytes.decode("utf-8")
                
                html_content = render(post_md_text, version_records)
                index_path.write_text(html_content)

        # Generate main index.html (latest version's content)
        if published_records:
            latest_version = max(pr.get("version", 0) for pr in published_records)
            post_md_text = ""
            if post_md_path.exists():
                with open(post_md_path, "rb") as f:
                    post_md_bytes = f.read()
                post_md_text = post_md_bytes.decode("utf-8")

            # Find records up to and including the latest publish
            version_records = []
            for r in records:
                version_records.append(r)
                if r.get("type") == "published" and r.get("version") == latest_version:
                    break
            
            html_content = render(post_md_text, version_records)
            (out_slug / "index.html").write_text(html_content)

    # Write .nojekyll
    (out / ".nojekyll").write_text("")

    # Build homepage using index()
    slugs = index(out)

    return slugs or []


def _format_model(model: str) -> str:
    """Format model name: split on hyphens, capitalize each word; short words (3 letters or fewer) in capitals."""
    parts = model.split("-")
    return " ".join(p.upper() if p.isalpha() and len(p) <= 3 else p.capitalize() for p in parts)


def _read_site_name(docs: Path) -> str:
    """Read site name from docs/site.json or default to 'Posts'."""
    site_json = docs / "site.json"
    if not site_json.exists():
        return "Posts"
    try:
        data = json.loads(site_json.read_text())
        return data.get("title", "Posts")
    except Exception:
        return "Posts"


def _parse_excerpt(text: str, max_len: int = 280) -> str:
    """Extract first paragraph as plain text, cut at a word to max_len with ellipsis."""
    # Get body after front matter
    body = _strip_front_matter(text)
    
    # Split into paragraphs and get the first non-empty one
    paragraphs = body.split("\n\n")
    first_para = ""
    for para in paragraphs:
        stripped = para.strip()
        if stripped:
            first_para = stripped
            break
    
    if not first_para:
        return ""
    
    # Convert markdown links [t](u) to just t
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", first_para)
    
    # Remove *, _ and backticks
    text = re.sub(r"[*`_]", "", text)
    
    # Collapse whitespace
    text = " ".join(text.split())
    
    if len(text) <= max_len:
        return text
    
    # Cut at last space at or before max_len
    cut_at = max_len
    while cut_at > 0 and text[cut_at - 1] != " ":
        cut_at -= 1
    
    if cut_at == 0:
        cut_at = max_len
    
    return text[:cut_at].rstrip() + "…"


def index(docs: Path) -> list[str]:
    """Write docs/index.html from already-published posts and return slugs in order."""
    docs = Path(docs)
    
    site_name = _read_site_name(docs)
    escaped_site_name = html.escape(site_name)
    
    ABOUT = "Every post shows how it was written: each prompt, each AI reply, and which words came from whom."
    
    # Collect published posts
    published_posts: list[tuple[str, str, list[dict]]] = []  # (slug, last_published_at, records)
    
    if docs.exists():
        for entry in docs.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            
            slug = entry.name
            trace_path = entry / "trace.jsonl"
            if not trace_path.exists():
                continue
            
            records = []
            with open(trace_path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        records.append(json.loads(line))
            
            # Check if published and find last published record's "at"
            last_published_at = None
            has_published = False
            for r in records:
                if r.get("type") == "published":
                    has_published = True
                    at = r.get("at", "")
                    if last_published_at is None or at > last_published_at:
                        last_published_at = at
            
            if not has_published:
                continue
            
            published_posts.append((slug, last_published_at, records))
    
    # Sort: newest first by "at", then alphabetically by slug for ties
    sorted_posts = []
    grouped = {}
    for slug, at, records in published_posts:
        if at not in grouped:
            grouped[at] = []
        grouped[at].append((slug, records))
    
    for at in sorted(grouped.keys(), reverse=True):
        for slug, records in sorted(grouped[at]):
            sorted_posts.append((slug, at, records))
    
    slugs = [p[0] for p in sorted_posts]
    
    # Build card HTML for each post
    card_htmls = []
    for slug, last_at, records in sorted_posts:
        post_md_path = docs / slug / "post.md"
        post_md_text = ""
        if post_md_path.exists():
            with open(post_md_path, "rb") as f:
                post_md_bytes = f.read()
            post_md_text = post_md_bytes.decode("utf-8")
        
        title = _parse_title(post_md_text)
        escaped_title = html.escape(title)
        
        # Find published records
        published_records = [r for r in records if r.get("type") == "published"]
        exchange_records = [r for r in records if r.get("type") == "exchange"]
        
        # First published date (for time element)
        first_pub = sorted(published_records, key=lambda x: x.get("at", ""))[0]
        first_at = first_pub.get("at", "")[:10]
        day = int(first_at[8:10]) if len(first_at) >= 10 else 1
        month_num = int(first_at[5:7]) if len(first_at) >= 7 else 1
        year = first_at[:4] if len(first_at) >= 4 else ""
        months = ["January", "February", "March", "April", "May", "June",
                  "July", "August", "September", "October", "November", "December"]
        month_name = months[month_num - 1] if 1 <= month_num <= 12 else ""
        date_str = f"{day} {month_name} {year}"
        
        # Count exchanges up to the latest published record (by position in trace, not timestamp)
        # Find the index of the last published record
        last_pub_idx = None
        for i, r in enumerate(records):
            if r.get("type") == "published":
                last_pub_idx = i
        
        # Count exchanges that appear before the last published record
        exchange_count = sum(1 for r in records[:last_pub_idx] if r.get("type") == "exchange")
        exchanges_up_to_latest = [r for r in records[:last_pub_idx] if r.get("type") == "exchange"]
        exchange_str = f"{exchange_count} prompt" + ("s" if exchange_count != 1 else "")
        
        # Get distinct models in order of use (up to latest published)
        seen_models = []
        for e in exchanges_up_to_latest:
            model = e.get("model")
            if model and model not in seen_models:
                seen_models.append(model)
        
        # Format models (escape each formatted model)
        formatted_models = [html.escape(_format_model(m)) for m in seen_models]
        models_str = ""
        if formatted_models:
            if len(formatted_models) == 1:
                models_str = f"to {formatted_models[0]}"
            elif len(formatted_models) == 2:
                models_str = f"to {formatted_models[0]} and {formatted_models[1]}"
            else:
                models_str = "to " + ", ".join(formatted_models[:-1]) + f" and {formatted_models[-1]}"
        
        # Latest version
        latest_version = max(pr.get("version", 0) for pr in published_records)
        # A revised post says when it was last updated; a first version needs no number.
        version_str = ""
        if latest_version > 1:
            last_at = max(pr.get("at", "") for pr in published_records)[:10]
            try:
                y, m, d = last_at.split("-")
                version_str = f" · updated {int(d)} {months[int(m) - 1]} {y}"
            except (ValueError, IndexError):
                version_str = ""
        
        # Excerpt
        excerpt = _parse_excerpt(post_md_text)
        escaped_excerpt = html.escape(excerpt)
        
        card_htmls.append(f'''<article class="card">
<h2><a href="{slug}/">{escaped_title}</a></h2>
<p class="meta"><time datetime="{first_at}">{date_str}</time> · {exchange_str}{f" {models_str}" if models_str else ""}{version_str}</p>
<p class="excerpt">{escaped_excerpt}</p>
<a href="{slug}/">Read it and see how it was written</a>
</article>''')
    
    cards_html = "\n".join(card_htmls)
    
    styles = '''<style>
body { background:#f9f8f4; color:#202a30; font:17px/1.55 system-ui,sans-serif; margin:0; padding:4vw; }
header, main { max-width:760px; margin:0 auto; }
header { padding:1.5em 0 1em; }
h1 { font:bold clamp(2.4rem,6vw,3.6rem)/1.1 Georgia,serif; margin:0 0 .3em; }
.about { color:#53616b; font-size:1.05rem; max-width:60ch; margin:0; }
.card { background:white; border:1px solid #d5dadd; border-radius:10px; padding:1.4em 1.6em; margin:1.4em 0; }
.card h2 { font:bold 1.7rem/1.2 Georgia,serif; margin:0 0 .3em; }
.card h2 a { color:#202a30; text-decoration:none; }
.card h2 a:hover, .card h2 a:focus { color:#234fa5; }
.meta { color:#53616b; font-size:.92rem; margin:0 0 .8em; }
.excerpt { font:1.12rem/1.65 Georgia,serif; margin:0 0 1em; }
.card > a { display:inline-block; color:#234fa5; background:white; border:1px solid #d5dadd; border-radius:6px; text-decoration:none; padding:.35em .8em; }
.card > a:hover, .card > a:focus { background:#e5edff; }
</style>'''
    
    index_html = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escaped_site_name}</title>
{styles}
</head>
<body>
<header><h1>{escaped_site_name}</h1><p class="about">{ABOUT}</p></header>
<main>
{cards_html}
</main>
</body>
</html>'''
    
    (docs / "index.html").write_text(index_html)
    
    return slugs
