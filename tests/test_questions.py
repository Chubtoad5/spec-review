"""Question parsing, `check`, answers in `feedback`, and project names."""

import contextlib
import io
import os
import unittest
from unittest import mock

from tests.test_state import note, put, submit
from specreview import __version__, changes, cli, questions, render, server, store

DOC = """# Plan

- [ ] an ordinary task

## Open questions

- [ ] **Q1: Keep?** How long do we
  keep `copies`?
  - (x) 14 daily: *safe*
  - ( ) 7 daily
- [ ] **Q2: Email.** Send one.
  - background, not an option
- [x] **Q3: Time.** 02:00.

### More

- [ ] Q4 in a group

## After

- [ ] not a question
"""


def parse(text):
    return questions.annotate(render.MD.parse(text))


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


class Parsing(unittest.TestCase):
    def test_finds_questions_options_and_settled(self):
        qs, problems = parse(DOC)
        self.assertEqual([q.text for q in qs], [
            "Q1: Keep? How long do we keep copies?", "Q2: Email. Send one.", "Q3: Time. 02:00.", "Q4 in a group"])
        self.assertEqual(qs[0].options, ["14 daily: safe", "7 daily"])
        self.assertEqual(qs[0].proposed, "14 daily: safe")
        self.assertEqual([q.options for q in qs[1:]], [[], [], []])
        self.assertEqual([q.settled for q in qs], [False, False, True, False])
        self.assertEqual(problems, [("warning", "1 decided question(s) under “Open questions”; move them to Decisions")])

    def test_question_headings(self):
        for text, want in (("Open questions", 1), ("7. Open Questions for review", 1), ("Questions", 1),
                           ("3. Questions for you", 1), ("Questions we answered", 0), ("Tasks", 0)):
            self.assertEqual(len(parse(f"## {text}\n\n- [ ] a\n")[0]), want, text)

    def test_a_title_about_questions_does_not_claim_the_whole_doc(self):
        self.assertEqual(parse("# Open questions on X\n\n## Tasks\n\n- [ ] a\n")[0], [])

    def test_options_do_not_change_a_question_key(self):
        a = parse("## Questions\n\n- [ ] Which?\n  - (x) a\n  - ( ) b\n")[0][0]
        b = parse("## Questions\n\n- [ ] Which?\n  - ( ) a\n  - (x) c\n")[0][0]
        self.assertEqual(a.key, b.key)

    def test_problems(self):
        def found(body, head="## Open questions"):
            return [(s, t.split(":")[0]) for s, t in parse(f"{head}\n\n{body}\n")[1]]
        self.assertEqual(found("- [ ] a\n  - (x) 1\n  - (x) 2")[0][0], "error")
        self.assertEqual(found("- [ ] a\n  - (x) 1\n  - ( ) 1")[0][0], "error")
        self.assertIn("no option is marked", found("- [ ] a\n  - ( ) 1\n  - ( ) 2")[0][1])
        self.assertIn("only one option", found("- [ ] a\n  - (x) 1")[0][1])
        self.assertIn("get no buttons", found("- a\n- b")[0][1])
        self.assertIn("asked more than once", found("- [ ] a\n- [ ] a")[0][1])
        self.assertIn("level 4", found("- [ ] a", "#### Open questions")[0][1])

    def test_page_marks_questions_and_options(self):
        h = render.render_doc(put("repo/q/page.md", DOC))["html"]
        self.assertEqual(h.count("data-q="), 4)
        self.assertEqual(h.count("data-opt="), 2)
        self.assertEqual(h.count("data-proposed="), 1)
        self.assertNotIn("(x)", h)


class Answers(unittest.TestCase):
    def setUp(self):
        self.rel = put(f"repo/q/{self._testMethodName}.md", DOC)
        self.qs = render.parse_doc(self.rel)[2]

    def reply(self, n, **fields):
        fields = {"kind": "question", "key": self.qs[n].key, "excerpt": self.qs[n].text, **fields}
        store.apply_op(self.rel, {"op": "item", "id": f"s~{n}", "fields": fields})

    def test_feedback_lists_answers_and_skipped_questions(self):
        self.reply(0, choice="7 daily")
        self.reply(3, decision="unsure")
        out = cli.feedback_md(self.rel)
        self.assertIn("CHOSE: 7 daily (not the proposed option, 14 daily: safe)", out)
        self.assertIn("NOT SURE", out)
        skipped = out.split("## Unanswered questions")[1]
        self.assertIn("Q2", skipped)
        self.assertNotIn("Q3", skipped, "a settled question needs no answer")

    def test_other_answers(self):
        self.reply(0, decision="disagree")
        self.assertIn("NONE OF THE OPTIONS", cli.feedback_md(self.rel))
        self.reply(0, decision=None, choice="30 daily")
        self.assertIn("no longer an option", cli.feedback_md(self.rel))
        self.reply(0, choice="14 daily: safe")
        self.assertIn("(the proposed option)", cli.feedback_md(self.rel))

    def test_a_note_counts_as_an_answer(self):
        self.reply(1, note="text me instead")
        self.assertNotIn("Q2", cli.feedback_md(self.rel).split("## Unanswered questions")[1])

    def test_answers_saved_before_keys_still_match(self):
        self.reply(1, decision="agree")
        item = store.load_review(self.rel)["items"]["s~1"]
        del item["key"]
        self.assertEqual(questions.item_for(self.qs[1], {"s~1": item})[0], "s~1")

    def test_clearing_a_choice_removes_the_item(self):
        self.reply(0, choice="7 daily")
        self.assertEqual(store.counts(store.load_review(self.rel))["decisions"], 1)
        self.reply(0, choice=None)
        self.assertEqual(store.load_review(self.rel)["items"], {})

    def test_no_unanswered_list_before_any_feedback(self):
        self.assertNotIn("Unanswered", cli.feedback_md(self.rel))


