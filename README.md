# ledger

**AI-assisted writing, with full observability.**

> Status: alpha. Use synthetic data to rehearse the writing and release workflow before publishing.

## Writing with a private preview

In a configured Paseo writing workspace, send `/ledger-start` in the agent chat you are using. Wait for “Recording.” Discuss and revise the draft there. You can also edit the Markdown file by hand. Send `/ledger-end` in the same chat for a private Replay link. Opening a chat starts nothing. Ending a recording never releases the post.

For setup, install the package with Python 3.10 or newer on macOS or Linux. From the source tree, run `python3 integrations/paseo/install.py /path/to/writing /path/to/bin/ledger summer-rain` once in preparation for a new post. Choose an empty private folder outside any checkout. This installs workspace commands for Codex, Claude Code and OpenCode. The recorder requires the local Paseo timeline schema, agent identity and structured file operations. Codex has been rehearsed with synthetic messages. Other providers still need a live compatibility check. Stay with the same model. Use text prompts and limit file tools to the post. Other tools or missing history can prevent preview.

To withhold an exchange, begin its prompt with `ledger private`. You can also mark exchanges in the post's front matter before ending, for example `private: [x2]`. A withheld exchange leaves a visible gap. Text retained in the draft or repeated later can still be visible. Review the whole history.

Keep the working directory private, including its hidden recorder files. Sampling every two seconds can combine rapid saves. Authorship is estimated by matching runs of at least six words. An interrupted recording must be kept for recovery. Never reuse a failed folder for another post.

## Publishing

Publishing takes one action from the writer: after reviewing the private preview, the writer sends `/ledger-publish` in the writing chat. Nothing else is asked of the writer for each post.

To set it up, give the installer a separate clone of the private posts repo and the command that merges a PR: `python3 integrations/paseo/install.py /path/to/writing /path/to/bin/ledger summer-rain --release /path/to/clone --merge gh pr merge --merge {pr} --repo {repo}`. Make the clone sparse with only `/docs/` (`git clone --sparse URL clone`, then `git -C clone sparse-checkout set --no-cone /docs/`), so nothing else in the repo is on disk where the writing chat runs. `/ledger-publish` runs `ledger release`, which does steps 3 and 4 below on a `publish/<slug>-v<n>` branch and prints the post's address. With a release clone set up, `/ledger-end` and `/ledger-preview` build the preview against it, so the preview includes the existing site.

1. The preview is built from the writing folder (`/ledger-end` or `/ledger-preview`; `ledger preview --repo /path/to/private-checkout` includes the existing site). The writer reviews the post and its whole history in it.
2. The writer sends `/ledger-publish`.
3. On a clean branch off main in the private checkout, `ledger prepare --repo /path/to/private-checkout` copies exactly the reviewed bytes. It refuses if the recording, the preview or the published files changed since the preview, if a release path falls outside `docs/` and the post's folder, or if an earlier version or another post would change. It never commits, pushes, merges or changes Pages.
4. Commit, open the PR, match each changed file to the preview, and merge. GitHub Pages serves only main's `docs/` folder; turning it on is a one-time setting. Check the served index, post, Replay and trace after release. A revert can't recall copies already downloaded.

The older import, site and publish commands remain for legacy data. Use the private preview workflow for new recordings.

## Why

More and more writing is made with AI. Readers usually can't tell how much, or how it happened. ledger's starting point is that AI-assisted writing can be honest if the reader can see the whole process.

## What it does

### Prompt history for every post

The first feature: for any post written with ledger, a reader can see the full prompt history that produced it, every prompt and every response, in order. Nothing is summarised or hidden. The reader can follow how the piece was made from first draft to published text.

### Style guides

Writers can build a style guide in two ways:

- **From samples:** give ledger examples of your writing, and it drafts a guide from them.
- **Directly:** write or edit the rules yourself.

The guide then shapes the AI's help, so the result sounds like you.

## Ideas for later

Possible next features, none of them committed:

- **AI detection:** an estimate of how much of a text is AI-generated.
- **Plagiarism detection:** checks for text copied from other sources.
- **Source labelling:** automatically marking claims with where they came from.
- Others as the project develops.

## Running the tests

`make test` needs Python 3.10 or later on `PATH` (pytest 9.1.1 won't install on older). It makes `.venv` from `requirements-dev.txt` the first time, picking the newest `python3.N` it finds, or `make test PYTHON=/path/to/python3`.

## Contributing

It's early. Issues with ideas and questions are welcome.
