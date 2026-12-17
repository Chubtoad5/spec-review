# spec-review

![A plan open for review, with answers, a note and the list of sections](docs/screenshot.png)

Review the plans, specs and other Markdown files your coding agent writes in a browser, and let the agent read your
review back.

The agent registers a `.md` file and gives you a link. You leave notes on the page and submit a verdict. The agent
then runs one command to read the feedback, edits the file and closes the round. The `.md` file is the only source:
the page renders it on every load, so there is no second copy to keep in step.

You don't need to work from specs. Any Markdown file will do, and the tool adds no numbering, folders or templates to
your project. It was made with Claude Code, and works with any agent that can run shell commands.

On the page you can:

- leave a note on any heading, paragraph, list item, table row or code block (✎ on hover);
- answer open questions: pick one of the options, or choose **Agree**, **Disagree** or **Not sure**;
- tick task checkboxes;
- pick a verdict, write overall feedback and **Submit**.

Everything saves as you type, and you are told about unanswered questions before you submit. The index page lists
every registered doc with its status and review history, and shows what is waiting on you and what is waiting on the
agent. A tile for each project counts its docs by stage; click one to see only that project.

It is a small Python server with plain JavaScript and CSS. There is no database and no build step.
[docs/how-it-works.md](docs/how-it-works.md) covers the code, the stored data and how it was built.

## Install

You need Linux, Python 3.10 or newer with pip, and git if you want review history. The systemd step is optional.

```sh
git clone https://github.com/Chubtoad5/spec-review.git ~/spec-review
cd ~/spec-review
python3 -m pip install --target vendor -r requirements.txt    # no virtualenv needed
mkdir -p ~/.local/bin
ln -s ~/spec-review/bin/spec-review ~/.local/bin/spec-review
```

The launcher uses `/usr/bin/python3`, so install the dependencies with that Python.

Run it in a terminal with `spec-review serve`, or as a user service:

```sh
mkdir -p ~/.config/systemd/user
cp systemd/spec-review.service ~/.config/systemd/user/        # edit ExecStart if you cloned elsewhere
systemctl --user daemon-reload
systemctl --user enable --now spec-review
loginctl enable-linger "$USER"        # keeps it running after you log out
```

Then open <http://localhost:8770/>. To see a page with a bit of everything on it, register the example:

```sh
spec-review link examples/nightly-backup-plan.md
```

### Teach your agent to use it

`skills/spec-review/SKILL.md` tells the agent when to send you a link and what to do with your feedback. For Claude
Code, copy it into your skills folder, and copy it again after an update:

```sh
mkdir -p ~/.claude/skills
cp -r skills/spec-review ~/.claude/skills/
```

For another agent, put the folder wherever it loads skills from. If it has no skills, paste the text into your
project's `AGENTS.md`.

### Choose how often it is used

Add one line to a project's `CLAUDE.md` or `AGENTS.md`:

| Line | What the agent does |
|---|---|
| `Spec review: on request` | Sends a link only when you ask for a review. |
| `Spec review: offer` | Also offers a link after it writes a long document or plan. This is the default. |
| `Spec review: always. Use the spec-review skill for every new or changed spec.` | Links every spec, plan and design doc. This suits spec-driven projects. |

### Keep a history of your reviews (optional)

Reviews are JSON files in `~/.local/share/spec-review`. If that folder is a git repo, `spec-review archive` commits
each finished round to it. It commits only that doc's review file, the registry and the doc itself if it
is a draft, and it never pushes.

```sh
git init ~/.local/share/spec-review
```

Your notes are in there, so keep that repo private.

## Use

Your agent normally runs these, but you can too:

```sh
spec-review check docs/specs/35-foo.md                         # list its questions and any mistakes in them
spec-review link docs/specs/35-foo.md                          # register a doc and print its link
spec-review pending                                            # docs with feedback not yet applied
spec-review feedback docs/specs/35-foo.md                      # the review as Markdown (--json for raw data)
spec-review archive docs/specs/35-foo.md -m "applied: …"       # close the round; the page shows the message
spec-review link -r -m "scope changed" docs/specs/35-foo.md    # ask for another round on a closed doc
spec-review drafts myproject                                   # folder for docs the project has no place for
spec-review list
spec-review unlink docs/specs/35-foo.md                        # stop serving it; its reviews are kept
```

Only `.md` files under your home directory can be registered.

### Write questions

Put questions under a heading that contains "Open questions", or is just "Questions". Each one is a task-list item.
To offer options, list them below it and mark the one you propose with `(x)`:

```markdown
## Open questions

- [ ] **Q1: Failed backups.** Send an email when a backup fails, and nothing when it works.
- [ ] **Q2: How long do we keep copies?**
  - (x) 14 daily and 8 weekly
  - ( ) 7 daily
```

Q1 gets Agree, Disagree and Not sure. Q2 gets its two options, None of these and Not sure.

In the next round, the page marks what is new or changed in the document since your last review. A section with
unanswered questions says "need answers". The skill tells the agent to give each round its own questions section and
to move answered questions to a "Decisions" section.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `spec-review serve --bind` | `127.0.0.1` | Address to listen on. `0.0.0.0` opens it to your network. |
| `spec-review serve --port` | `8770` | Port to listen on. |
| `SPEC_REVIEW_DATA` | `~/.local/share/spec-review` | Where reviews are stored. Set it for both the server and the CLI. |
| `base_url` in `config.json` in that folder | `http://localhost:8770` | Start of every printed link, for example `{"base_url": "http://myhost:8770"}`. To open the pages by a host name, you must set it here. |
| `agent_name` in the same file | `your agent` | What the pages call your agent, for example `"Claude"`. |

## Security

**There is no login.** Anyone who can reach the port can read every registered doc and change its review. Your agent
acts on those reviews, so they could also give it instructions. The default address keeps it on your own machine. Before you open it to a network, be sure you trust everyone on it, or
put it behind a reverse proxy that handles login. Don't register a file that contains secrets.

What it does do:

- It serves only registered docs. Any other path returns 404.
- It escapes raw HTML in the Markdown, and pages carry a Content Security Policy that blocks inline scripts.
- It accepts edits only as `application/json` and only from its own pages, so another site can't post one.
- It answers only to `localhost`, an IP address or the host in `base_url`. Any other host name gets error 421. This
  stops DNS rebinding, where a hostile site points its own name at your machine to reach the pages.

A reverse proxy must pass the original `Host` header on, and `base_url` must be the public address.

## Tests

```sh
python3 -m unittest
```

They use a temporary home and data folder, so they never touch your reviews.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
