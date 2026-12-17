"""Registry of reviewable docs + per-doc review state on disk.

Shared by the HTTP server and the CLI. Every read-modify-write takes one flock, so the
browser and a `spec-review archive` can't clobber each other.

Layout (default ~/.local/share/spec-review, override with SPEC_REVIEW_DATA). Reviews are private
notes, so they stay out of the code repo. If the data dir is inside a git repo, every finished round
is committed there (`commit_round`, run by `archive`):
  registry.json            {rel_path: {"added": ts, "title": str}}
  reviews/<rel__path>.json {path, round, status, verdict, general, items, submitted_at, updated_at, history}

A doc is identified by its path relative to $HOME. Only registered docs are ever served.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

HOME = Path.home().resolve()
# Resolved, so a symlinked data dir still gives commit_round paths inside its git repo.
DATA = Path(os.environ.get("SPEC_REVIEW_DATA") or HOME / ".local/share/spec-review").expanduser().resolve()
REGISTRY = DATA / "registry.json"
REVIEWS = DATA / "reviews"
CONFIG = DATA / "config.json"
DEFAULT_PORT = 8770

VERDICTS = ("approve", "approve-with-changes", "request-changes", "comment")
DECISIONS = ("agree", "disagree", "unsure")
KINDS = ("block", "task", "question")
ID_RE = re.compile(r"^[\w.~-]{1,200}$")
MAX_NOTE = 20_000
MAX_EXCERPT = 400
DRAFTS = "drafts"  # in DATA: docs an agent writes for a project that has nowhere to put them
DOC_DIRS = {"doc", "docs", "design", "plans", "specs", "notes", "adr", "adrs", "rfcs"}


class StoreError(ValueError):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- paths -------------------------------------------------------------------------------


def rel_for(path):
    """Validate a user-supplied path and return its $HOME-relative POSIX form."""
    p = Path(path).expanduser()
    try:
        p = p.resolve(strict=True)
    except FileNotFoundError:
        raise StoreError(f"no such file: {path}") from None
    if not p.is_file() or p.suffix.lower() != ".md":
        raise StoreError(f"not a Markdown (.md) file: {path}")
    try:
        rel = p.relative_to(HOME)
    except ValueError:
        raise StoreError(f"outside {HOME}: {path}") from None
    return rel.as_posix()


def abs_for(rel):
    return HOME / rel


def file_sha(rel):
    return hashlib.sha1(abs_for(rel).read_bytes()).hexdigest()[:12]


# --- json io -----------------------------------------------------------------------------


@contextlib.contextmanager
def locked():
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


# --- config + registry -------------------------------------------------------------------


def config():
    return _read_json(CONFIG, {})


def base_url():
    cfg = config()
    if cfg.get("base_url"):
        return cfg["base_url"].rstrip("/")
    return f"http://localhost:{cfg.get('port', DEFAULT_PORT)}"


def agent_name():
    """What the page calls whoever applies the feedback, e.g. "Claude"."""
    return str(config().get("agent_name") or "").strip() or "your agent"


def registry():
    return _read_json(REGISTRY, {})


def is_registered(rel):
    return rel in registry()


def register(rel, title=None):
    with locked():
        reg = registry()
        entry = reg.get(rel) or {"added": now()}
        if title:
            entry["title"] = title
        reg[rel] = entry
        _write_json(REGISTRY, reg)


def unregister(rel):
    with locked():
        reg = registry()
        reg.pop(rel, None)
        _write_json(REGISTRY, reg)


def view_url(rel):
    from urllib.parse import quote

    return f"{base_url()}/view/{quote(rel)}"


def drafts_dir(project):
    """Create and return the folder for a project's drafts."""
    if not ID_RE.match(project) or project.startswith("."):
        raise StoreError(f"not a project name: {project}")
    d = DATA / DRAFTS / project
    d.mkdir(parents=True, exist_ok=True)
    return d


def project_of(rel):
    """(name, root) of the project a doc belongs to: its git repo, else its nearest non-docs folder."""
    p = abs_for(rel)
    drafts = DATA / DRAFTS
    if drafts in p.parents:
        parts = p.relative_to(drafts).parts
        return (parts[0], parts[0]) if len(parts) > 1 else (DRAFTS, DRAFTS)
    folders = [d for d in p.parents if HOME in d.parents]
    root = next((d for d in folders if (d / ".git").exists()), None)
    if root is None:
        root = next((d for d in folders if d.name.lower() not in DOC_DIRS), None)
    if root is None:
        return "home folder", ""
    return root.name, root.relative_to(HOME).as_posix()


# --- reviews -----------------------------------------------------------------------------


def review_path(rel):
    return REVIEWS / (rel.replace("/", "__") + ".json")


def empty_review(rel):
    return {
        "path": rel,
        "round": 1,
        "status": "open",
        "verdict": None,
        "general": "",
        "items": {},
        "submitted_at": None,
        "updated_at": None,
        "history": [],
    }


def load_review(rel):
    return _read_json(review_path(rel), None) or empty_review(rel)


