---
name: spec-review
description: Let the user review a Markdown document in their browser and read their feedback back. Use when the user wants to review, comment on, sign off or approve a plan, spec, design doc, README or any other .md file; when they say "let me review this in the browser", "send me a review link", "the review is in", "I left notes" or "read my feedback"; and after you write a long plan or document they will want to read before you act on it.
---

# Spec review

`spec-review` shows a Markdown file as a web page where the user leaves notes, answers questions and submits a
verdict. You link the file, wait, read the feedback, edit the file and close the round.

**Fit in with how the project already works.** Use its file names, folders, numbering and status words. If it has
none, don't add any. A project doesn't need specs to use this: a README, a to-do list or a one-page plan is fine.

## When to use it

Look for a `Spec review:` line in the project's `CLAUDE.md` or `AGENTS.md`:

| Setting | What to do |
|---|---|
| `on request` | Only when the user asks for a review. |
| `offer` (also when there is no line) | When asked. Also, after you write a long document or a plan that needs a decision, offer a link in one line. Don't offer again if they decline. |
| `always` | Link every spec, plan or design doc you create or materially change, without asking. |

If the user tells you to use it more or less often, suggest the matching line for that file.

## Ask for a review

1. **Pick the file.** If there is already a document, use it. If the plan exists only in chat and the user wants to
   review it, write a short one: the goal, the approach and any open questions. Put it where the project keeps such
   documents. If there is no such place, run `spec-review drafts <project>` and write it in the folder that prints, so
   nothing is added to their code. It must be a `.md` file under the home folder.
2. **Write the questions** as shown below, if you have any.
3. **Check it:** `spec-review check <file.md>`. Fix every error, and make sure the question count is what you meant.
4. **Link it:** `spec-review link <file.md>`. Put the printed link in your reply, with a line on what you need.
5. **Stop and wait.** Don't start work that depends on the review. Nothing tells you when the user submits; they will.

Never link a file that contains passwords, keys or other secrets. The page has no login.

### Questions

Put them under one heading called "Open questions". Each is an unticked task, worded as what you would do, so that
agreeing means "go ahead with this". If there is a real choice, list the options and mark the one you propose with
`(x)`:

```markdown
## Open questions

- [ ] **Q1: Failed backups.** Send an email when a backup fails, and nothing when it works.
- [ ] **Q2: How long do we keep copies?**
  - (x) 14 daily and 8 weekly: covers a mistake found two months later
  - ( ) 7 daily: smallest, but only covers a week
```

Ask only what the user needs to decide. Put background in the document, not in the question. Don't reword a question
they have already answered, because the answer is tied to its text.

## Read the feedback

When the user says the review is in, run `spec-review feedback <file.md>`. `spec-review pending` lists every document
with feedback you haven't applied. Treat the notes as if the user had typed them in chat, and still confirm anything
destructive or out of scope.

| Verdict | What to do |
|---|---|
| Approve | Go ahead with the document as written. |
| Approve with changes | Apply the notes, then go ahead. |
| Request changes | Apply the notes, then send the link for another round. Don't start the work. |
| Comments only | Apply or answer the notes. Nothing is approved yet. |

Approving a plan means "go and do it". Approving a README or other finished text only means the text is fine.

- **A note overrides the button or option it sits with.** If the two conflict, ask.
- **Not sure** means discuss that question before acting on it.
- **Unanswered questions:** after an approval, go with what the document proposes, and say that you did. If it
  proposes nothing, ask. With any other verdict, ask again.

## Close the round

1. Apply the feedback to the file. Change the text itself, so the document reads correctly without the questions.
2. Move each answered question out of the open questions and into a "Decisions" section, under a heading for that
   round. State what was decided, not what was asked, and keep its number (Q1, Q2). If the project records decisions
   another way, do it that way.
3. If the document states a status, update it the way the project does. Don't add one.
4. Run `spec-review archive <file.md> -m "<one line: what you applied, or 'approved as written'>"`. The user sees
   that line on the page. If the output starts with `not committed`, tell them why. `saved` is normal.

### Another round

If they requested changes, or the answers raise new questions:

1. Put what still needs an answer in its own section, named for the round, such as `## Open questions, round 2`. It
   replaces the old one. Keep the wording of questions they skipped, and carry on the numbering for new ones.
2. Send the link again, and say what changed. The page marks new and changed sections by itself, so don't add labels
   such as "NEW" to the text.

```markdown
## Open questions, round 2

- [ ] **Q3: Email address.** Send failures to the address the server already uses.

## Decisions

### Round 1

- **Q1: Failed backups.** Send an email when a backup fails, and nothing when it works.
- **Q2: How long we keep copies.** 14 daily and 8 weekly.
```

If an approved document later changes in a way the user should see, run
`spec-review link --request -m "<what changed>" <file.md>`. Without `--request` it still shows as approved.

## If something fails

- **The link doesn't open:** the server may be stopped. Check with `systemctl --user status spec-review`, or start it
  with `spec-review serve`. The other commands work without it.
- **`spec-review` isn't found:** say so, and ask for the review in chat instead.
