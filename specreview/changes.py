"""What changed in a doc since the reviewer last submitted.

`snapshot` records hashes of the doc's sections and blocks when a review is submitted. `mark` compares a later
version with that record and tags what differs, for the contents list and the text. Only hashes are kept, so it
can say that something changed but not what it said before.
"""

import hashlib
import re

from .questions import HEAD_RE, inline_text

MAX_LEVEL = 3  # smaller headings count as part of the section they're in
# Review bookkeeping rather than content: questions, decisions and "Round 2". They change every round by design,
# so marking them, or anything under them, would hide the changes that matter.
RECORD_RE = re.compile(r"^[\d.)\s]*(decisions?\b|(review )?round \d+(\s+(questions|decisions)\b.*)?\s*$)", re.I)


def _hash(text):
    return hashlib.sha1(" ".join(text.split()).encode("utf-8")).hexdigest()[:10]


def _raw(tok):
    """All inline content, including a task's checkbox, so ticking a box counts as a change."""
    return "".join(c.content or " " for c in tok.children or [])


def _scan(tokens):
    """({section id: (heading token, [block hashes])}, [(section id, token to mark, hash)])"""
    sections, blocks = {"": (None, [])}, []
    section, stack, row = "", [], None

    def add(tok, text):
        h = _hash(text)
        sections[section][1].append(h)
        blocks.append((section, tok, h))

    for tok in tokens:
        if tok.type == "tr_open":
            row = []
        elif tok.type == "tr_close":
            add(stack[-1], " | ".join(row))
            row = None
        elif tok.type == "heading_open" and int(tok.tag[1]) <= MAX_LEVEL:
            section = tok.attrGet("id") or ""
            sections.setdefault(section, (tok, []))
        elif tok.type in ("fence", "code_block"):
            add(tok, tok.content)
        elif tok.type == "inline" and row is not None:
            row.append(_raw(tok))
        elif tok.type == "inline":
            holder = stack[-1]
            if holder.hidden:  # a paragraph in a tight list has no tag of its own
                holder = next(t for t in reversed(stack) if t.type == "list_item_open")
            if not (holder.type == "heading_open" and int(holder.tag[1]) <= MAX_LEVEL):
                add(holder, _raw(tok))
        if tok.nesting == 1:
            stack.append(tok)
        elif tok.nesting == -1:
            stack.pop()
    return sections, blocks


def _record_sections(tokens):
    """Ids of the question and decision sections, with the sections under them."""
    out, inside = set(), 0
    for i, tok in enumerate(tokens):
        if tok.type != "heading_open" or int(tok.tag[1]) > MAX_LEVEL:
            continue
        level, label = int(tok.tag[1]), inline_text(tokens[i + 1]).strip()
        if inside and level <= inside:
            inside = 0
        if not inside and level > 1 and (HEAD_RE.search(label) or RECORD_RE.search(label)):
            inside = level
        if inside:
            out.add(tok.attrGet("id"))
    return out


def snapshot(tokens):
    sections, blocks = _scan(tokens)
    return {
        "sections": {sid: _hash(" ".join(hashes)) for sid, (_, hashes) in sections.items()},
        "blocks": sorted({h for _, _, h in blocks}),
    }


def last_seen(history):
    """The snapshot from the last submitted round, or None."""
    return next((h["seen"] for h in reversed(history) if h.get("seen")), None)


def mark(tokens, seen):
    """Tag new and changed sections of content, and changed blocks. Returns {section id: "new" | "changed"}."""
    if not seen:
        return {}
    sections, blocks = _scan(tokens)
    status, skip = {}, _record_sections(tokens)
    for sid, (heading, hashes) in sections.items():
        if sid in skip:
            continue
        if sid not in seen["sections"]:
            status[sid] = "new"
        elif _hash(" ".join(hashes)) != seen["sections"][sid]:
            status[sid] = "changed"
        if heading and sid in status:
            heading.attrSet("data-status", status[sid])
    known = set(seen["blocks"])
    for sid, tok, h in blocks:
        if h not in known and status.get(sid) == "changed":  # a new section is tagged once, on its heading
            tok.attrSet("data-changed", "1")
    return status
