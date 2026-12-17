"""Markdown -> review page. The .md file stays the only source; this renders it per request."""

import html
import json
import posixpath
import re
from urllib.parse import quote

import yaml
from markdown_it import MarkdownIt
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from . import changes, questions, store

FM_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
STATUS_TONE = {
    "draft": "warn",
    "proposed": "warn",
    "research": "warn",
    "planned": "warn",
    "pending": "warn",
    "in-review": "warn",
    "approved": "ok",
    "accepted": "ok",
    "in-progress": "info",
    "execution": "info",
    "active": "info",
    "started": "info",
    "wip": "info",
    "implemented": "done",
    "shipped": "done",
    "released": "done",
    "merged": "done",
    "complete": "done",
    "completed": "done",
    "executed": "done",
    "run": "done",
    "living": "done",
    "closed": "done",
    "done": "done",
    "deferred": "muted",
    "superseded": "muted",
    "rejected": "muted",
}
# Doc status outside front matter: a `**Status:** …` line (plain, quoted or as a list item), or a
# `## Status` heading whose first line is a `code` token. Only the top of the doc is searched.
STATUS_LINE_RE = re.compile(r"^[ \t]*(?:>[ \t]*)?(?:[-*+][ \t]+)?\*\*Status:?\*\*:?[ \t]*(.+)$", re.M | re.I)
STATUS_HEAD_RE = re.compile(r"^#{2,3}[ \t]+Status[ \t]*\n+[ \t]*`([^`\n]+)`", re.M | re.I)
STATUS_SCAN = 6000
# Project tiles on the index: what each doc is, and how far along it is (the tone its status has).
STAGES = (("draft", "warn"), ("approved", "ok"), ("in progress", "info"), ("done", "done"), ("parked", "muted"))
KIND_TITLE_RE = re.compile(r"(spec|plan|runbook|report)\b", re.I)
KIND_DIRS = {"spec": "spec", "specs": "spec", "plan": "plan", "plans": "plan"}
e = html.escape


def slugify(text):
    """GitHub-style heading slug, so in-doc `#links` written for GitHub keep working."""
    s = re.sub(r"[^\w\- ]", "", text.lower(), flags=re.U).strip()
    return re.sub(r"\s", "-", s) or "section"


def _md():
    md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    md.use(tasklists_plugin)
    md.use(anchors_plugin, min_level=1, max_level=6, slug_func=slugify)
    return md


MD = _md()


def _rewrite_link(href, rel, registered):
    """Returns (href, css_class). Relative .md links become review links; other local files go dead."""
    if href.startswith("#") or href.startswith("//") or SCHEME_RE.match(href):
        return href, ("sr-ext" if not href.startswith("#") else "")
    path, _, frag = href.partition("#")
    if path.startswith("/"):
        return None, "sr-dead"
    target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
    if target.startswith("..") or not target.lower().endswith(".md"):
        return None, "sr-dead"
    css = "" if target in registered else "sr-unreg"
    return "/view/" + quote(target) + ("#" + frag if frag else ""), css


def split_front_matter(text):
    m = FM_RE.match(text)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        fm = {}
    return (fm if isinstance(fm, dict) else {}), text[m.end() :]


def _status_word(label):
    """The word a status is known by: "In progress (phase 2)" -> "in-progress", "Released 2026-11-06" -> "released"."""
    words = re.sub(r"^in (?=progress|review)", "in-", label.strip().lower()).split()
    return words[0].strip(":,.;") if words else ""


def status_tone(label):
    return STATUS_TONE.get(_status_word(label), "muted")


def doc_stage(status, state):
    """One of STAGES. The doc's own status decides; without one we know, its review does."""
    if status and _status_word(status["label"]) in STATUS_TONE:
        return next(name for name, tone in STAGES if tone == status["tone"])
    return {"approved": "approved", "closed": "done"}.get(state["key"], "draft")


def doc_kind(rel, title):
    """"spec", "plan" or "doc" (anything else), from the title's first word or else the folder."""
    m = KIND_TITLE_RE.match(title or "")
    if m:
        word = m.group(1).lower()
        return word if word in ("spec", "plan") else "doc"
    folders = reversed(rel.lower().split("/")[:-1])
    return next((KIND_DIRS[f] for f in folders if f in KIND_DIRS), "doc")


