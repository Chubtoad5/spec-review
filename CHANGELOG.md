# Changelog — spec-review

## v0.1.0 — unreleased — First shared version

The tool had been in daily use on one machine since 2026-10-30. This version separates it from that
machine's private review records. The review page and the CLI commands are the same. What differs:

- **Reviews are stored outside the code**, in `~/.local/share/spec-review`. They used to be in `data/` in
  the code repo. `SPEC_REVIEW_DATA` still overrides the location.
- **The server listens on `127.0.0.1` by default**, because there is no login. It used to be `0.0.0.0`.
- **Links start with `http://localhost:8770` by default.** Set `base_url` in `config.json` to change that.
- **Requests for an unknown host name are refused**, and so are edits sent from another site. To open the pages by a
  host name, set it in `base_url`. This stops DNS rebinding.
- PyYAML is installed with the other dependencies instead of coming from the system Python.
