"""Finds the open questions in a parsed doc. The page, `feedback` and `check` all use this one list.

A question is a task-list item under a question heading (see HEAD_RE). It can offer options:

    - [ ] **Q1: Retention.** How long do we keep backups?
      - (x) 14 days          <- the proposed answer
      - ( ) 90 days

Only items that start with ( ) or (x) are options, so ordinary sub-bullets stay ordinary text.
A ticked question (`- [x]`) is settled: it no longer needs an answer.
"""

import hashlib
import re
from dataclasses import dataclass, field

HEAD_RE = re.compile(r"\bopen questions?\b|^[\d.)\s]*questions?(\s+for\b.*)?\s*:?\s*$", re.I)
OPTION_RE = re.compile(r"^\s*\(([ xX])\)\s+")
MAX_HEADING = 3
MAX_LABEL = 200
LISTS = ("bullet_list_open", "ordered_list_open")


@dataclass
class Question:
    key: str
    text: str
    section: str
    settled: bool = False
    options: list = field(default_factory=list)  # labels, in document order
    proposed: str | None = None

    @property
    def short(self):
        return self.text if len(self.text) <= 90 else self.text[:89].rstrip() + "…"


def inline_text(tok):
    out = []
    for c in tok.children or []:
        if c.type in ("text", "code_inline"):
            out.append(c.content)
        elif c.type in ("softbreak", "hardbreak"):
            out.append(" ")
    return "".join(out)


def _close(tokens, i):
    """Index of the token that closes the block opened at i."""
    want, level = tokens[i].type.replace("_open", "_close"), tokens[i].level
    return next(j for j in range(i + 1, len(tokens)) if tokens[j].type == want and tokens[j].level == level)


def _own_text(tokens, i, end):
    """A list item's text without its nested lists, whitespace collapsed (as the page computes it)."""
    parts, j = [], i + 1
    while j < end:
        tok = tokens[j]
        if tok.type in LISTS:
            j = _close(tokens, j)
        elif tok.type == "inline":
            parts.append(inline_text(tok))
        elif tok.type in ("fence", "code_block"):
            parts.append(tok.content)
        j += 1
    return " ".join(" ".join(parts).split())


def _first_inline(tokens, i, end):
    for j in range(i + 1, end):
        if tokens[j].type in LISTS:
            return None
        if tokens[j].type == "inline":
            return tokens[j]
    return None


def _is_task(tok):
    return "task-list-item" in (tok.attrGet("class") or "").split()


def _read_options(tokens, i, end, q, problems):
    """Turn the marked items in lists directly under question i into options."""
    unmarked = proposed = 0
    level = tokens[i].level
    for j in range(i + 1, end):
        tok = tokens[j]
        if tok.type != "list_item_open" or tok.level != level + 2:
            continue
        stop = _close(tokens, j)
        head = _first_inline(tokens, j, stop)
        first = next((c for c in (head.children or []) if c.type == "text"), None) if head else None
        m = OPTION_RE.match(first.content) if first and head.children[0] is first else None
        if not m:
            unmarked += 1
            continue
        first.content = first.content[m.end() :]
        label = _own_text(tokens, j, stop)[:MAX_LABEL]
        if label in q.options:
            problems.append(("error", f"two options have the same text ({label}): {q.short}"))
        q.options.append(label)
        tok.attrSet("data-opt", label)
        if m.group(1) != " ":
            proposed += 1
            q.proposed = q.proposed or label
            tok.attrSet("data-proposed", "1")
    if not q.options:
        return
    if len(q.options) == 1:
        problems.append(("warning", f"only one option: {q.short}"))
    if unmarked:
        problems.append(("warning", f"{unmarked} item(s) beside the options don't start with ( ) or (x): {q.short}"))
    if proposed > 1:
        problems.append(("error", f"{proposed} options are marked (x); mark only the one you propose: {q.short}"))
    elif not proposed:
        problems.append(("warning", f"no option is marked (x) as the proposed answer: {q.short}"))