class LaterRounds(unittest.TestCase):
    def test_earlier_answers(self):
        rel = put("repo/q/rounds.md", DOC)
        qs = render.parse_doc(rel)[2]
        for n, fields in ((0, {"choice": "7 daily", "note": "for now"}), (1, {"decision": "disagree"})):
            store.apply_op(rel, {"op": "item", "id": f"s~{n}", "fields": {"kind": "question", "key": qs[n].key, **fields}})
        store.apply_op(rel, {"op": "submit"}, seen=changes.snapshot(render.parse_doc(rel)[1]))
        store.abs_for(rel).write_text(DOC.replace("### More", "- [ ] Q5 is new\n\n### More"), encoding="utf-8")
        r = store.archive(rel, "applied")
        self.assertNotIn("seen", r, "the next round records its own")
        qs = render.parse_doc(rel)[2]
        got = {q.text[:2]: questions.earlier(qs, r["history"]).get(q.key) for q in qs}
        self.assertEqual(got["Q1"], {"round": 1, "answer": "7 daily", "note": "for now"})
        self.assertEqual(got["Q2"]["answer"], "Disagree")
        self.assertIsNone(got["Q4"], "asked before, never answered")
        self.assertIsNone(got["Q5"])
        h = render.page(rel, render.render_doc(rel), r, "x")
        self.assertIn("<div>7 daily: for now</div>", h)


class Changes(unittest.TestCase):
    BASE = "# T\n\nintro\n\n## A\n\none\n\n- x\n- y\n\n## B\n\n| h |\n|---|\n| 1 |\n| 2 |\n\n```\ncode\n```\n\n## C\n\n- [ ] t\n"

    def diff(self, new):
        fm = render.MD.parse(self.BASE)
        questions.annotate(fm)
        seen = changes.snapshot(fm)
        tokens = render.MD.parse(new)
        questions.annotate(tokens)
        status = changes.mark(tokens, seen)
        return status, render.MD.renderer.render(tokens, render.MD.options, {})

    def test_same_doc_has_no_marks(self):
        status, h = self.diff(self.BASE)
        self.assertEqual(status, {})
        self.assertNotIn("data-changed", h)

    def test_only_the_edited_block_is_marked(self):
        status, h = self.diff(self.BASE.replace("- y", "- z").replace("| 2 |", "| 3 |"))
        self.assertEqual(status, {"a": "changed", "b": "changed"})
        self.assertIn('<li data-changed="1">z</li>', h)
        self.assertIn('<tr data-changed="1">\n<td>3</td>', h)
        self.assertEqual(h.count("data-changed"), 2)

    def test_new_section_code_and_ticks(self):
        status, h = self.diff(self.BASE.replace("code", "new code").replace("[ ]", "[x]") + "\n## D\n\nnew text\n")
        self.assertEqual(status, {"b": "changed", "c": "changed", "d": "new"})
        self.assertIn('data-status="new">D', h)
        self.assertNotIn('<p data-changed="1">new text', h)

    def test_moved_text_and_removed_text(self):
        status, h = self.diff(self.BASE.replace("one\n\n", "").replace("## C\n", "## C\n\none\n"))
        self.assertEqual(status, {"a": "changed", "c": "changed"})
        self.assertNotIn("data-changed", h)

    def test_questions_and_decisions_are_never_marked(self):
        extra = ("\n## Open questions, round 2\n\n- [ ] q\n\n## Decisions\n\n- d\n\n### Round 1\n\n- e\n\n"
                 "## Decisions (review round 3, 2026-01-01)\n\n- f\n\n## Round 1 questions (decided)\n\n- g\n")
        status, h = self.diff(self.BASE + extra)
        self.assertEqual(status, {})
        self.assertNotIn("data-changed", h)
        self.assertNotIn("data-status", h)

    def test_content_that_mentions_a_decision_is_still_marked(self):
        extra = "\n## Decisions\n\n- d\n\n## 7. Old runs (decided in R1)\n\nx\n\n## Round trips\n\ny\n"
        self.assertEqual(sorted(self.diff(self.BASE + extra)[0].values()), ["new", "new"])

    def test_small_headings_count_towards_their_section(self):
        self.assertEqual(self.diff(self.BASE.replace("- y", "- y\n\n#### deep\n\nmore"))[0], {"a": "changed"})

    def test_every_kind_of_markdown_is_handled(self):
        text = "> quote\n>\n> - a\n>   - b\n\n1. x\n\n   para\n\n       indented\n\n***\n\nTitle\n===\n\n- [ ] a\n\n  b\n\n[l]: http://x\n"
        tokens = render.MD.parse(text)
        self.assertEqual(changes.mark(tokens, changes.snapshot(tokens)), {})

    def test_only_the_latest_snapshot_is_kept(self):
        rel = put("repo/q/snap.md", DOC)
        for _ in range(2):
            store.apply_op(rel, {"op": "submit"}, seen=changes.snapshot(render.parse_doc(rel)[1]))
            store.archive(rel, "x")
        r = store.archive(rel, "closed without a review")
        self.assertEqual(["seen" in h for h in r["history"]], [False, True, False])
        self.assertTrue(changes.last_seen(r["history"]))


