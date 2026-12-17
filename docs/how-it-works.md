# How spec-review works

## One review, start to finish

1. The agent writes or changes a document and runs `spec-review link <file.md>`. The file goes into the registry, and
   the command prints a link.
2. You open the link. The server reads the `.md` from disk and renders it.
3. You leave notes, answer the open questions, and submit a verdict. Each edit is saved as you make it.
4. You tell the agent the review is in. Nothing notifies it by itself.
5. The agent runs `spec-review feedback <file.md>`, which prints the review as Markdown, and edits the `.md`.
6. The agent runs `spec-review archive <file.md> -m "<what changed>"`. That closes the round, shows the message on the
   page and opens an empty next round.

The server never writes to your `.md` files. Ticking a checkbox on the page records a request, and the agent makes
the edit.

## The code

| File | What it does |
|---|---|
| `bin/spec-review` | Launcher. Puts `vendor/` first on the import path, then calls the CLI. |
| `specreview/cli.py` | The commands: `link`, `check`, `drafts`, `unlink`, `list`, `pending`, `feedback`, `archive`, `serve`. |
| `specreview/server.py` | The HTTP server and its routes, on Python's built-in `ThreadingHTTPServer`. |
| `specreview/render.py` | Turns Markdown into a page. Also reads each doc's title and status, and builds the index. |
| `specreview/questions.py` | Finds the open questions, their options and any mistakes in them. |
| `specreview/changes.py` | Works out which parts of a doc changed since you last submitted. |
| `specreview/store.py` | The registry and the review files: saving edits, closing rounds, working out review state. |
| `static/app.js` | The review page: attaches notes to blocks, autosaves and runs the Finish dialog. |
| `static/app.css` | Styles, light and dark. |
| `systemd/spec-review.service` | User service, with CPU and memory limits. |
| `skills/spec-review/SKILL.md` | Tells the agent when and how to use the tool. |
| `examples/nightly-backup-plan.md` | A sample document to try it with. |
| `tests/` | Tests for review state, questions, the commands, the pages and the host check. |

The CLI and the server don't talk to each other. Both read and write the same files through `store.py`, so the CLI
works even when the server is stopped.

## Stored data

```
~/.local/share/spec-review/
  registry.json               which docs are registered
  reviews/<path__to__doc>.json   one file per doc: the open round, plus every closed round
  drafts/<project>/           documents an agent wrote for a project with no place for them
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

This is why the agent shouldn't reword an open question you have already answered: the answer would detach.

## Open questions

A task-list item (`- [ ]`) under a question heading gets answer buttons instead of a checkbox, and counts towards the
`0/N questions` total at the top. A question heading contains "Open questions", or is just "Questions" or "Questions
for …". It must be level 1, 2 or 3, and it covers the smaller headings below it, so questions can be grouped.

- **Options** are sub-items that start with `( )` or `(x)`. The marker is required so that ordinary sub-bullets stay
  ordinary text. `(x)` marks the proposed answer.
- **One answer each.** Picking an option clears the button, and the other way round. A note alone also counts as an
  answer.
- **A ticked question** (`- [x]`) is already decided. It isn't counted, and it is locked until you choose to change it.
- **In a follow-up round**, a question you answered before shows that answer.

The server finds the questions and marks them in the HTML, so the page, `feedback` and `check` always agree on what
counts as one.

## What changed since your last review

When you submit, the server records a short hash of every section and block in the doc. On the next round it compares
the current doc with that record:

- A section that wasn't there before is **new**. One whose content differs is **changed**. Both are tagged in the
  contents list and on their headings.
- Inside a changed section, the blocks that differ are highlighted. Text that only moved is not.

Question and decision sections are never marked new or changed, because they change every round. While the doc is
waiting on you, a section with unanswered questions says **need answers** instead.

Only hashes are stored, so the page can't show the old wording. A renamed heading counts as a new section.

## Project names on the index

Docs are grouped by project: the git repo they are in, or else the nearest folder that isn't a docs folder such as
`docs` or `specs`. If two projects have the same name, the index shows their paths instead.

## Project tiles

Each tile on the index counts one project's docs in two ways. Clicking it opens `/?project=<name>`, which shows only
that project. The server does the filtering, so it needs no JavaScript.

**Kind** is spec, plan or other doc. The first word of the title decides (`Spec 12 — …`, `Plan: …`). Runbooks and
reports count as other docs. If the title doesn't say, a `specs` or `plans` folder does.

**Stage** comes from the doc's own status:

| Stage | Status words |
|---|---|
| draft | draft, proposed, research, planned, pending, in review |
| approved | approved, accepted |
| in progress | in progress, execution, active, started, WIP |
| done | implemented, shipped, released, merged, complete, completed, executed, run, living, closed, done |
| parked | deferred, superseded, rejected |

If a doc has no status, or one that isn't listed, its review decides: an approved review makes it approved, a closed
one makes it done, and anything else is a draft.

## Review state

The index works out each doc's state from its open round and its closed ones:

| State | Waiting on | When |
|---|---|---|
| awaiting review | you | Never reviewed. |
| in progress | you | Notes saved, not submitted. |
| submitted | the agent | Submitted, not archived. |
| ready for re-review | you | The last closed round asked for changes. |
| commented, no decision | you | The last closed round had comments only. |
| review requested | you | The agent ran `link --request`. |
| approved, or approved with changes | nobody | The last closed round approved it. |
| closed | nobody | The last round was closed without a verdict. |

The **Status** column is different: it is the doc's own status. It comes from `status:` in the front matter, a
`**Status:** …` line, or a `## Status` heading followed by a word in backticks.

## HTTP routes

| Route | Returns |
|---|---|
| `GET /` | The index. `?project=<name>` shows one project. |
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
- **A CLI for the agent.** Coding agents can already run shell commands, so they need no plugin or API key.

Changes since then:

- **2026-10-30:** the index shows the true review state. Before, every finished review read "not started", because
  closing a round opens an empty one. This also added the status column, the two waiting lists and `link --request`.
- **2026-11-02:** the status column reads a status written as a list item.
- **2026-11-11:** the icon at the top left of the index reloads the page.
- **2026-12-17:** the code moved to its own repo, apart from the private review records. The
  [changelog](../CHANGELOG.md) lists what differs. Version 0.2.0, the same day, added answer options, the skill and
  support for other agents. Version 0.3.0, also that day, added the project tiles.