def doc_status(fm, body):
    """The doc's own lifecycle status as {label, tone, extra}, or None if it doesn't state one."""
    if fm.get("status"):
        label = str(fm["status"])
        extra = ""
        if fm.get("shipped_in"):
            extra = str(fm["shipped_in"])
        elif fm.get("superseded_by"):
            extra = f"by {fm['superseded_by']}"
        return {"label": label, "tone": status_tone(label), "extra": extra}
    top = body[:STATUS_SCAN]
    m = STATUS_HEAD_RE.search(top)
    if m:
        label = m.group(1).strip()
    else:
        m = STATUS_LINE_RE.search(top)
        if not m:
            return None
        label = re.split(r"[,.;(]| — | - ", m.group(1), maxsplit=1)[0]
        label = re.sub(r"[*_`]", "", label).strip()
        if len(label) > 40:
            label = label[:39].rstrip() + "…"
    return {"label": label, "tone": status_tone(label), "extra": ""} if label else None


def doc_info(rel):
    """Live title + status for the index and the CLI (the registry's title is only a fallback)."""
    try:
        text = store.abs_for(rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"title": None, "status": None, "missing": True}
    fm, body = split_front_matter(text)
    title = None
    if fm.get("title"):
        title = f"Spec {fm['spec']} — {fm['title']}" if fm.get("spec") is not None else str(fm["title"])
    else:
        for line in body.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
    return {"title": title, "status": doc_status(fm, body), "missing": False}


def parse_doc(rel):
    """(front matter, tokens, questions, problems) for a doc on disk."""
    text = store.abs_for(rel).read_text(encoding="utf-8", errors="replace")
    fm, body = split_front_matter(text)
    tokens = MD.parse(body)
    return (fm, tokens, *questions.annotate(tokens))


def render_doc(rel, seen=None):
    """seen: snapshot of the version last reviewed, to mark what changed since."""
    fm, tokens, qs, _ = parse_doc(rel)
    status = changes.mark(tokens, seen)
    registered = store.registry()
    toc, h1 = [], None
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            label = questions.inline_text(tokens[i + 1])
            level = int(tok.tag[1])
            if level == 1 and h1 is None:
                h1 = label
            if level in (2, 3):
                toc.append((level, tok.attrGet("id"), label, status.get(tok.attrGet("id"))))
        elif tok.type == "inline":
            for c in tok.children or []:
                if c.type != "link_open":
                    continue
                href, css = _rewrite_link(c.attrGet("href") or "", rel, registered)
                if href is None:
                    c.attrs.pop("href", None)
                    c.attrSet("title", "local file — not served by spec-review")
                else:
                    c.attrSet("href", href)
                    if css == "sr-ext":
                        c.attrSet("target", "_blank")
                        c.attrSet("rel", "noopener noreferrer")
                    elif css == "sr-unreg":
                        c.attrSet("title", "not registered for review yet")
                if css:
                    c.attrSet("class", css)
    out = MD.renderer.render(tokens, MD.options, {})
    out = out.replace("<table>", '<div class="sr-table"><table>').replace("</table>", "</table></div>")
    title = str(fm.get("title") or h1 or posixpath.basename(rel))
    if fm.get("spec") is not None and fm.get("title"):
        title = f"Spec {fm['spec']} — {fm['title']}"
    return {"title": title, "front_matter": fm, "toc": toc, "html": out, "questions": qs, "changed": bool(status)}


# --- page chrome -------------------------------------------------------------------------


def _fm_card(fm):
    if not fm:
        return ""
    rows = []
    for k, v in fm.items():
        if isinstance(v, (list, tuple)):
            val = ", ".join(str(x) for x in v) or "—"
        elif v is None or v == "":
            val = "—"
        else:
            val = str(v)
        cell = e(val)
        if k == "status":
            cell = badge(val, status_tone(val))
        rows.append(f"<dt>{e(str(k))}</dt><dd>{cell}</dd>")
    return f'<dl class="sr-fm">{"".join(rows)}</dl>'


