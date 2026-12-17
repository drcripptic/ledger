# 0005 · Publishing is one action from the writer

Status: accepted, 17 Dec 2026. The writer withdrew decision 0004 and replaced its release rule with this one.

## Decision

Publishing a post, or a new version of one, takes one action from the writer, after they've reviewed the private preview: one chat message or one click. No approval comment, digest to copy, or second step is asked of the writer for each post. Turning on GitHub Pages for main's `docs/` folder is a one-time setting, not a step for each post.

The writer's action is the approval. `ledger prepare` no longer reads an approval comment from GitHub.

## What stays

The checks that cost the writer nothing stay. The released bytes are exactly the previewed ones, and the recording, the preview and the published files must be unchanged since the preview. Release paths stay inside `docs/` and the post's folder, with no linked paths. Earlier versions and other posts don't change. Withheld exchanges stay out, and the preview's scan still refuses secrets and local paths. Pages serves only main's `docs/` folder (0002).

The writing workflow is as the README describes it: a private writing folder outside any checkout, `/ledger-start` and `/ledger-end` in the writer's existing chat, a private preview, and `/ledger-preview` to rebuild it.

## Why

The writer: "publication should be one click or one chat comment". The approval comment from 0004 made every post cost the writer an extra step, copying a version and a 64-character digest.

## Trade-off

An agent in the same chat could, in principle, act as if the writer had said to publish. The command still publishes only the bytes the writer reviewed. A later step can add a writing-chat command such as `/ledger-publish`, sent only by the writer.

## Undo

Revert this decision and the change to `ledger prepare`. Removing published files can't recall copies already downloaded.
