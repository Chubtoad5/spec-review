"""spec-review CLI — what your coding agent (or you) runs on the machine with the docs.

  spec-review link FILE...        register docs for review, print their links (idempotent)
  spec-review link -r -m WHY FILE ask for another round on a doc whose last round is closed
  spec-review check FILE...       list a doc's questions and anything wrong with them
  spec-review drafts PROJECT      print (and create) the folder for docs a project has no place for
  spec-review unlink FILE...      stop serving docs (review state is kept)
  spec-review list                every registered doc + review status
  spec-review pending             docs with unapplied feedback (submitted or in progress)
  spec-review feedback FILE       the review as Markdown (--json for raw state)
  spec-review archive FILE -m MSG close the round after applying it (commits it; the page shows MSG)
  spec-review serve               run the HTTP server (systemd runs this)
"""

import argparse
import json
import sys
import textwrap

from . import __version__, questions, render, store

VERDICT_TEXT = {
    "approve": "APPROVE — ship it as written",
    "approve-with-changes": "APPROVE WITH CHANGES — apply the notes, no re-review needed",
    "request-changes": "REQUEST CHANGES — apply the notes, then the reviewer looks again",
    "comment": "COMMENTS ONLY — no decision yet",
    None: "none given",
}


def _title(rel):
    return render.doc_info(rel)["title"]


def _status_line(r):
    if r["status"] == "submitted":
        s = f"SUBMITTED {r['submitted_at']}"
        if r.get("edited_after_submit"):
            s += " (edited after submit)"
        return s
    return "IN PROGRESS (not submitted yet)" if store.has_feedback(r) else "no feedback yet"


def _check(rel):
    """Print what the page will show for a doc's questions. Returns the number of errors."""
    _, _, qs, problems = render.parse_doc(rel)
    if not _title(rel):
        problems.insert(0, ("warning", "no # heading, so the page is titled with the file name"))
    if qs:
        settled = sum(q.settled for q in qs)
        print(f"    {len(qs)} question{'s' if len(qs) != 1 else ''}" + (f", {settled} already decided" if settled else ""))
    for severity, text in problems:
        print(f"    {severity}: {text}")
    return sum(severity == "error" for severity, _ in problems)


def cmd_check(args):
    errors = 0
    for f in args.files:
        rel = store.rel_for(f)
        print(f"~/{rel}")
        errors += _check(rel)
    return 1 if errors else 0


def cmd_drafts(args):
    print(store.drafts_dir(args.project))


def cmd_link(args):
    for f in args.files:
        rel = store.rel_for(f)
        store.register(rel, _title(rel))
        if args.request:
            store.request(rel, args.message or "")
        print(store.view_url(rel))
        _check(rel)
        if args.request:
            print(f"    review requested (round {store.load_review(rel)['round']})")


def cmd_unlink(args):
    for f in args.files:
        rel = store.rel_for(f)
        store.unregister(rel)
        print(f"unlinked ~/{rel}")


def _rows(only_pending=False):
    for rel in sorted(store.registry()):
        r = store.load_review(rel)
        if only_pending and not store.has_feedback(r):
            continue
        c = store.counts(r)
        yield rel, r, c


def cmd_list(args, only_pending=False):
    rows = list(_rows(only_pending))
    if not rows:
        print("nothing pending" if only_pending else "no registered docs")
        return
    for rel, r, c in rows:
        ds = render.doc_info(rel)["status"]
        st = store.review_state(r)
        doc = f"{ds['label']}{' ' + ds['extra'] if ds['extra'] else ''}" if ds else "no status line"
        trail = render.trail_text(store.round_trail(r))
        print(f"~/{rel}")
        print(f"    doc: {doc} · review: {st['label']} (round {st['round']})"
              f" · waiting on: {st['waiting_on'] or 'nobody'}")
        if trail:
            print(f"    rounds: {trail}")
        if store.has_feedback(r):
            print(f"    open round {r['round']}: {_status_line(r)} · {c['notes']} notes, "
                  f"{c['decisions']} answers, {c['ticks']} checkbox changes · verdict {r.get('verdict') or '-'}")
        print(f"    {store.view_url(rel)}")


def _quote(text, width=100):
    text = " ".join(text.split())
    if len(text) > 240:
        text = text[:237] + "…"
    return "\n".join("> " + line for line in textwrap.wrap(text, width) or [""])


def _indent(text):
    return "\n".join(("    " + line) if line.strip() else "" for line in text.strip().splitlines())


def _answer(it, q):
    """One line for how a question was answered. q is the question as it stands now, or None."""
    if it.get("choice"):
        if q and it["choice"] not in q.options:
            how = "no longer an option in the doc"
        elif q and q.proposed:
            how = "the proposed option" if it["choice"] == q.proposed else f"not the proposed option, {q.proposed}"
        else:
            how = ""
        return f"CHOSE: {it['choice']}" + (f" ({how})" if how else "")
    if it.get("decision") == "unsure":
        return "NOT SURE: discuss this before acting on it"
    if it.get("decision") == "disagree":
        return "NONE OF THE OPTIONS" if q and q.options else "DISAGREE"
    if it.get("decision") == "agree":
        return "AGREE with the draft"
    return "Answered in a note"