def _toc(toc):
    items = []
    for level, hid, label, status in toc:
        items.append(
            f'<li class="sr-toc-l{level} sr-toc-{status or "same"}"><a href="#{e(hid or "")}" data-sec="{e(hid or "")}">'
            f'{e(label)}</a><span class="sr-toc-n"></span>'
            + (f'<span class="sr-tag{" sr-new" if status == "new" else ""}">{status}</span>' if status else "")
            + "</li>"
        )
    return f'<ul>{"".join(items)}</ul>' if items else ""


def _data_blob(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


TRAIL_WORD = {
    "approve": "approved",
    "approve-with-changes": "approved with changes",
    "request-changes": "changes requested",
    "comment": "comments only",
    None: "open",
}


def when(ts):
    """2026-10-30T14:36:37Z -> 2026-10-30 14:36 UTC"""
    return f"{ts[:10]} {ts[11:16]} UTC" if ts and len(ts) >= 16 else (ts or "")


def badge(label, tone):
    return f'<span class="sr-badge sr-{e(tone)}">{e(label)}</span>'


def agent(start=False):
    """The agent's name, with a capital if it starts a sentence."""
    name = store.agent_name()
    return name[:1].upper() + name[1:] if start else name


def counts_text(c):
    parts = []
    for key, one in (("notes", "note"), ("decisions", "answer"), ("ticks", "tick")):
        n = c[key]
        if n:
            parts.append(f"{n} {one}{'' if n == 1 else 's'}")
    return " · ".join(parts) or "verdict only"


def trail_text(trail):
    return " → ".join(f"R{n} {TRAIL_WORD.get(v, v)}" for n, v in trail)


def _round_items(h, qs):
    """What the reviewer said in a closed round, as list items in document order."""
    items = h.get("items") or {}
    by_id = {questions.item_for(q, items)[0]: q for q in qs}
    out = []
    for iid, it in sorted(items.items(), key=lambda kv: kv[1].get("order", 1 << 30)):
        said = questions.answer_text(it, by_id.get(iid))
        if it.get("checked") is not None and it.get("checked") != it.get("md_checked"):
            said = "Ticked" if it["checked"] else "Unticked"
        said = ": ".join(x for x in (said, (it.get("note") or "").strip()) if x)
        about = it.get("excerpt") or it.get("section") or ""
        about = about if len(about) <= 100 else about[:99].rstrip() + "…"
        out.append(f'<li><span class="sr-muted">{e(about)}</span><div>{e(said)}</div></li>')
    if (h.get("general") or "").strip():
        out.append(f'<li><span class="sr-muted">Overall feedback</span><div class="sr-pre">{e(h["general"].strip())}</div></li>')
    return f'<ul>{"".join(out)}</ul>' if out else ""


def _history(review, qs):
    hist = review.get("history") or []
    if not hist:
        return ""
    lis = []
    for h in reversed(hist):
        c = counts_text(store.counts({"items": h.get("items") or {}}))
        lis.append(
            f"<li><b>Round {h['round']}</b> · {e(TRAIL_WORD.get(h.get('verdict'), 'no verdict'))} · {e(c)}"
            f'<div class="sr-muted">submitted {e(when(h.get("submitted_at")) or "—")} · applied '
            f'{e(when(h.get("archived_at")))}</div>'
            f'<div>{e(agent(True))}: {e(h.get("message") or "(no message)")}</div>{_round_items(h, qs)}</li>'
        )
    n = len(hist)
    return (
        f'<details class="sr-history"><summary>Review history: {n} round{"s" if n != 1 else ""} closed'
        f"</summary><ol reversed>{''.join(lis)}</ol></details>"
    )


def page(rel, doc, review, sha):
    data = {"path": rel, "sha": sha, "title": doc["title"], "review": review,
            "state": store.review_state(review), "agent": store.agent_name(),
            "earlier": questions.earlier(doc["questions"], review.get("history") or []),
            "changed": doc["changed"]}
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(doc["title"])} · review</title>
<link rel="stylesheet" href="/static/app.css">
</head><body>
<header class="sr-top">
  <a class="sr-home" href="/" title="All docs">◧</a>
  <div class="sr-head"><div class="sr-head-title">{e(doc["title"])}</div><div class="sr-head-path">{e(rel)}</div></div>
  <div class="sr-head-right">
    <span id="sr-counts" class="sr-pill"></span>
    <span id="sr-save" class="sr-save" aria-live="polite"></span>
    <button id="sr-finish-btn" class="sr-btn sr-primary" type="button">Finish review</button>
  </div>
