# Changelog — spec-review

## v0.3.0 — 2026-12-17 — Project tiles

### Added
- **A tile for each project on the index,** below the two waiting lists. It shows how many specs, plans and
  other docs the project has, how many are draft, approved, in progress or done, and how many are waiting on you. The
  first tile adds up all projects.
- **Click a tile to see only that project.** The lists and the table below both follow it. Click it again, or click
  "All projects", to see everything. The address keeps the choice, so you can bookmark a project.

### Changed
- **Done is purple**, so it stands apart from approved, which stays green.

### Fixed
- **`archive` works without git.** On a machine where git isn't installed, it closed the round and then stopped with a
  Python error.
- **More words for a finished doc are recognized**: released, merged, complete, completed, executed and run. They used
  to get a grey label, as if their meaning was unknown. So did "in progress" written with a space, and planned,
  pending, in review, started and WIP.

## v0.2.0 — 2026-12-17 — Answer options, an agent skill, and projects without specs

### Added
- **Questions can offer options.** List them under the question as `( )` and `(x)` items, where `(x)` is the proposed
  answer. The page shows them as choices, with "None of these".
- **"Not sure" button** on every question, which tells the agent to discuss it first.
- **A warning about unanswered questions** before you submit. `feedback` lists them for the agent too.
- **`spec-review check`** lists a doc's questions and any mistakes in them, such as items that would get no buttons.
  `link` prints the same thing.
- **`spec-review drafts <project>`** gives the agent a folder for a document that the project has no place for. If your
  reviews are kept in git, closing a round commits the draft too.
- **An agent skill**, `skills/spec-review`, which replaces the rule file. It fits in with how a project already works,
  and one line in the project sets how often it is used.
- **Follow-up rounds show what changed.** New and changed sections are tagged in the contents list and in the text,
  changed paragraphs are highlighted, and the review history lists what you said in each round.
- **A section with unanswered questions says "need answers"**, in orange, until you've answered them all.
- **`agent_name` setting.** The pages say "your agent" instead of assuming Claude.
- `spec-review --version`, an example document, and the `enable-linger` step in the install guide.

### Changed
- **Pages fill the window.** The text used to sit in a fixed 900 px column, with wide empty margins on large screens.
- **Each question has its own card**, with the buttons below the text instead of in front of it.
- **The Finish window lists every question that needs an answer**, including those without one yet. Its contents scroll
  and its buttons stay in place.
- **The index groups docs by project**, using the git repo's name. It used to group by the first two folders, which put
  everything under a path like `~/code/github/` together.
- **A heading that is just "Questions" works**, and a question heading covers the smaller headings below it.
- **A ticked question is already decided.** It needs no answer and is locked, with a link to change it.
- **A note counts as an answer** in the questions total.
- **`archive` says `saved`** when reviews aren't kept in git. It used to say `not committed`, which read like a failure.

### Fixed
- **A late reply from the server could undo a click.** Selecting an answer and quickly clearing it could leave it
  showing as selected, although it was saved as cleared. Edits are now sent one at a time.

## v0.1.0 — 2026-12-17 — First shared version

Never released on its own: v0.2.0 is the first public release.

The tool had been in daily use on one machine since 2026-10-30. This version separates it from that
machine's private review records. The review page and the CLI commands are the same. What differs:

- **Reviews are stored outside the code**, in `~/.local/share/spec-review`. They used to be in `data/` in
  the code repo. `SPEC_REVIEW_DATA` still overrides the location.
- **The server listens on `127.0.0.1` by default**, because there is no login. It used to be `0.0.0.0`.
- **Links start with `http://localhost:8770` by default.** Set `base_url` in `config.json` to change that.
- **Requests for an unknown host name are refused**, and so are edits sent from another site. To open the pages by a
  host name, set it in `base_url`. This stops DNS rebinding.
- PyYAML is installed with the other dependencies instead of coming from the system Python.