def _is_empty(item):
    checked = item.get("checked")
    return (
        not (item.get("note") or "").strip()
        and item.get("decision") is None
        and not item.get("choice")
        and (checked is None or checked == item.get("md_checked"))
    )


def _clean_fields(fields):
    if not isinstance(fields, dict):
        raise StoreError("fields must be an object")
    out = {}
    for k, v in fields.items():
        if k == "note":
            if not isinstance(v, str):
                raise StoreError("note must be a string")
            out[k] = v[:MAX_NOTE]
        elif k in ("excerpt", "section"):
            if not isinstance(v, str):
                raise StoreError(f"{k} must be a string")
            out[k] = v[:MAX_EXCERPT]
        elif k in ("checked", "md_checked"):
            if v is not None and not isinstance(v, bool):
                raise StoreError(f"{k} must be a boolean or null")
            out[k] = v
        elif k == "decision":
            if v is not None and v not in DECISIONS:
                raise StoreError(f"decision must be one of {DECISIONS} or null")
            out[k] = v
        elif k == "choice":
            if v is not None and not isinstance(v, str):
                raise StoreError("choice must be a string or null")
            out[k] = v[:MAX_EXCERPT] if v else None
        elif k == "key":
            if not isinstance(v, str) or not ID_RE.match(v):
                raise StoreError("bad question key")
            out[k] = v
        elif k == "order":
            if not isinstance(v, int) or isinstance(v, bool):
                raise StoreError("order must be an integer")
            out[k] = v
        elif k == "kind":
            if v not in KINDS:
                raise StoreError(f"kind must be one of {KINDS}")
            out[k] = v
        else:
            raise StoreError(f"unknown field: {k}")
    return out


def apply_op(rel, op, md_sha="", seen=None):
    """Apply one browser edit. Returns (review, touched_item_or_None).

    seen: on submit, a snapshot of the doc (changes.snapshot), so the next round can show what changed.
    """
    if not isinstance(op, dict):
        raise StoreError("body must be a JSON object")
    kind = op.get("op")
    md_sha = str(md_sha or "")[:40]
    with locked():
        r = load_review(rel)
        item = None
        if kind == "item":
            iid = op.get("id")
            if not isinstance(iid, str) or not ID_RE.match(iid):
                raise StoreError("bad item id")
            item = dict(r["items"].get(iid) or {})
            item.update(_clean_fields(op.get("fields") or {}))
            item["md_sha"] = md_sha
            item["updated"] = now()
            if _is_empty(item):
                r["items"].pop(iid, None)
                item = None
            else:
                r["items"][iid] = item
        elif kind == "verdict":
            v = op.get("verdict")
            if v is not None and v not in VERDICTS:
                raise StoreError(f"verdict must be one of {VERDICTS} or null")
            r["verdict"] = v
        elif kind == "general":
            text = op.get("text")
            if not isinstance(text, str):
                raise StoreError("text must be a string")
            r["general"] = text[:MAX_NOTE]
        elif kind == "submit":
            r["status"] = "submitted"
            r["submitted_at"] = now()
            if seen is not None:
                r["seen"] = seen
        else:
            raise StoreError(f"unknown op: {kind!r}")
        r["updated_at"] = now()
        if kind != "submit" and r["status"] == "submitted":
            r["edited_after_submit"] = True
        elif kind == "submit":
            r.pop("edited_after_submit", None)
        _write_json(review_path(rel), r)
        return r, item


def archive(rel, message=""):
    """Close the current round (after its feedback was applied) and start a clean one."""
    with locked():
        r = load_review(rel)
        snap = {
            k: r.get(k)
            for k in (
                "round", "status", "verdict", "general", "items", "submitted_at", "updated_at",
                "requested_at", "request_note",
            )
        }
        snap["archived_at"] = now()
        snap["message"] = message
        snap["md_sha"] = file_sha(rel) if abs_for(rel).is_file() else None
        history = r.get("history", [])
        if r.get("seen"):  # only the latest snapshot is ever used
            for h in history:
                h.pop("seen", None)
            snap["seen"] = r["seen"]
        new = empty_review(rel)
        new["round"] = r["round"] + 1
        new["history"] = history + [snap]
        _write_json(review_path(rel), new)
        return new


def request(rel, note=""):
    """Ask the reviewer for another look at a doc whose last round is closed (e.g. a material change
    after approval). Marks the open round as requested; it doesn't touch any feedback in it."""
    with locked():
        r = load_review(rel)
        r["requested_at"] = now()
        r["request_note"] = note[:MAX_EXCERPT]
        _write_json(review_path(rel), r)
        return r


def _git(top, *args):
    cmd = ["git", "-C", str(top), *args]
    try:
        return subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:  # git isn't installed, which is fine: keeping reviews in git is optional
        return subprocess.CompletedProcess(cmd, 127, "", "git is not installed")


