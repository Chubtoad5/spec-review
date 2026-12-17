"""Review state, doc status and the index page. Run: python3 -m unittest discover -s tests

Uses a temp data dir and a temp $HOME, so the live registry and reviews are never touched.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "vendor")]
_TMP = tempfile.TemporaryDirectory()
os.environ["SPEC_REVIEW_DATA"] = str(Path(_TMP.name) / "data")

from specreview import render, server, store  # noqa: E402

store.HOME = Path(_TMP.name) / "home"

SPEC = """---
spec: 35
title: Effects
status: implemented
shipped_in: v0.0.0.21
---
# Spec 35 — Effects

## Open questions

- [ ] **Zoom?** Draft: 1.25.
"""
PLAN = "# 06 — Launch plan\n\n> **Status:** draft for owner approval, 2026-10-29. More text.\n\n## 1. Beats\n"
HEADED = "# Day-2 plan\n\nIntro.\n\n## Status\n\n`execution` <!-- one of: draft | execution -->\n\n- r1\n"


def put(rel, text):
    p = store.HOME / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    store.register(rel)
    return rel


def note(rel, text="change this"):
    store.apply_op(rel, {"op": "item", "id": "s~abc", "fields": {"note": text, "kind": "block"}})


def submit(rel, verdict):
    store.apply_op(rel, {"op": "verdict", "verdict": verdict})
    store.apply_op(rel, {"op": "submit"})


class ReviewState(unittest.TestCase):
    def setUp(self):
        self.rel = put(f"repo/docs/{self._testMethodName}.md", SPEC)

    def state(self):
        return store.review_state(store.load_review(self.rel))

    def test_new_doc_is_awaiting_review(self):
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"]), ("unreviewed", "you"))

    def test_notes_make_it_in_progress(self):
        note(self.rel)
        self.assertEqual(self.state()["key"], "in-progress")

    def test_submitted_waits_on_claude(self):
        note(self.rel)
        submit(self.rel, "approve-with-changes")
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"]), ("submitted", "claude"))

    def test_archived_approval_stays_approved(self):
        """The bug: after archive the index said 'not started · round N+1'."""
        note(self.rel)
        submit(self.rel, "approve-with-changes")
        store.archive(self.rel, "applied")
        r = store.load_review(self.rel)
        st = store.review_state(r)
        self.assertEqual(r["round"], 2)
        self.assertEqual((st["key"], st["label"], st["waiting_on"], st["round"]),
                         ("approved", "approved with changes", None, 1))
        self.assertEqual(store.feedback_counts(r), (1, {"notes": 1, "decisions": 0, "ticks": 0}))
        self.assertEqual(store.round_trail(r), [(1, "approve-with-changes")])

    def test_request_changes_then_archive_is_ready_for_re_review(self):
        note(self.rel)
        submit(self.rel, "request-changes")
        store.archive(self.rel, "applied r1")
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"], st["round"]), ("re-review", "you", 2))

    def test_comment_only_round_still_needs_a_decision(self):
        submit(self.rel, "comment")
        store.archive(self.rel, "noted")
        self.assertEqual(self.state()["waiting_on"], "you")

    def test_request_reopens_an_approved_doc(self):
        submit(self.rel, "approve")
        store.archive(self.rel, "approved as written")
        store.request(self.rel, "scope changed")
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"], st["detail"]), ("requested", "you", "scope changed"))
        store.archive(self.rel, "re-approved")  # the next round starts clean, not requested
        self.assertNotEqual(self.state()["key"], "requested")

    def test_archive_records_the_doc_sha(self):
        submit(self.rel, "approve")
        r = store.archive(self.rel, "ok")
        self.assertEqual(r["history"][-1]["md_sha"], store.file_sha(self.rel))

    def test_last_activity_is_the_newest_review_event(self):
        submit(self.rel, "approve")
        store.archive(self.rel, "ok")
        ts, what = store.last_activity(store.load_review(self.rel))
        self.assertTrue(ts)
        self.assertEqual(what, "round 1 applied")

    def test_changed_since_close_uses_the_content_hash(self):
        self.assertIsNone(store.changed_since_close(store.load_review(self.rel), self.rel))
        submit(self.rel, "approve")
        store.archive(self.rel, "ok")
        self.assertFalse(store.changed_since_close(store.load_review(self.rel), self.rel))
        p = store.abs_for(self.rel)
        p.write_text(p.read_text() + "\nAmended.\n")
        self.assertTrue(store.changed_since_close(store.load_review(self.rel), self.rel))


class DocStatus(unittest.TestCase):
    def status(self, text):
        fm, body = render.split_front_matter(text)
        return render.doc_status(fm, body)

    def test_front_matter_status_and_version(self):
        self.assertEqual(self.status(SPEC), {"label": "implemented", "tone": "done", "extra": "v0.0.0.21"})

    def test_bold_status_line(self):
        self.assertEqual(self.status(PLAN)["label"], "draft for owner approval")
        self.assertEqual(self.status(PLAN)["tone"], "warn")

    def test_bullet_status_line(self):
        doc = "# Spec\n\n- **Status:** **IMPLEMENTED** (2026-11-01, after review).\n- **Repos:** a, b.\n"
        self.assertEqual(self.status(doc), {"label": "IMPLEMENTED", "tone": "done", "extra": ""})

    def test_status_heading_with_code_token(self):
        self.assertEqual(self.status(HEADED), {"label": "execution", "tone": "info", "extra": ""})

    def test_no_status(self):
        self.assertIsNone(self.status("# Just a doc\n\nText.\n"))


class IndexPage(unittest.TestCase):
    def test_index_shows_status_and_true_review_state(self):
        rel = put("repo/docs/index-35.md", SPEC)
        put("repo/docs/index-06.md", PLAN)
        note(rel)
        submit(rel, "approve-with-changes")
        store.archive(rel, "applied")
        h = server.Handler._index(None)
        self.assertIn("Status</th>", h)
        self.assertIn("implemented", h)
        self.assertIn("v0.0.0.21", h)
        self.assertIn("approved with changes", h)
        self.assertNotIn("not started", h)
        self.assertIn("draft for owner approval", h)
        self.assertIn("Waiting on you", h)
        self.assertIn("round 1, applied", h)

    def test_index_icon_reloads_the_index(self):
        """The top-left icon on the index was a plain span, so clicking it did nothing."""
        h = server.Handler._index(None)
        self.assertIn('<a class="sr-home" href="/" title="Refresh">', h)
        self.assertNotIn('<span class="sr-home">', h)

    def test_doc_page_carries_state_and_history(self):
        rel = put("repo/docs/page-35.md", SPEC)
        submit(rel, "approve")
        store.archive(rel, "approved as written")
        r = store.load_review(rel)
        h = render.page(rel, render.render_doc(rel), r, store.file_sha(rel))
        self.assertIn('"key": "approved"', h)
        self.assertIn("Review history: 1 round closed", h)


if __name__ == "__main__":
    unittest.main()
