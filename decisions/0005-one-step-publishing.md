# 0005 · Publishing is one action from the writer

Status: accepted, 17 Dec 2026. The writer withdrew decision 0004 and replaced its release rule with this one.

## The problem

The release rule in 0004 asked the writer, for every post, to post a GitHub comment with the version and a 64-character digest. The writer: "publication should be one click or one chat comment".

## Agreed

Publishing a post, or a new version of one, takes one action from the writer, after they've reviewed the private preview: one chat message or one click. No approval comment, digest to copy, or second step is asked of the writer for each post. Turning on GitHub Pages for main's `docs/` folder is a one-time setting, not a step for each post.

The writer's action is the approval. `ledger prepare` no longer reads an approval comment from GitHub.

### What stays

The checks that cost the writer nothing stay. The released bytes are exactly the previewed ones, and the recording, the preview and the published files must be unchanged since the preview. Release paths stay inside `docs/` and the post's folder, with no linked paths. Earlier versions and other posts don't change. Withheld exchanges stay out, and the preview's scan still refuses secrets and local paths. Pages serves only main's `docs/` folder (0002).

The writing workflow is as the README describes it: a private writing folder outside any checkout, `/ledger-start` and `/ledger-end` in the writer's existing chat, a private preview, and `/ledger-preview` to rebuild it.

### In the writing chat

The writer sends `/ledger-publish`. It runs `ledger release` in a separate sparse clone of the private repo, holding only `docs/` and the post's folder: a branch, the checks above, a commit, a PR and its merge, then the post's address.

## Open

- An agent in the writing chat could, in principle, run the command without the writer asking. It still publishes only the bytes the writer reviewed.

## Consequences

One command per post, and setting up Pages once. A refused release changes nothing in the clone or on GitHub.

## Undo

Revert this decision and the change to `ledger prepare`. Removing published files can't recall copies already downloaded.
