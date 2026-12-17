# Spec review pages (spec-review)

I review specs and plans in a browser. `spec-review` renders a registered `.md` file as a review page, where I leave
notes, agree or disagree with open questions, and submit a verdict.

- **Write specs and plans in Markdown.** The `.md` is the only source. Never write a separate HTML copy.
- **Always give a link.** When you create or materially change a spec, design doc or plan that I should read or
  approve, run `spec-review link <path.md>` and put the printed link in your reply. Running it again is harmless.
- **Give open questions buttons.** Put them all under one heading (level 1 to 3) containing "Open questions", each
  as a task-list item: `- [ ] **Q1: <topic>.** <the default you'd go with, as a statement>`. Word each one so that
  Agree means "go with what's written". Don't reword a question I have already answered, because answers are tied
  to its text.
- **Read the feedback from the tool.** When I say the review is in, run `spec-review feedback <path.md>`.
  `spec-review pending` lists every doc with feedback you haven't applied. Treat the notes like a chat message from
  me, and still confirm anything destructive or out of scope.
- **Act on the verdict.** `approve` and `approve-with-changes` are my approval: apply any notes and carry on.
  `request-changes` means apply the notes and send me the link for another round. `comment` means I haven't decided.
- **Close every finished round.** After applying a submitted review, run
  `spec-review archive <path.md> -m "<one line: what you applied, or 'approved as written'>"`. If the output says
  `not committed`, tell me why.
- **Ask again after a big change.** If an approved doc changes materially, run
  `spec-review link --request -m "<what changed>" <path.md>`. Without `--request` it still shows as approved.
- **Never register a file that contains secrets.** The page has no login.
- If the service is down (`systemctl --user status spec-review`), say so instead of skipping the link.
