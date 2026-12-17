"""Replay readability: one draft per stretch of writer saves, and the writer's prompt words marked.

- coalesce(step_list): neighbouring "writer" and "mixed" steps (no exchange, withheld or published
  step between them) become one step. Its runs are the change from the step before the stretch
  to the last save, with each word's author kept from the per-save steps. Its saves count says how
  many saves it holds. A stretch of one save is unchanged. Draft ids are numbered again from 1.
- prompt_words(runs, prompts, n=4): inside runs by "ai", every n or more words in a row that also
  appear in a row in one of the prompts become by "writer-prompt". Nothing else changes.
- The recorded trace is untouched: both are applied when the page is rendered.
"""
from ledger.site import Run, Step, coalesce, prompt_words, render, render_step, steps


def x(id, prompt="P"):
    return {"type": "exchange", "id": id, "at": "2026-11-11T09:00:00Z", "source": "s",
            "model": "m", "prompt": prompt, "reply": "R", "tools": []}


def snap(by, after, text, ai=None):
    r = {"type": "snapshot", "by": by, "after": after, "text": text}
    if ai is not None:
        r["ai"] = ai
    return r


def kinds(step_list):
    return [(s.kind, s.id, s.saves) for s in step_list]


def test_a_stretch_of_saves_is_one_draft():
    records = [x("x1"), snap("ai", "x1", "One two three."),
               snap("writer", "x1", "One two three four."),
               snap("writer", "x1", "One two three four five."),
               snap("mixed", "x1", "One three four five six.", ai=[]),
               x("x2"), snap("writer", "x2", "One three four five six seven.")]
    merged = coalesce(steps(records))
    assert kinds(merged) == [("exchange", "x1", 1), ("mixed", "edit-1", 3),
                             ("exchange", "x2", 1), ("writer", "edit-2", 1)]
    runs = merged[1].runs
    assert "".join(r.text for r in runs if r.state != "removed") == "One three four five six."
    assert [r.text.strip() for r in runs if r.state == "removed"] == ["two three."]
    added = [(r.text.strip(), r.by) for r in runs if r.state == "added"]
    assert added == [("three four five six.", "writer")]


def test_single_saves_and_exchanges_are_unchanged():
    records = [x("x1"), snap("writer", "x1", "A."), x("x2"), snap("writer", "x2", "A b.")]
    assert coalesce(steps(records)) == steps(records)


def test_ai_words_in_a_stretch_keep_their_author():
    records = [x("x1", "Write it"), snap("ai", "x1", "Alpha beta"),
               snap("mixed", "x1", "Alpha beta gamma delta epsilon zeta eta ours", ai=[[11, 39]]),
               snap("writer", "x1", "Alpha beta gamma delta epsilon zeta eta ours Mine")]
    merged = coalesce(steps(records))
    assert merged[1].saves == 2
    added = [(r.text.strip(), r.by) for r in merged[1].runs if r.state == "added"]
    assert added == [("gamma delta epsilon zeta eta", "ai"), ("ours Mine", "writer")]


def test_prompt_words_become_the_writers():
    runs = [Run("AI will help us create high quality original content today.", "ai", "kept")]
    out = prompt_words(runs, ["it can help us create high quality, priginal content"])
    assert [(r.text, r.by) for r in out] == [
        ("AI will ", "ai"), ("help us create high quality ", "writer-prompt"),
        ("original content today.", "ai")]


def test_fewer_than_four_words_stay_ai():
    runs = [Run("We help us create things.", "ai", "added")]
    assert prompt_words(runs, ["help us create"]) == runs


def test_writer_text_is_not_relabelled():
    runs = [Run("help us create high quality", "writer", "kept")]
    assert prompt_words(runs, ["help us create high quality"]) == runs


def test_page_marks_prompt_words_and_counts_saves():
    records = [x("x1", "ledger tracks the changes and the prompts"),
               snap("ai", "x1", "Ledger tracks the changes and the prompts as you write."),
               snap("writer", "x1", "Ledger tracks the changes and the prompts as you write. A"),
               snap("writer", "x1", "Ledger tracks the changes and the prompts as you write. A b.")]
    page = render("# T\n", records)
    row = page.split('<nav class="row">', 1)[1].split("</nav>", 1)[0]
    assert row.count('href="#edit-') == 1
    assert '<span class="writer-prompt"' in page
    assert "2 saves" in page
    assert "prompt" in page.split("<nav", 1)[0].lower()


def test_saves_note():
    step = Step("writer", "edit-1", "✎", None, [Run("A", "writer", "added")], saves=5)
    assert "5 saves" in render_step(step)


def test_an_ai_only_save_stays_its_own_draft():
    """The AI's first draft, written by a tool, isn't merged into the writer's edits after it."""
    text = "Alpha beta gamma delta epsilon"
    records = [x("x1"), snap("mixed", "x1", text, ai=[[0, len(text)]]),
               snap("writer", "x1", text + " mine"), snap("writer", "x1", text + " mine two")]
    merged = coalesce(steps(records))
    assert kinds(merged) == [("exchange", "x1", 1), ("mixed", "edit-1", 1), ("writer", "edit-2", 2)]
    assert [(r.text.strip(), r.by) for r in merged[2].runs if r.state == "added"] == [("mine two", "writer")]


def test_note_for_ai_draft_with_prompt_words():
    runs = [Run("Words from the prompt ", "writer-prompt", "added"), Run("and the AI.", "ai", "added")]
    note = render_step(Step("mixed", "edit-1", "✎", None, runs))
    assert "AI" in note and "prompt" in note and "Writer addition" not in note
