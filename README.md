# spec-review

Review the Markdown specs and plans that Claude Code writes in a browser, and let Claude read your review back.

Claude registers a `.md` file and gives you a link. You leave notes on the page and submit a verdict. Claude then
runs one command to read the feedback, edits the file and closes the round. The `.md` file is the only source: the
page renders it on every load, so there is no second copy to keep in step.

On the page you can:

- leave a note on any heading, paragraph, list item, table row or code block (✎ on hover);
- **Agree** or **Disagree** with each item under an "Open questions" heading;
- tick task checkboxes;
- pick a verdict, write overall feedback and **Submit**.

Everything saves as you type. The index page lists every registered doc with its status and review history, and
shows what is waiting on you and what is waiting on Claude.

It is a small Python server with plain JavaScript and CSS. There is no database and no build step.
[docs/how-it-works.md](docs/how-it-works.md) covers the code, the stored data and how it was built.

## Install

You need Linux, Python 3.10 or newer with pip, and git if you want review history. The systemd step is optional.

```sh
git clone <this repo> ~/spec-review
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
```

Then open <http://localhost:8770/>.

### Tell Claude Code about it

Claude only uses the tool if its instructions say so. Copy the rule file in this repo, then edit it to taste:

```sh
mkdir -p ~/.claude/rules
cp claude/spec-review.md ~/.claude/rules/
```

### Keep a history of your reviews (optional)

Reviews are JSON files in `~/.local/share/spec-review`. If that folder is a git repo, `spec-review archive` commits
each finished round to it. It commits only that doc's review file and the registry, and it never pushes.

```sh
git init ~/.local/share/spec-review
```

Your notes are in there, so keep that repo private.

## Use

```sh
spec-review link docs/specs/35-foo.md                          # register a doc and print its link
spec-review pending                                            # docs with feedback not yet applied
spec-review feedback docs/specs/35-foo.md                      # the review as Markdown (--json for raw data)
spec-review archive docs/specs/35-foo.md -m "applied: …"       # close the round; the page shows the message
spec-review link -r -m "scope changed" docs/specs/35-foo.md    # ask for another round on a closed doc
spec-review list
spec-review unlink docs/specs/35-foo.md                        # stop serving it; its reviews are kept
```

Only `.md` files under your home directory can be registered.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `spec-review serve --bind` | `127.0.0.1` | Address to listen on. `0.0.0.0` opens it to your network. |
| `spec-review serve --port` | `8770` | Port to listen on. |
| `SPEC_REVIEW_DATA` | `~/.local/share/spec-review` | Where reviews are stored. Set it for both the server and the CLI. |
| `base_url` in `config.json` in that folder | `http://localhost:8770` | Start of every printed link, for example `{"base_url": "http://myhost:8770"}`. To open the pages by a host name, you must set it here. |

## Security

**There is no login.** Anyone who can reach the port can read every registered doc and change its review. The
default address keeps it on your own machine. Before you open it to a network, be sure you trust everyone on it, or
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
python3 -m unittest discover -s tests
```

They use a temporary home and data folder, so they never touch your reviews.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
