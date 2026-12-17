# 0004 · Separate writing, private preview and publication

**Status: withdrawn by the writer, 17 Dec 2026, and replaced by [0005](0005-one-step-publishing.md).** Kept for the record.

Approved design, 16 December 2026. Amends the location in 0002 and recording and release in 0003. The v1 trace and existing hook imports remain valid.

## Why

A working folder containing administrative files let an assistant read them during a writing exchange. The recording included those reads. Project hooks also failed to run on the writing machine.

## Writing

Configure one new post in a private writing folder outside either checkout. In the existing agent chat the writer sends `/ledger-start`, drafts conversationally, optionally edits by hand and sends `/ledger-end`. The commands supply the destination. Only writing turns between the commands enter the recording. The chat can continue afterwards. Preserve previous drafts where they are. A separate directory reduces accidental context but cannot guarantee isolation. Reject an unexpected read or ambiguous session instead of removing it from the account of what happened.

The start and end prompts still bound the conversation. The start command now binds a watcher to that session and post. Acknowledge only a successful start. Poll every two seconds, flush on end and keep a private copy of the completed conversation. Intermediate saves within a poll can coalesce. Preserve the originals for recovery. A missing marker, dead recorder or ambiguous transcript blocks preview.

Use mixed snapshots and the existing six-word matching rule within the recorded span. Label the resulting attribution as an estimate because short passages and repeated wording can be misclassified.

## Release

Import a copy of the recording into private staging. Check the full inputs before truncating tool details, then inspect the output. Preserve visible gaps and refuse private marks that cannot be honoured. Review the post and its entire history together. A preview writes no published files.

The writer approves one post, version and digest through a channel independent of the candidate. A local file claiming approval has no authority. Promote exactly those reviewed bytes and the private trace together through the private repository. Check the source, approval and diff again before merge. Preserve older versions and unrelated posts. Only main's docs directory may be served. Verify the public result after release.

## Undo

Disable the writing entry and revert the implementation while retaining private recordings. Removing published files cannot recall copies already downloaded.
