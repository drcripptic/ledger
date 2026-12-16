---
name: ledger-start
description: Start recording a post in this existing Paseo chat only when the writer explicitly runs /ledger-start.
---
Use this chat and stay with its current model. Run this command once in the writing workspace without opening other files or starting another agent.

```sh
@LEDGER@ chat-start @POST@
```

On success say “Recording.” On failure report the error and stop. Never claim recording on failure.

For subsequent writing turns, discuss the post naturally. When drafting or revising, use the native file editor to save the complete Markdown in `@POST@/post.md` and show the draft in chat. Include title front matter. Leave the author and date to the writer. Respect hand edits. Only read that post with the native Read tool. Use native Write, Edit or apply_patch for that post alone. Shell commands, other files, searches and other tools during writing can introduce unrelated material and block preview. Never ask the writer for a path.

A prompt beginning with “ledger private” marks that exchange private. Stop only when the writer invokes /ledger-end. Never publish the draft.
