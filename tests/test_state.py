"""Review state, doc status and the index page. Run: python3 -m unittest (from the repo root)

Uses a temp data dir and a temp $HOME, so the live registry and reviews are never touched.
"""

import http.client
import json
import os
import sys
import tempfile
import threading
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
        self.assertEqual((st["key"], st["waiting_on"]), ("unreviewed", "reviewer"))

    def test_notes_make_it_in_progress(self):
        note(self.rel)
        self.assertEqual(self.state()["key"], "in-progress")

    def test_submitted_waits_on_the_agent(self):
        note(self.rel)
        submit(self.rel, "approve-with-changes")
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"]), ("submitted", "agent"))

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
        self.assertEqual((st["key"], st["waiting_on"], st["round"]), ("re-review", "reviewer", 2))

    def test_comment_only_round_still_needs_a_decision(self):
        submit(self.rel, "comment")
        store.archive(self.rel, "noted")
        self.assertEqual(self.state()["waiting_on"], "reviewer")

    def test_request_reopens_an_approved_doc(self):
        submit(self.rel, "approve")
        store.archive(self.rel, "approved as written")
        store.request(self.rel, "scope changed")
        st = self.state()
        self.assertEqual((st["key"], st["waiting_on"], st["detail"]), ("requested", "reviewer", "scope changed"))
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

    def test_words_for_finished_and_running_docs(self):
        for label, tone in (("released 2026-11-06 as v1", "done"), ("COMPLETED 2026-11-20", "done"),
                            ("In progress: phase 2", "info"), ("in-progress", "info"), ("in two parts", "muted"),
                            ("revision 3", "muted"), ("", "muted")):
            self.assertEqual(render.status_tone(label), tone, label)


class ProjectTiles(unittest.TestCase):
    def stage(self, label, review="unreviewed"):
        status = {"label": label, "tone": render.status_tone(label), "extra": ""} if label else None
        return render.doc_stage(status, {"key": review})

    def test_own_status_decides_the_stage(self):
        self.assertEqual(self.stage("draft for review", "approved"), "draft")
        self.assertEqual(self.stage("approved 2026-11-03"), "approved")
        self.assertEqual(self.stage("in progress"), "in progress")
        self.assertEqual(self.stage("implemented"), "done")
        self.assertEqual(self.stage("superseded", "approved"), "parked")

    def test_review_decides_without_a_known_status(self):
        for label in (None, "revision 3"):
            self.assertEqual(self.stage(label, "approved"), "approved")
            self.assertEqual(self.stage(label, "closed"), "done")
            self.assertEqual(self.stage(label), "draft")

    def test_kind_from_title_then_folder(self):
        for rel, title, kind in (
            ("r/docs/a.md", "Spec 35 — Effects", "spec"),
            ("r/docs/a.md", "Plan: back up", "plan"),
            ("r/specs/fixes/a.md", "Effects", "spec"),
            ("r/docs/plans/a.md", "Planning ahead", "plan"),
            ("r/specs/a.md", "Report 2026-11-15 — Spec 10", "doc"),
            ("r/docs/a.md", None, "doc"),
        ):
            self.assertEqual(render.doc_kind(rel, title), kind, (rel, title))

    def index(self, query=""):
        h = server.Handler._index(None, query or None)
        queue, rest = h.split('<nav class="sr-tiles"', 1)
        tiles, table = rest.split("</nav>", 1)
        self.assertIn("Waiting on you", queue)
        return tiles, queue + table

    def test_tiles_count_and_filter(self):
        put("tile & one/docs/specs/1.md", "# Spec 1 — First\n\n**Status:** released\n")
        put("tile & one/docs/plans/1.md", "# Plan 1 — Second\n\n**Status:** draft\n")
        put("tile-two/docs/specs/1.md", "# Spec 1 — Third\n\n**Status:** in progress\n")
        tiles, rest = self.index()
        self.assertIn('href="/?project=tile%20%26%20one"', tiles)
        one = tiles.split("tile &amp; one</span>")[1].split("</a>")[0]
        for text in ("1 spec · 1 plan", "1 draft", "1 done", "2 waiting on you"):
            self.assertIn(text, one)
        self.assertNotIn("in progress", one)
        self.assertIn("First", rest)
        self.assertIn("Third", rest)

        tiles, rest = self.index("tile & one")
        self.assertIn("tile-two", tiles)  # every project keeps its tile
        self.assertEqual(tiles.count("aria-current"), 1)
        self.assertIn('href="/" aria-current="true"><span class="sr-tile-name">tile &amp; one<', tiles)
        self.assertIn("First", rest)
        self.assertNotIn("Third", rest)

    def test_unknown_project_shows_everything(self):
        put("tile-two/docs/specs/1.md", "# Spec 1 — Third\n")
        tiles, rest = self.index("<gone>")
        self.assertIn("Third", rest)
        self.assertNotIn("gone", tiles + rest)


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


class HostCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rel = put("repo/docs/host.md", SPEC)
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.srv.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, host, method="GET", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        body = json.dumps({"op": "general", "text": "hi"}) if method == "POST" else None
        path = f"/api/review/{self.rel}"
        c.request(method, path, body, {"Host": host, "Content-Type": "application/json", **headers})
        status = c.getresponse().status
        c.close()
        return status

    def test_local_names_and_addresses_are_served(self):
        for host in ("localhost:8770", "127.0.0.1:8770", "[::1]:8770", "10.0.0.5:8770"):
            self.assertEqual(self.call(host), 200, host)

    def test_other_host_names_are_refused(self):
        for host in ("evil.example:8770", "localhost.evil.example", "127.0.0.1.evil.example", ""):
            self.assertEqual(self.call(host), 421, host)
            self.assertEqual(self.call(host, "POST"), 421, host)

    def test_base_url_host_is_served(self):
        store.CONFIG.write_text('{"base_url": "http://myhost:8770"}')
        self.addCleanup(store.CONFIG.unlink)
        self.assertEqual(self.call("myhost:8770"), 200)

    def test_project_in_the_address_filters_the_index(self):
        put("addr & x/docs/specs/1.md", "# Spec 1 — Kept\n")
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        c.request("GET", "/?project=addr%20%26%20x")
        h = c.getresponse().read().decode()
        c.close()
        self.assertIn("Spec 1 — Kept</a>", h)
        self.assertNotIn(f'href="/view/{self.rel}"', h)

    def test_post_from_another_origin_is_refused(self):
        self.assertEqual(self.call("localhost:8770", "POST", Origin="http://evil.example"), 403)
        self.assertEqual(self.call("localhost:8770", "POST", Origin="null"), 403)
        self.assertEqual(self.call("localhost:8770", "POST", Origin="http://localhost:8770"), 200)


if __name__ == "__main__":
    unittest.main()
