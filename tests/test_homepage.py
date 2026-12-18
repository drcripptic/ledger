"""The site's homepage: a header with the site's name and what the site is, then one card per
published post, newest first, in the post pages' style.

ledger.site.index(docs) writes docs/index.html from what is already published in docs/:
each docs/<slug>/ holding trace.jsonl with a "published" record, and its post.md. build() ends by
calling it, so a preview and a release write the same homepage. The site's name is
docs/site.json {"title": ...}; without it the site is "Posts".

A card: the post's title linked to <slug>/; a line with the date it was first published
("17 December 2026", in a <time datetime="2026-12-17">), its prompts ("4 prompts", "1 prompt")
to the models used ("to Gemini 4 Carbon"; words of three letters or fewer in capitals, "GPT 5"),
and for a revised post when it was last updated ("updated 1 December 2026"); the post's
opening paragraph as plain text, cut at a word to at most 280 characters with "…"; and a link
to the post, "Read it and see how it was written".

`ledger index --repo PATH` rewrites PATH/docs/index.html the same way and nothing else.
"""
import json
import re
import sys
from pathlib import Path

import pytest

from ledger.site import index

ABOUT = "Every post shows how it was written: each prompt, each AI reply, and which words came from whom."


def x(i, at="2026-12-17T16:00:00Z", model="gemini-4-carbon"):
    return {"type": "exchange", "id": f"x{i}", "at": at, "source": "paseo-x", "model": model,
            "prompt": "p", "reply": "r"}


def published(v, at):
    return {"type": "published", "version": v, "at": at}


def post(docs, slug, text, records):
    d = docs / slug
    d.mkdir(parents=True)
    (d / "post.md").write_text(text)
    rows = [{"ledger_trace": 1, "post": slug}, *records]
    (d / "trace.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


@pytest.fixture
def docs(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    return d


def test_header_names_the_site_and_says_what_it_is(docs):
    (docs / "site.json").write_text(json.dumps({"title": "Eclectica"}))
    post(docs, "why-ledger", "---\ntitle: Why Ledger\n---\n\nFirst para.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    assert "<title>Eclectica</title>" in page
    assert "<h1>Eclectica</h1>" in page
    assert ABOUT in page


def test_without_a_name_the_site_is_posts(docs):
    post(docs, "a", "---\ntitle: A\n---\n\nText.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    assert "<title>Posts</title>" in page and "<h1>Posts</h1>" in page


def test_a_card_tells_what_is_behind_the_post(docs):
    text = ("---\ntitle: Why Ledger\n---\n\n"
            "AI is going to be used in *writing*, and [I believe](https://example.org) it can help.\n\n"
            "Second paragraph.")
    post(docs, "why-ledger", text, [x(1), x(2), x(3), x(4), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    assert '<h2><a href="why-ledger/">Why Ledger</a></h2>' in page
    assert '<time datetime="2026-12-17">17 December 2026</time>' in page
    assert "4 prompts to Gemini 4 Carbon" in page
    assert "v1" not in page and "updated" not in page
    assert "AI is going to be used in writing, and I believe it can help." in page
    assert "Second paragraph." not in page
    assert '<a href="why-ledger/">Read it and see how it was written</a>' in page
    assert "example.org" not in page


def test_one_exchange_several_models_and_a_revision(docs):
    post(docs, "r", "---\ntitle: R\n---\n\nText.",
         [x(1, model="gpt-5"), published(1, "2026-11-01T10:00:00Z"),
          x(2, model="claude-opus-5"), published(2, "2026-12-01T10:00:00Z")])
    post(docs, "one", "---\ntitle: One\n---\n\nText.", [x(1), published(1, "2026-10-01T10:00:00Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    # First published date; the latest version; every model, in order of use.
    assert '<time datetime="2026-11-01">1 November 2026</time>' in page
    assert "2 prompts to GPT 5 and Claude Opus 5 · updated 1 December 2026" in page
    assert "v2" not in page
    assert "1 prompt to Gemini 4 Carbon" in page
    assert re.findall(r'<h2><a href="([^"]+)/">', page) == ["r", "one"]


def test_long_opening_is_cut_at_a_word(docs):
    long = " ".join(["word"] * 100)
    post(docs, "l", "---\ntitle: L\n---\n\n" + long, [x(1), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    excerpt = re.search(r'<p class="excerpt">([^<]*)</p>', page).group(1)
    assert len(excerpt) <= 281 and excerpt.endswith("word…")


def test_everything_from_the_post_is_escaped(docs):
    post(docs, "e", "---\ntitle: <b>Fish & chips</b>\n---\n\n<script>alert(1)</script> & more",
         [x(1, model="<i>m</i>"), published(1, "2026-12-17T20:13:27Z")])
    (docs / "site.json").write_text(json.dumps({"title": "A & B <c>"}))
    index(docs)
    page = (docs / "index.html").read_text()
    assert "<script" not in page and "<b>" not in page and "<i>" not in page and "<c>" not in page
    assert "&amp;" in page


def test_unpublished_and_hidden_folders_are_left_out(docs):
    post(docs, "draft", "---\ntitle: Draft\n---\n\nText.", [x(1)])
    (docs / ".hidden").mkdir()
    post(docs, "pub", "---\ntitle: Pub\n---\n\nText.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    assert "Draft" not in page and "Pub" in page


def test_same_style_as_the_post_pages_and_nothing_loaded(docs):
    post(docs, "a", "---\ntitle: A\n---\n\nText.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    index(docs)
    page = (docs / "index.html").read_text()
    assert "background:#f9f8f4" in page and "Georgia" in page
    assert "<script" not in page and "src=" not in page and "://" not in page


def test_index_writes_only_the_homepage(docs):
    post(docs, "a", "---\ntitle: A\n---\n\nText.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    before = {p: p.read_bytes() for p in docs.rglob("*") if p.is_file()}
    index(docs)
    after = {p: p.read_bytes() for p in docs.rglob("*") if p.is_file()}
    assert set(after) - set(before) == {docs / "index.html"}
    assert all(after[p] == b for p, b in before.items())


def test_cli_index(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    docs = repo / "docs"
    docs.mkdir(parents=True)
    (docs / "site.json").write_text(json.dumps({"title": "Eclectica"}))
    post(docs, "a", "---\ntitle: A\n---\n\nText.", [x(1), published(1, "2026-12-17T20:13:27Z")])
    from ledger import cli
    monkeypatch.setattr(sys, "argv", ["ledger", "index", "--repo", str(repo)])
    cli.main()
    assert "<h1>Eclectica</h1>" in (docs / "index.html").read_text()
