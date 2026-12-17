# How spec-review works

## One review, start to finish

1. Claude writes or changes a spec and runs `spec-review link <file.md>`. The file goes into the registry, and the
   command prints a link.
2. You open the link. The server reads the `.md` from disk and renders it.
3. You leave notes, agree or disagree with open questions, and submit a verdict. Each edit is saved as you make it.
4. You tell Claude the review is in. Nothing notifies Claude by itself.
5. Claude runs `spec-review feedback <file.md>`, which prints the review as Markdown, and edits the `.md`.
6. Claude runs `spec-review archive <file.md> -m "<what changed>"`. That closes the round, shows the message on the
   page and opens an empty next round.

The server never writes to your `.md` files. Ticking a checkbox on the page records a request, and Claude makes the
edit.

## The code

| File | What it does |
|---|---|
| `bin/spec-review` | Launcher. Puts `vendor/` first on the import path, then calls the CLI. |
| `specreview/cli.py` | The commands: `link`, `unlink`, `list`, `pending`, `feedback`, `archive`, `serve`. |
| `specreview/server.py` | The HTTP server and its routes, on Python's built-in `ThreadingHTTPServer`. |
| `specreview/render.py` | Turns Markdown into a page. Also reads each doc's title and status, and builds the index. |
| `specreview/store.py` | The registry and the review files: saving edits, closing rounds, working out review state. |
| `static/app.js` | The review page: attaches notes to blocks, autosaves and runs the Finish dialog. |
| `static/app.css` | Styles, light and dark. |
| `systemd/spec-review.service` | User service, with CPU and memory limits. |
| `claude/spec-review.md` | The instructions that tell Claude Code when to use the tool. |
| `tests/test_state.py` | Tests for review state, doc status, the two pages and the host check. |

The CLI and the server don't talk to each other. Both read and write the same files through `store.py`, so the CLI
works even when the server is stopped.

## Stored data

```
~/.local/share/spec-review/
  registry.json               which docs are registered
  reviews/<path__to__doc>.json   one file per doc: the open round, plus every closed round
  config.json                 optional settings
```

A doc is identified by its path relative to your home directory. If you move or rename the file, it counts as a new
doc, and its old review stays under the old name.

Every write takes a file lock and replaces the file in one step, so the browser and the CLI can't overwrite each
other's changes.

## How a note stays attached

Each block on the page gets an id made from its section's heading and a hash of its own text. Editing one paragraph
therefore doesn't move the notes on the others.

If the noted text itself changes, or its section is renamed, the id no longer matches. The page then lists the note
under **Detached notes** with the text it was written against. `feedback` also marks notes written against an older
version of the file.

This is why Claude shouldn't reword an open question you have already answered: the answer would detach.

## Open questions

A task-list item (`- [ ]`) under a heading that contains "Open questions" gets Agree and Disagree buttons instead of
a checkbox, and counts towards the `0/N questions` total at the top. The heading must be level 1, 2 or 3.

## Review state

The index works out each doc's state from its open round and its closed ones:

| State | Waiting on | When |
|---|---|---|
| awaiting review | you | Never reviewed. |
| in progress | you | Notes saved, not submitted. |
| submitted | Claude | Submitted, not archived. |
| ready for re-review | you | The last closed round asked for changes. |
| commented, no decision | you | The last closed round had comments only. |
| review requested | you | Claude ran `link --request`. |
| approved, or approved with changes | nobody | The last closed round approved it. |
| closed | nobody | The last round was closed without a verdict. |

The **Status** column is different: it is the doc's own status. It comes from `status:` in the front matter, a
`**Status:** …` line, or a `## Status` heading followed by a word in backticks.

## HTTP routes

| Route | Returns |
|---|---|
| `GET /` | The index. |
| `GET /view/<path>` | The review page for a registered doc. |
| `GET /api/doc/<path>` | The file's hash and round number. The page checks it every 5 seconds and offers a reload. |
| `GET /api/review/<path>` | The review as JSON. |
| `POST /api/review/<path>` | Saves one edit: `item`, `verdict`, `general` or `submit`. |
| `GET /healthz` | `ok`. |

## How it was built

Claude Code wrote it for one person, who wanted to review specs in a browser instead of a terminal editor. It went
into use on 2026-10-30, and these are the choices that shaped it:

- **Rendered live, never exported.** An exported HTML copy goes out of date as soon as the spec changes.
- **JSON files instead of a database.** One person reviews a few docs at a time, and files can be kept in git.
- **Few dependencies.** It uses the Python standard library plus a Markdown parser and a YAML reader. The page is
  plain JavaScript.
- **A CLI for Claude.** Claude Code can already run shell commands, so it needs no plugin or API key.

Changes since then:

- **2026-10-30:** the index shows the true review state. Before, every finished review read "not started", because
  closing a round opens an empty one. This also added the status column, the two waiting lists and `link --request`.
- **2026-11-02:** the status column reads a status written as a list item.
- **2026-11-11:** the icon at the top left of the index reloads the page.
- **2026-12-17:** the code moved to its own repo, apart from the private review records. The
  [changelog](../CHANGELOG.md) lists what differs.