</header>
<div id="sr-banners"></div>
<div class="sr-layout">
  <nav class="sr-toc" aria-label="Contents">{_toc(doc["toc"])}</nav>
  <main class="sr-main">
    {_fm_card(doc["front_matter"])}
    {_history(review, doc["questions"])}
    <article id="sr-doc" class="sr-md">{doc["html"]}</article>
    <section id="sr-detached" class="sr-detached" hidden></section>
  </main>
</div>
<dialog id="sr-finish" class="sr-dialog">
  <form method="dialog" class="sr-dialog-in">
    <div class="sr-dialog-body">
    <h2>Finish review</h2>
    <fieldset class="sr-verdicts"><legend>Verdict</legend>
      <label><input type="radio" name="verdict" value="approve"> <b>Approve</b> — ship it as written</label>
      <label><input type="radio" name="verdict" value="approve-with-changes"> <b>Approve with changes</b> — apply my notes, no re-review needed</label>
      <label><input type="radio" name="verdict" value="request-changes"> <b>Request changes</b> — apply my notes, then I re-review</label>
      <label><input type="radio" name="verdict" value="comment"> <b>Comments only</b> — no decision yet</label>
    </fieldset>
    <label class="sr-general-l" for="sr-general">Overall feedback</label>
    <textarea id="sr-general" rows="5" placeholder="Anything that isn't tied to one paragraph…"></textarea>
    <h3>Your answers and notes</h3>
    <ol id="sr-summary" class="sr-summary"></ol>
    <p id="sr-summary-more" class="sr-muted" hidden></p>
    </div>
    <div class="sr-dialog-foot">
      <span id="sr-finish-status"></span>
      <button value="cancel" class="sr-btn" type="submit">Keep reviewing</button>
      <button id="sr-submit" class="sr-btn sr-primary" type="button">Submit review</button>
    </div>
  </form>