def feedback_md(rel):
    r = store.load_review(rel)
    sha = store.file_sha(rel) if store.abs_for(rel).is_file() else None
    items = sorted(r["items"].items(), key=lambda kv: (kv[1].get("order", 1 << 30), kv[0]))
    stale = [iid for iid, it in items if sha and it.get("md_sha") and it["md_sha"] != sha]
    out = [
        f"# Review feedback — {_title(rel) or rel}",
        "",
        f"- file: `~/{rel}` (current sha {sha or 'MISSING'})",
        f"- round {r['round']} · {_status_line(r)}",
        f"- review state: {store.review_state(r)['label']}"
        + (f" · rounds: {render.trail_text(store.round_trail(r))}" if store.round_trail(r) else ""),
        f"- verdict: {VERDICT_TEXT.get(r.get('verdict'), r.get('verdict'))}",
    ]
    if stale:
        out.append(
            f"- {len(stale)} item(s) were written against an older version of the file — "
            "check their excerpts still match"
        )
    if r.get("general", "").strip():
        out += ["", "## Overall feedback", "", r["general"].strip()]

    qs = render.parse_doc(rel)[2] if sha else []
    by_item = {questions.item_for(q, r["items"])[0]: q for q in qs}
    answers = [(i, it) for i, it in items if it.get("kind") == "question"]
    if answers:
        out += ["", "## Answers to open questions", ""]
        for iid, it in answers:
            out.append(f"- **{_answer(it, by_item.get(iid))}** — {it.get('section', '')}")
            out.append(_indent(_quote(it.get("excerpt", ""))))
            if (it.get("note") or "").strip():
                out.append(_indent("Note: " + it["note"].strip()))
            if iid in stale:
                out.append("    _(written against an older version)_")

    skipped = questions.unanswered(qs, r["items"]) if store.has_feedback(r) else []
    if skipped:
        out += ["", "## Unanswered questions", ""]
        out += [f"- {q.short}" for q in skipped]

    ticks = [
        (i, it)
        for i, it in items
        if it.get("kind") != "question"
        and it.get("checked") is not None
        and it.get("checked") != it.get("md_checked")
    ]
    if ticks:
        out += ["", "## Checkbox changes (apply to the .md)", ""]
        for iid, it in ticks:
            box = "[x]" if it["checked"] else "[ ]"
            was = "[x]" if it.get("md_checked") else "[ ]"
            out.append(f"- {box} (was {was}) — {it.get('section', '')}")
            out.append(_indent(_quote(it.get("excerpt", ""))))

    notes = [
        (i, it) for i, it in items if it.get("kind") != "question" and (it.get("note") or "").strip()
    ]
    if notes:
        out += ["", "## Notes (document order)"]
        section = None
        for iid, it in notes:
            if it.get("section") != section:
                section = it.get("section")
                out += ["", f"### {section or '(top)'}"]
            out += ["", _quote(it.get("excerpt", "")), "", it["note"].strip()]
            if iid in stale:
                out.append("_(written against an older version)_")
    if not store.has_feedback(r):
        out += ["", "_No feedback in this round yet._"]
    if r.get("history"):
        last = r["history"][-1]
        out += ["", f"_Previous round {last['round']} archived {last['archived_at']}: {last.get('message') or '-'}_"]
    return "\n".join(out) + "\n"


def cmd_feedback(args):
    rel = store.rel_for(args.file)
    if args.json:
        print(json.dumps(store.load_review(rel), indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(feedback_md(rel))


def cmd_archive(args):
    rel = store.rel_for(args.file)
    r = store.archive(rel, args.message or "")
    print(f"archived; ~/{rel} is now on round {r['round']}")
    if not args.no_commit:
        print(store.commit_round(rel, r))


def cmd_serve(args):
    from . import server

    server.serve(args.bind, args.port)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="spec-review", description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", action="version", version=f"spec-review {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("link", help="register docs, print links")
    p.add_argument("files", nargs="+")
    p.add_argument("-r", "--request", action="store_true",
                   help="ask the reviewer for another round (e.g. a material change after approval)")
    p.add_argument("-m", "--message", default="", help="with --request: what changed, shown on the page")
    p.set_defaults(fn=cmd_link)
    p = sub.add_parser("check", help="check a doc's questions before linking it")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("drafts", help="print the folder for a project's drafts")
    p.add_argument("project")
    p.set_defaults(fn=cmd_drafts)
    p = sub.add_parser("unlink", help="stop serving docs")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_unlink)
    sub.add_parser("list", help="all registered docs").set_defaults(fn=cmd_list)
    sub.add_parser("pending", help="docs with feedback to apply").set_defaults(
        fn=lambda a: cmd_list(a, only_pending=True)
    )
    p = sub.add_parser("feedback", help="print a doc's review")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_feedback)
    p = sub.add_parser("archive", help="close the round after applying feedback")
    p.add_argument("file")
    p.add_argument("-m", "--message", default="")
    p.add_argument("--no-commit", action="store_true", help="don't commit the round to the repo")
    p.set_defaults(fn=cmd_archive)
    p = sub.add_parser("serve", help="run the HTTP server")
    p.add_argument("--bind", default="127.0.0.1", help="0.0.0.0 serves the LAN; there is no login")
    p.add_argument("--port", type=int, default=store.DEFAULT_PORT)
    p.set_defaults(fn=cmd_serve)
    args = ap.parse_args(argv)
    try:
        return args.fn(args) or 0
    except store.StoreError as exc:
        print(f"spec-review: {exc}", file=sys.stderr)
        return 2