def commit_round(rel, archived):
    """Commit one doc's review file (+ the registry) in the repo holding DATA. Returns a status line.

    Keeping reviews in git is optional, so having no repo there is normal, not a failure.

    Only those paths are committed, so another doc's in-progress review or uncommitted code is never
    swept in. Local commits only; this never pushes.
    """
    top = _git(DATA, "rev-parse", "--show-toplevel")
    if top.returncode:
        return "saved (review history in git is off)"
    top = top.stdout.strip()
    paths = [os.path.relpath(p, top) for p in (REGISTRY, review_path(rel)) if p.exists()]
    if DATA / DRAFTS in abs_for(rel).parents and abs_for(rel).exists():
        paths.append(os.path.relpath(abs_for(rel), top))  # a draft has no other repo to keep its history
    last = archived["history"][-1]
    subject = f"review: {rel} round {last['round']} ({last.get('verdict') or 'no verdict'})"
    body = last.get("message") or ""
    add = _git(top, "add", "--", *paths)
    if add.returncode:
        return "not committed: " + add.stderr.strip()
    res = _git(top, "commit", "-q", "-m", subject, *(["-m", body] if body else []), "--", *paths)
    if res.returncode:
        return "not committed: " + (res.stderr or res.stdout).strip()
    sha = _git(top, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"committed {sha} in {top}"


def counts(r):
    items = r["items"].values()
    return {
        "notes": sum(1 for i in items if (i.get("note") or "").strip()),
        "decisions": sum(1 for i in items if i.get("decision") or i.get("choice")),
        "ticks": sum(
            1
            for i in items
            if i.get("checked") is not None and i.get("checked") != i.get("md_checked")
        ),
    }


def has_feedback(r):
    c = counts(r)
    return bool(c["notes"] or c["decisions"] or c["ticks"] or r.get("verdict") or r.get("general"))


# --- derived state (one source for the index, the doc page and the CLI) -------------------

VERDICT_LABEL = {
    "approve": "approved",
    "approve-with-changes": "approved with changes",
    "request-changes": "changes requested",
    "comment": "comments only",
}


def review_state(r):
    """Where a doc's review stands, from its open round plus its archived rounds.

    `archive` opens an empty round straight away, so the open round alone says nothing about a doc
    that was reviewed and closed. Returns {key, label, tone, waiting_on, round, detail}; waiting_on
    is "reviewer", "agent" or None.
    """
    hist = r.get("history") or []
    last = hist[-1] if hist else None
    rnd = r.get("round", 1)
    verdict = VERDICT_LABEL.get(r.get("verdict"), "no verdict")

    def st(key, label, tone, waiting_on, round_, detail=""):
        return {"key": key, "label": label, "tone": tone, "waiting_on": waiting_on, "round": round_,
                "detail": detail}

    if r.get("status") == "submitted":
        edited = " (edited since)" if r.get("edited_after_submit") else ""
        return st("submitted", f"submitted: {verdict}{edited}", "info", "agent", rnd)
    if has_feedback(r):
        return st("in-progress", "in progress", "warn", "reviewer", rnd, "Notes saved; not submitted yet.")
    if r.get("requested_at"):
        return st("requested", "review requested", "warn", "reviewer", rnd, r.get("request_note") or "")
    if last is None:
        return st("unreviewed", "awaiting review", "warn", "reviewer", rnd, "Not reviewed yet.")
    v = last.get("verdict")
    done = f"Round {last['round']} applied: {last.get('message') or '(no message)'}"
    if v in ("approve", "approve-with-changes"):
        return st("approved", VERDICT_LABEL[v], "ok", None, last["round"], done)
    if v == "request-changes":
        return st("re-review", "ready for re-review", "warn", "reviewer", rnd, done)
    if v == "comment":
        return st("commented", "commented, no decision", "warn", "reviewer", last["round"], done)
    return st("closed", "closed", "muted", None, last["round"], done)


def round_trail(r):
    """[(round, verdict-or-None)] for every archived round, plus the open one if it has activity."""
    out = [(h["round"], h.get("verdict")) for h in r.get("history") or []]
    if r.get("status") == "submitted" or has_feedback(r):
        out.append((r["round"], r.get("verdict") if r.get("status") == "submitted" else None))
    return out


def feedback_counts(r):
    """(round, counts) for the round worth showing: the open one if it has feedback, else the last
    archived one. None if there has never been any."""
    if has_feedback(r) or r.get("status") == "submitted":
        return r["round"], counts(r)
    hist = r.get("history") or []
    if hist:
        return hist[-1]["round"], counts({"items": hist[-1].get("items") or {}})
    return None


def last_activity(r):
    """(timestamp, what) for the newest review event: feedback, a submit, an archive or a request.

    File mtimes are left out on purpose: a git checkout or merge rewrites them without any edit.
    """
    events = [
        (r.get("updated_at"), "feedback saved"),
        (r.get("submitted_at"), "review submitted"),
        (r.get("requested_at"), "review requested"),
    ]
    for h in r.get("history") or []:
        events.append((h.get("archived_at"), f"round {h['round']} applied"))
    events = [e for e in events if e[0]]
    return max(events) if events else (None, "")


def changed_since_close(r, rel):
    """True/False if the doc's text differs from when its last round was archived; None if unknown
    (no closed round, or one archived before `archive` recorded the file's sha)."""
    hist = r.get("history") or []
    if not hist or not hist[-1].get("md_sha") or not abs_for(rel).is_file():
        return None
    return file_sha(rel) != hist[-1]["md_sha"]