</dialog>
<script type="application/json" id="sr-data">{_data_blob(data)}</script>
<script src="/static/app.js" defer></script>
</body></html>
"""


def _sub(text):
    return f'<div class="sr-sub">{e(text)}</div>' if text else ""


def _row(d):
    st, ds = d["state"], d["status"]
    status = badge(ds["label"], ds["tone"]) + _sub(ds["extra"]) if ds else '<span class="sr-muted">—</span>'
    trail = trail_text(d["trail"])
    if d.get("changed") and st["key"] in ("approved", "commented", "closed"):
        trail += " · doc changed since"
    review = badge(st["label"], st["tone"]) + _sub(trail)
    if d["feedback"]:
        rnd, c = d["feedback"]
        fb = e(counts_text(c)) + _sub(f"round {rnd}" + (", applied" if rnd < d["open_round"] else ""))
    else:
        fb = '<span class="sr-muted">—</span>'
    ts, what = d["when"]
    return (
        f'<tr><td><a href="/view/{quote(d["rel"])}">{e(d["title"])}</a>'
        f'<div class="sr-head-path">{e(d["rel"])}</div></td>'
        f"<td>{status}</td><td>{review}</td><td>{fb}</td><td>{e(when(ts))}{_sub(what)}</td></tr>"
    )


def _queue(rows):
    waiting = {"reviewer": [], "agent": []}
    for _, docs in rows:
        for d in docs:
            if d["state"]["waiting_on"] in waiting:
                waiting[d["state"]["waiting_on"]].append(d)
    if not any(waiting.values()):
        return '<p class="sr-queue-none">Nothing is waiting on anyone: every doc\'s last round is closed.</p>'
    out = []
    for who, head, empty in (
        ("reviewer", "Waiting on you", "Nothing to review."),
        ("agent", f"Waiting on {agent()}", "Nothing submitted and unapplied."),
    ):
        items = "".join(
            f'<li><a href="/view/{quote(d["rel"])}">{e(d["title"])}</a> {badge(d["state"]["label"], d["state"]["tone"])}</li>'
            for d in waiting[who]
        ) or f'<li class="sr-muted">{e(empty)}</li>'
        out.append(f'<div class="sr-queue-col"><h2>{e(head)} <span class="sr-n">{len(waiting[who])}</span></h2><ul>{items}</ul></div>')
    return f'<section class="sr-queue">{"".join(out)}</section>'


def _tile(name, docs, href, selected):
    kinds = [doc_kind(d["rel"], d["title"]) for d in docs]
    n = {k: kinds.count(k) for k in ("spec", "plan", "doc")}
    words = {"spec": "spec", "plan": "plan", "doc": "other doc" if n["spec"] or n["plan"] else "doc"}
    parts = [f"{n[k]} {words[k]}{'' if n[k] == 1 else 's'}" for k in n if n[k]]
    stages = [doc_stage(d["status"], d["state"]) for d in docs]
    pills = "".join(badge(f"{stages.count(s)} {s}", tone) for s, tone in STAGES if s in stages)
    todo = sum(d["state"]["waiting_on"] == "reviewer" for d in docs)
    current = ' aria-current="true"' if selected else ""
    label = e(name).replace("/", "/<wbr>")  # a long path breaks at its slashes
    return (
        f'<a class="sr-tile" href="{e(href)}"{current}>'
        f'<span class="sr-tile-name">{label}</span><span class="sr-sub">{" · ".join(parts)}</span>'
        f'<span class="sr-tile-n">{pills}</span>'
        + (f'<span class="sr-tile-todo">{todo} waiting on you</span>' if todo else "")
        + "</a>"
    )


def _tiles(rows, only):
    """One tile per project. A tile filters the page to its project; the selected one clears the filter."""
    tiles = [_tile(p, docs, "/" if p == only else f"/?project={quote(p, safe='')}", p == only) for p, docs in rows]
    if len(rows) > 1:
        tiles.insert(0, _tile("All projects", [d for _, docs in rows for d in docs], "/", only is None))
    return f'<nav class="sr-tiles" aria-label="Projects">{"".join(tiles)}</nav>'


def index_page(rows, only=None):
    """only: show just this project. A name that isn't in the list shows every project."""
    if only not in [p for p, _ in rows]:
        only = None
    shown = [r for r in rows if only in (None, r[0])]
    body = []
    for project, docs in shown:
        body.append(
            f'<h2>{e(project)}</h2><div class="sr-table"><table class="sr-index-t"><thead><tr><th>Document</th>'
            f"<th>Status</th><th>Review</th><th>Feedback</th><th>Last activity</th></tr></thead>"
            f'<tbody>{"".join(_row(d) for d in docs)}</tbody></table></div>'
        )
    empty = (
        f"<p>No documents registered yet. {e(agent(True))} registers one with "
        "<code>spec-review link &lt;file.md&gt;</code>.</p>"
    )
    if body:
        body[:0] = [_queue(shown), _tiles(rows, only)]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Spec review</title><link rel="stylesheet" href="/static/app.css"></head>
<body class="sr-index"><header class="sr-top"><a class="sr-home" href="/" title="Refresh">◧</a>
<div class="sr-head"><div class="sr-head-title">Spec review</div>
<div class="sr-head-path">Markdown specs and plans, rendered for review. Notes save as you type; {e(agent())} reads them back.</div></div></header>
<main class="sr-main sr-md">{"".join(body) or empty}</main></body></html>
"""


def message_page(title, text):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><link rel="stylesheet" href="/static/app.css"></head>
<body><header class="sr-top"><a class="sr-home" href="/">◧</a><div class="sr-head">
<div class="sr-head-title">{e(title)}</div></div></header>
<main class="sr-main sr-md"><p>{text}</p><p><a href="/">All registered documents</a></p></main></body></html>
"""