class Commands(unittest.TestCase):
    def test_check_exit_code(self):
        good = store.abs_for(put("repo/q/good.md", DOC))
        bad = store.abs_for(put("repo/q/bad.md", "## Questions\n\n- [ ] a\n  - (x) 1\n  - (x) 2\n"))
        code, out = run("check", str(good))
        self.assertEqual(code, 0)
        self.assertIn("4 questions, 1 already decided", out)
        code, out = run("check", str(bad))
        self.assertEqual(code, 1)
        self.assertIn("no # heading", out)

    def test_version(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["--version"])
        self.assertEqual(out.getvalue().strip(), f"spec-review {__version__}")

    def test_archive_without_git_is_not_reported_as_a_failure(self):
        rel = put("repo/q/nogit.md", DOC)
        submit(rel, "approve")
        self.assertNotIn("not committed", run("archive", str(store.abs_for(rel)), "-m", "ok")[1])

    def test_archive_works_when_git_is_not_installed(self):
        rel = put("repo/q/nogitbin.md", DOC)
        submit(rel, "approve")
        with mock.patch.dict(os.environ, {"PATH": ""}):
            code, out = run("archive", str(store.abs_for(rel)), "-m", "ok")
        self.assertEqual(code, 0)
        self.assertIn("saved (review history in git is off)", out)
        self.assertEqual(store.load_review(rel)["round"], 2)

    def test_agent_name_is_used_on_the_page(self):
        self.assertIn("Waiting on your agent", server.Handler._index(None) if store.registry() else "")
        store.CONFIG.write_text('{"agent_name": "Robo"}')
        self.addCleanup(store.CONFIG.unlink)
        note(put("repo/q/agent.md", DOC))
        self.assertIn("Waiting on Robo", server.Handler._index(None))


class Projects(unittest.TestCase):
    def test_names(self):
        (store.HOME / "code/hub/me/app/.git").mkdir(parents=True, exist_ok=True)
        for rel, want in (("code/hub/me/app/docs/specs/1.md", "app"), ("plain/docs/plans/a.md", "plain"),
                          ("plain/README.md", "plain"), ("loose.md", "home folder"), ("docs/a.md", "home folder")):
            self.assertEqual(store.project_of(rel)[0], want, rel)

    def test_drafts_are_filed_under_their_project(self):
        old, store.DATA = store.DATA, store.HOME / "share/spec-review"
        self.addCleanup(setattr, store, "DATA", old)
        self.assertEqual(store.project_of("share/spec-review/drafts/app/plan.md"), ("app", "app"))

    def test_drafts_command_follows_the_data_folder(self):
        code, out = run("drafts", "my-app")
        self.assertEqual((code, out.strip()), (0, str(store.DATA / "drafts/my-app")))
        self.assertTrue((store.DATA / "drafts/my-app").is_dir())
        for bad in ("../x", "a/b", "..", ""):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(run("drafts", bad)[0], 2, bad)

    def test_same_name_in_two_places_shows_the_path(self):
        put("one/twin/a.md", DOC)
        put("two/twin/a.md", DOC)
        h = server.Handler._index(None)
        self.assertIn("<h2>one/twin</h2>", h)
        self.assertIn("<h2>two/twin</h2>", h)


if __name__ == "__main__":
    unittest.main()