def annotate(tokens):
    """Find the questions, and mark their list items (data-q, data-opt) for the page.

    Returns (questions, problems); problems are (severity, message) pairs.
    """
    questions, problems, seen = [], [], {}
    section, inside = "", 0  # inside = level of the question heading we're under, or 0
    plain = 0

    def end_section():
        if inside and plain:
            problems.append(("warning", f"{plain} list item(s) under “{section}” get no buttons; start each with - [ ]"))

        decided = [q for q in questions if q.section == section and q.settled]
        if inside and decided and any(q.section == section and not q.settled for q in questions):
            problems.append(("warning", f"{len(decided)} decided question(s) under “{section}”; move them to Decisions"))

    for i, tok in enumerate(tokens):
        if tok.type == "heading_open":
            level, label = int(tok.tag[1]), inline_text(tokens[i + 1]).strip()
            if HEAD_RE.search(label) and level <= MAX_HEADING:
                end_section()
                section, inside, plain = label, level, 0
            elif inside and (level <= inside or inside == 1):
                end_section()
                inside, plain = 0, 0
            elif HEAD_RE.search(label) and not inside:
                problems.append(("warning", f"“{label}” is a level {level} heading; questions need level 1 to 3"))
        elif tok.type == "list_item_open" and inside and tok.attrGet("data-opt") is None:
            if not _is_task(tok):
                plain += tok.level == 1
                continue
            end = _close(tokens, i)
            text = _own_text(tokens, i, end)
            if not text:
                continue
            base = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
            seen[base] = seen.get(base, 0) + 1
            q = Question(base if seen[base] == 1 else f"{base}.{seen[base]}", text, section)
            if seen[base] == 2:
                problems.append(("warning", f"asked more than once: {q.short}"))
            head = _first_inline(tokens, i, end)
            q.settled = any(c.type == "html_inline" and "checked=" in c.content for c in (head.children if head else []))
            tok.attrSet("data-q", q.key)
            _read_options(tokens, i, end, q, problems)
            questions.append(q)
    end_section()
    return questions, problems


def item_for(q, items):
    """(id, item) holding the answer to q, or (None, None).

    Items saved before questions had keys are matched on their excerpt instead.
    """
    for iid, it in items.items():
        if it.get("key") == q.key:
            return iid, it
    if "." not in q.key:
        for iid, it in items.items():
            if it.get("kind") == "question" and not it.get("key"):
                if " ".join((it.get("excerpt") or "").split())[:MAX_LABEL] == q.text[:MAX_LABEL]:
                    return iid, it
    return None, None


def is_answered(item):
    return bool(item and (item.get("decision") or item.get("choice") or (item.get("note") or "").strip()))


def answer_text(item, q=None):
    """The answer as the page words it, without the note."""
    if item.get("choice"):
        return item["choice"]
    if item.get("decision") == "disagree" and q and q.options:
        return "None of these"
    return {"agree": "Agree", "disagree": "Disagree", "unsure": "Not sure"}.get(item.get("decision"), "")


def earlier(questions, history, seen):
    """{key: {"round", "answer", "note", "new"}} from the closed rounds, for questions with something to show.

    "new" means the question wasn't in the doc when the last round was submitted (seen is its snapshot, or None).
    """
    out = {}
    for q in questions:
        for h in reversed(history):
            it = item_for(q, h.get("items") or {})[1]
            if is_answered(it):
                note = (it.get("note") or "").strip()
                out[q.key] = {"round": h["round"], "answer": answer_text(it, q), "note": note, "new": False}
                break
        else:
            if seen and q.key not in seen["questions"]:
                out[q.key] = {"round": None, "answer": "", "note": "", "new": True}
    return out


def unanswered(questions, items):
    return [q for q in questions if not q.settled and not is_answered(item_for(q, items)[1])]
