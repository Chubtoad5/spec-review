// spec-review page logic: anchors notes to blocks, autosaves every edit to the server.
(() => {
  "use strict";
  const D = JSON.parse(document.getElementById("sr-data").textContent);
  const docEl = document.getElementById("sr-doc");
  const enc = (p) => p.split("/").map(encodeURIComponent).join("/");
  const API = "/api/review/" + enc(D.path);
  let review = D.review;
  const Agent = D.agent.charAt(0).toUpperCase() + D.agent.slice(1); // starts a sentence
  let state = D.state; // server-derived (store.review_state); refreshed by every save
  const blocks = new Map(); // id -> block
  const timers = new Map(); // id -> {t, fn}
  let inflight = 0;
  let staleInfo = null; // "file changed" banner, set by poll()

  // ---- helpers ------------------------------------------------------------------------
  const $ = (sel, root = document) => root.querySelector(sel);
  function h(tag, attrs = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids) if (kid !== null && kid !== undefined) el.append(kid);
    return el;
  }
  function fnv(s) {
    let x = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) {
      x ^= s.charCodeAt(i);
      x = Math.imul(x, 0x01000193) >>> 0;
    }
    return x.toString(36);
  }
  const slug = (s) =>
    s.toLowerCase().replace(/[^\p{L}\p{N}_\- ]/gu, "").trim().replace(/\s/g, "-") || "s";
  function ownText(el) {
    const c = el.cloneNode(true);
    c.querySelectorAll("ul, ol, .sr-ui").forEach((n) => n.remove());
    return c.textContent.replace(/\s+/g, " ").trim();
  }
  const grow = (ta) => {
    ta.style.height = "auto";
    ta.style.height = ta.scrollHeight + 2 + "px";
  };
  const fmtTime = (ts) => (ts ? new Date(ts).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
  const itemOf = (b) => review.items[b.id] || {};

  // ---- saving -------------------------------------------------------------------------
  function setSave(state, msg) {
    const el = $("#sr-save");
    el.dataset.state = state;
    el.textContent =
      state === "saving" ? "Saving…" : state === "error" ? "Not saved: " + (msg || "error") : "All changes saved";
  }
  // What's on screen changes first (each caller updates `review`), then the edit is sent. Edits go out one at
  // a time, and the server's copy is taken only once none are left, so a late reply can't undo a newer click.
  let queue = Promise.resolve();
  function post(body) {
    inflight++;
    setSave("saving");
    refresh();
    const sent = queue
      .then(() =>
        fetch(API, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...body, md_sha: D.sha }),
        }))
      .then((r) => (r.ok ? r.json() : r.text().then((t) => Promise.reject(new Error(t || r.status)))))
      .then((j) => {
        inflight--;
        if (!inflight) {
          review = j.review;
          state = j.state || state;
          for (const b of blocks.values()) if (b.question) paintAnswer(b);
        }
        setSave(inflight ? "saving" : "saved");
        refresh();
        return j;
      })
      .catch((err) => {
        inflight--;
        setSave("error", err.message);
        throw err;
      });
    queue = sent.catch(() => {});
    return sent;
  }
  function saveItem(b, fields) {
    review.items[b.id] = { ...itemOf(b), ...fields };
    return post({
      op: "item",
      id: b.id,
      fields: {
        ...fields,
        excerpt: b.text.slice(0, 400),
        section: b.section,
        order: b.order,
        kind: b.question ? "question" : b.task ? "task" : "block",
        ...(b.question ? { key: b.el.dataset.q } : {}),
      },
    });
  }
  function debounce(key, fn, ms) {
    const old = timers.get(key);
    if (old) clearTimeout(old.t);
    timers.set(key, { t: setTimeout(() => { timers.delete(key); fn(); }, ms), fn });
  }
  function flush(key) {
    const p = timers.get(key);
    if (!p) return;
    clearTimeout(p.t);
    timers.delete(key);
    p.fn();
  }
  window.addEventListener("beforeunload", (ev) => {
    for (const key of [...timers.keys()]) flush(key);
    if (inflight) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  // ---- notes --------------------------------------------------------------------------
  function ensureNote(b) {
    if (b.note) return b.note;
    const ta = h("textarea", {
      class: "sr-ta",
      rows: 2,
      placeholder: b.question
        ? "Your answer, or what it should be instead…"
        : "Note, answer, or requested change…",
    });
    ta.value = itemOf(b).note || "";
    const del = h("button", { type: "button", class: "sr-link", onclick: () => removeNote(b) }, "Remove note");
    const box = h("div", { class: "sr-ui sr-note" }, ta, h("div", { class: "sr-note-foot" }, del));
    ta.addEventListener("input", () => {
      grow(ta);
      debounce(b.id, () => saveItem(b, { note: ta.value }), 700);
    });
    ta.addEventListener("blur", () => {
      flush(b.id);
      if (!ta.value.trim() && !itemOf(b).note) dropNoteUi(b);
    });
    const el = b.el;
    if (el.tagName === "TR") {
      const row = h("tr", { class: "sr-ui sr-note-row" }, h("td", { colspan: el.children.length }, box));
      el.after(row);
      b.noteWrap = row;
    } else if (el.tagName === "LI") {
      // At the end of a question, below its buttons; otherwise above nested items.
      const nested = b.question ? null : el.querySelector(":scope > ul, :scope > ol");
      nested ? el.insertBefore(box, nested) : el.append(box);
      b.noteWrap = box;
    } else {
      el.after(box);
      b.noteWrap = box;
    }
    b.note = ta;
    el.classList.add("sr-has-ui");
    requestAnimationFrame(() => grow(ta));
    return ta;
  }
  function dropNoteUi(b) {
    if (b.noteWrap) b.noteWrap.remove();
    b.note = b.noteWrap = null;
    b.el.classList.remove("sr-has-ui");
  }
  function removeNote(b) {
    const t = timers.get(b.id);
    if (t) clearTimeout(t.t);
    timers.delete(b.id);
    dropNoteUi(b);
    if (itemOf(b).note) saveItem(b, { note: "" });
  }
  function openNote(b) {
    ensureNote(b).focus();
  }

  // ---- checkboxes + answers to open questions -------------------------------------------
  // A question has one answer: a button (decision) or, if it lists options, one of those (choice).
  const isAnswered = (it) => !!(it.decision || it.choice || (it.note || "").trim());
  function paintAnswer(b) {
    const { decision = null, choice = null } = itemOf(b);
    b.el.classList.toggle("sr-agreed", decision === "agree" || !!choice);
    b.el.classList.toggle("sr-disagreed", decision === "disagree");
    b.el.classList.toggle("sr-unsure", decision === "unsure");
    for (const [d, btn] of b.buttons) btn.setAttribute("aria-pressed", d === decision);
    for (const o of b.options || []) {
      o.radio.checked = o.label === choice;
      o.el.classList.toggle("sr-chosen", o.radio.checked);
    }
  }
  function answer(b, fields) {
    saveItem(b, fields);
    paintAnswer(b);
    if (fields.decision === "disagree" || fields.decision === "unsure") openNote(b);
  }
  const decide = (b, d) => answer(b, { decision: itemOf(b).decision === d ? null : d, choice: null });
  const choose = (b, label) => answer(b, { choice: itemOf(b).choice === label ? null : label, decision: null });

  function setupQuestion(b) {
    b.task.hidden = true;
    b.settled = b.task.hasAttribute("checked");
    b.earlier = D.earlier[b.el.dataset.q] || {};
    b.locked = b.settled && !isAnswered(itemOf(b)); // decided already: read-only until "Change answer"
    const found = [...b.el.querySelectorAll(":scope > ul > li[data-opt], :scope > ol > li[data-opt]")];
    b.options = found.length ? found.map((el) => setupOption(b, el)) : null;
    const names = b.options
      ? [["disagree", "None of these"], ["unsure", "Not sure"]]
      : [["agree", "Agree"], ["disagree", "Disagree"], ["unsure", "Not sure"]];
    b.buttons = names.map(([d, text]) => [
      d, h("button", { type: "button", class: "sr-" + d, onclick: () => decide(b, d) }, text),
    ]);
    const row = h("span", { class: "sr-ui sr-decide" }, ...b.buttons.map(([, btn]) => btn));
    const tag = b.settled ? (b.earlier.round ? "answered" : "already decided") : b.earlier.new ? "new" : null;
    if (tag) b.task.before(h("span", { class: "sr-ui sr-tag sr-corner" + (tag === "new" ? " sr-new" : "") }, tag));
    if (b.earlier.round) {
      const { round, answer: said, note } = b.earlier;
      b.el.append(h("div", { class: "sr-ui sr-earlier" },
        h("span", { class: "sr-muted" }, `Your answer in round ${round}: `), said ? h("b", {}, said) : null, said && note ? ". " : null, note || null));
    }
    b.el.append(row);
    if (b.locked) {
      b.el.classList.add("sr-locked");
      const change = h("button", { type: "button", class: "sr-ui sr-link", onclick: () => {
        b.locked = false;
        b.el.classList.remove("sr-locked");
        change.remove();
      } }, b.earlier.round ? "Change answer" : "Answer anyway");
      b.el.append(change);
    }
    paintAnswer(b);
  }
  function setupOption(b, el) {
    const label = el.dataset.opt;
    const radio = h("input", { type: "radio", class: "sr-ui sr-radio", name: "opt-" + b.id, "aria-label": label });
    el.classList.add("sr-opt");
    el.prepend(radio);
    if (el.dataset.proposed) radio.after(h("span", { class: "sr-ui sr-tag" }, "proposed"));
    // The whole line is the target. Keyboard selection reaches here too, as a click on the radio.
    el.addEventListener("click", (ev) => {
      if (!b.locked && !ev.target.closest("a") && !String(getSelection())) choose(b, label);
    });
    return { el, label, radio };
  }
  function paintCheck(b) {
    b.el.classList.toggle("sr-changed", b.task.checked !== b.mdChecked);
  }

  // ---- block indexing -----------------------------------------------------------------
  function decorate(b) {
    b.el.classList.add("sr-block");
    b.el.dataset.srId = b.id;
    const btn = h(
      "button",
      { type: "button", class: "sr-ui sr-add", title: "Add a note", "aria-label": "Add a note",
        onclick: (ev) => { ev.preventDefault(); ev.stopPropagation(); openNote(b); } },
      "✎"
    );
    if (b.el.tagName === "TR") b.el.lastElementChild.append(btn);
    else b.el.prepend(btn);

    if (b.task) {
      b.mdChecked = b.task.hasAttribute("checked");
      if (b.question) {
        setupQuestion(b);
      } else {
        b.task.disabled = false;
        b.task.removeAttribute("disabled");
        const it = itemOf(b);
        b.task.checked = typeof it.checked === "boolean" ? it.checked : b.mdChecked;
        b.task.addEventListener("change", () => {
          paintCheck(b);
          saveItem(b, { checked: b.task.checked, md_checked: b.mdChecked });
        });
        paintCheck(b);
      }
    }
    if (itemOf(b).note) ensureNote(b);
  }

  function indexBlocks() {
    let section = "(top)", sec = "top";
    const seen = {};
    docEl.querySelectorAll("h1,h2,h3,h4,h5,h6,p,li,tr,pre,blockquote").forEach((el) => {
      const tag = el.tagName;
      if (tag === "P" && el.closest("li, blockquote, td, th")) return;
      if (tag === "PRE" && el.closest("li, blockquote")) return;
      if (el.closest("li[data-opt]")) return; // an option is part of its question
      if (tag === "TR" && el.parentElement.tagName === "THEAD") return;
      if (/^H\d$/.test(tag)) {
        section = el.textContent.replace(/\s+/g, " ").trim();
        sec = el.id || slug(section);
      }
      const text = ownText(el);
      if (!text) return;
      const base = sec + "~" + fnv(text);
      seen[base] = (seen[base] || 0) + 1;
      const id = seen[base] > 1 ? base + "." + seen[base] : base;
      const task =
        tag === "LI" && el.classList.contains("task-list-item")
          ? el.querySelector(":scope > input.task-list-item-checkbox, :scope > p > input.task-list-item-checkbox")
          : null;
      const b = { el, id, section, sec, text, order: blocks.size, task, question: !!task && "q" in el.dataset };
      blocks.set(id, b);
      decorate(b);
    });
  }

  // ---- header counts, toc badges, detached notes, summary -------------------------------
  const openQuestions = () => [...blocks.values()].filter((b) => b.question && !b.settled);
  const unanswered = () => openQuestions().filter((b) => !isAnswered(itemOf(b)));
  function refresh() {
    const items = Object.entries(review.items).filter(([, it]) => hasContent(it));
    const notes = items.filter(([, it]) => (it.note || "").trim()).length;
    const questions = openQuestions();
    const decided = questions.filter((b) => isAnswered(itemOf(b))).length;
    const ticks = items.filter(([, it]) => isTicked(it)).length;
    const parts = [`${notes} note${notes === 1 ? "" : "s"}`];
    if (questions.length) parts.push(`${decided}/${questions.length} questions`);
    if (ticks) parts.push(`${ticks} tick${ticks === 1 ? "" : "s"}`);
    $("#sr-counts").textContent = parts.join(" · ");

    const perSec = {};
    for (const [id] of items) {
      const b = blocks.get(id);
      if (b) perSec[b.sec] = (perSec[b.sec] || 0) + 1;
    }
    const todo = {};
    for (const b of unanswered()) todo[b.sec] = (todo[b.sec] || 0) + 1;
    document.querySelectorAll(".sr-toc a[data-sec]").forEach((a) => {
      const n = perSec[a.dataset.sec] || 0;
      a.nextElementSibling.textContent = n ? String(n) : "";
      // The section that needs answers stands out until they're all given.
      const li = a.parentElement, left = todo[a.dataset.sec] || 0;
      li.classList.toggle("sr-toc-todo", left > 0);
      li.querySelector(".sr-toc-todo-n")?.remove();
      if (left) li.append(h("span", { class: "sr-toc-todo-n" }, `${left} question${left === 1 ? "" : "s"} to answer`));
    });
    renderDetached(items.filter(([id]) => !blocks.has(id)));
    renderBanners();
    if ($("#sr-finish").open) buildSummary();
  }

  const isTicked = (it) => it.checked != null && it.checked !== it.md_checked;
  const hasContent = (it) => isAnswered(it) || isTicked(it); // an undone answer can linger here until it's saved
  const answerText = (it) =>
    it.choice ? `Chose “${it.choice}”` : { agree: "Agree", disagree: "Disagree", unsure: "Not sure" }[it.decision] || "";

  function renderDetached(orphans) {
    const box = $("#sr-detached");
    box.replaceChildren();
    box.hidden = orphans.length === 0;
    if (!orphans.length) return;
    box.append(
      h("h2", {}, "Detached notes"),
      h("p", { class: "sr-muted" }, "The text these were attached to has changed or moved. They are still part of the review.")
    );
    for (const [id, it] of orphans) {
      box.append(
        h("div", { class: "sr-note sr-orphan" },
          h("div", { class: "sr-muted" }, (it.section || "") + " — “" + (it.excerpt || "").slice(0, 160) + "”"),
          h("div", { class: "sr-orphan-text" }, [answerText(it), it.note].filter(Boolean).join(": ") || "Checkbox change"),
          h("button", { type: "button", class: "sr-link",
            onclick: () => post({ op: "item", id, fields: { note: "", decision: null, choice: null, checked: null } }) }, "Dismiss"))
      );
    }
  }

  function banner(cls, ...kids) {
    return h("div", { class: "sr-banner " + cls }, ...kids);
  }
  const VERDICT = {
    approve: "approved",
    "approve-with-changes": "approved with changes",
    "request-changes": "changes requested",
    comment: "comments only",
  };
  function roundCounts() {
    const marks = D.changed ? " New and changed parts are marked in the contents and in the text." : "";
    const qs = [...blocks.values()].filter((b) => b.question);
    if (!qs.length) return marks;
    const fresh = qs.filter((b) => !b.settled && b.earlier.new).length;
    const open = qs.filter((b) => !b.settled).length - fresh;
    const parts = [[fresh, "new"], [open, "still open"], [qs.length - fresh - open, "already decided"]];
    return ` Questions: ${parts.filter(([n]) => n).map(([n, what]) => `${n} ${what}`).join(", ")}.${marks}`;
  }
  function stateBanner() {
    const hist = review.history || [];
    const last = hist[hist.length - 1];
    const closed = last ? fmtTime(last.archived_at) : "";
    const said = last && last.message ? ` ${Agent}: “${last.message}”` : "";
    switch (state.key) {
      case "submitted":
        return banner("sr-ok",
          `Review submitted ${fmtTime(review.submitted_at)}` +
            (review.edited_after_submit ? ", edited since. Submit again to flag it." : `. Now tell ${D.agent} it's in.`));
      case "in-progress":
        return last
          ? banner("sr-info", `Round ${review.round} is open. Round ${last.round} closed ${closed}: ${VERDICT[last.verdict] || "no verdict"}.`)
          : null;
      case "requested":
        return banner("sr-warn", `${Agent} asked for another look (round ${review.round})` + (state.detail ? `: ${state.detail}` : ".") + roundCounts());
      case "approved":
        return banner("sr-ok", `Round ${last.round} closed ${closed}: ${state.label}.${said} Nothing is waiting on you. A note you leave now opens round ${review.round}.`);
      case "re-review":
        return banner("sr-warn", `Round ${review.round} is ready for your re-review. Round ${last.round}'s changes were applied ${closed}.${said}${roundCounts()}`);
      case "commented":
        return banner("sr-info", `Round ${last.round} closed ${closed} with comments only, no decision yet.${said}`);
      case "closed":
        return banner("sr-info", `Round ${last.round} closed ${closed}.${said}`);
      default:
        return null;
    }
  }
  function renderBanners() {
    const el = $("#sr-banners");
    el.replaceChildren();
    const sb = stateBanner();
    if (sb) el.append(sb);
    if (!localStorage.getItem("sr-tip-dismissed")) {
      el.append(banner("sr-tip",
        "Hover any heading, paragraph, list item or table row and click ✎ to leave a note. Open questions have answer buttons. Everything saves as you type; use Finish review when you're done. ",
        h("button", { type: "button", class: "sr-link",
          onclick: () => { localStorage.setItem("sr-tip-dismissed", "1"); renderBanners(); } }, "Got it")));
    }
    if (staleInfo) el.append(staleInfo);
  }

  // ---- finish dialog --------------------------------------------------------------------
  // Every question that needs an answer, answered or not, plus every other note and tick, in document order.
  function buildSummary() {
    const list = $("#sr-summary");
    const rows = [];
    for (const b of blocks.values()) {
      const it = itemOf(b);
      if (b.question) {
        if (hasContent(it)) {
          const picked = b.options && it.decision === "disagree" ? "None of these" : answerText(it);
          rows.push([b, b.text, [picked, it.note].filter(Boolean).join(": ")]);
        } else if (!b.settled) rows.push([b, b.text, null]);
      } else if (hasContent(it)) {
        const tick = isTicked(it) ? (it.checked ? "Ticked" : "Unticked") : "";
        rows.push([b, b.task ? b.text : b.section, [tick, it.note].filter(Boolean).join(": ")]);
      }
    }
    for (const [id, it] of Object.entries(review.items))
      if (!blocks.has(id) && hasContent(it))
        rows.push([null, it.section || "Detached note", [answerText(it), it.note].filter(Boolean).join(": ") || "Checkbox change"]);
    const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
    const jump = (b) => (ev) => {
      ev.preventDefault();
      $("#sr-finish").close();
      (b ? b.el : $("#sr-detached")).scrollIntoView({ behavior: "smooth", block: "center" });
      if (!b) return;
      b.el.classList.add("sr-flash");
      setTimeout(() => b.el.classList.remove("sr-flash"), 1400);
    };
    list.replaceChildren(...rows.map(([b, subject, said]) =>
      h("li", {},
        h("a", { href: "#", onclick: jump(b) }, cut(subject, 80)),
        said === null ? h("div", { class: "sr-noanswer" }, "No answer yet") : h("div", {}, cut(said, 200)))));
    if (!rows.length) list.append(h("li", { class: "sr-muted" }, "No notes yet."));
    const hidden = [...blocks.values()].filter((b) => b.question && b.settled && !hasContent(itemOf(b))).length;
    $("#sr-summary-more").hidden = !hidden;
    $("#sr-summary-more").textContent = `Not listed: ${hidden} question${hidden === 1 ? "" : "s"} already decided.`;
  }
  function setupFinish() {
    const dlg = $("#sr-finish");
    const general = $("#sr-general");
    let warned = false; // told about unanswered questions since the dialog opened
    $("#sr-finish-btn").addEventListener("click", () => {
      general.value = review.general || "";
      dlg.querySelectorAll('input[name="verdict"]').forEach((r) => (r.checked = r.value === review.verdict));
      $("#sr-submit").textContent = review.status === "submitted" ? "Submit again" : "Submit review";
      $("#sr-finish-status").textContent = "";
      warned = false;
      buildSummary();
      dlg.showModal();
      grow(general);
    });
    dlg.querySelectorAll('input[name="verdict"]').forEach((r) =>
      r.addEventListener("change", () => {
        review.verdict = r.value;
        post({ op: "verdict", verdict: r.value });
      })
    );
    general.addEventListener("input", () => {
      grow(general);
      review.general = general.value;
      debounce("__general", () => post({ op: "general", text: general.value }), 700);
    });
    general.addEventListener("blur", () => flush("__general"));
    $("#sr-submit").addEventListener("click", () => {
      flush("__general");
      for (const key of [...timers.keys()]) flush(key);
      if (!review.verdict) {
        $("#sr-finish-status").textContent = "Pick a verdict first.";
        return;
      }
      const left = unanswered().length;
      if (left && !warned) {
        warned = true;
        $("#sr-finish-status").textContent = `${left} question${left === 1 ? " has" : "s have"} no answer yet.`;
        $("#sr-submit").textContent = "Submit anyway";
        return;
      }
      post({ op: "submit" }).then(() => dlg.close());
    });
  }

  // ---- live update ----------------------------------------------------------------------
  function poll() {
    if (document.hidden) return;
    fetch("/api/doc/" + enc(D.path))
      .then((r) => r.json())
      .then((j) => {
        if ((j.sha !== D.sha || j.round !== review.round) && !staleInfo) {
          staleInfo = banner("sr-warn",
            j.round !== review.round ? `${Agent} applied this round and started a new one. ` : "This file changed since you opened it. ",
            h("button", { type: "button", class: "sr-btn sr-primary",
              onclick: () => { for (const k of [...timers.keys()]) flush(k); setTimeout(() => location.reload(), inflight ? 600 : 0); } },
              "Reload"),
            " (your notes are saved)");
          renderBanners();
        }
      })
      .catch(() => {});
  }

  indexBlocks();
  setupFinish();
  setSave("saved");
  refresh();
  setInterval(poll, 5000);
})();
