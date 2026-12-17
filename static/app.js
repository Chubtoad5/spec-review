// spec-review page logic: anchors notes to blocks, autosaves every edit to the server.
(() => {
  "use strict";
  const D = JSON.parse(document.getElementById("sr-data").textContent);
  const docEl = document.getElementById("sr-doc");
  const enc = (p) => p.split("/").map(encodeURIComponent).join("/");
  const API = "/api/review/" + enc(D.path);
  let review = D.review;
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
  function post(body) {
    inflight++;
    setSave("saving");
    return fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, md_sha: D.sha }),
    })
      .then((r) => (r.ok ? r.json() : r.text().then((t) => Promise.reject(new Error(t || r.status)))))
      .then((j) => {
        review = j.review;
        state = j.state || state;
        inflight--;
        setSave(inflight ? "saving" : "saved");
        refresh();
        return j;
      })
      .catch((err) => {
        inflight--;
        setSave("error", err.message);
        throw err;
      });
  }
  function saveItem(b, fields) {
    return post({
      op: "item",
      id: b.id,
      fields: {
        ...fields,
        excerpt: b.text.slice(0, 400),
        section: b.section,
        order: b.order,
        kind: b.question ? "question" : b.task ? "task" : "block",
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
      const nested = el.querySelector(":scope > ul, :scope > ol");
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

  // ---- checkboxes + open-question decisions --------------------------------------------
  function paintDecision(b) {
    const d = itemOf(b).decision || null;
    b.el.classList.toggle("sr-agreed", d === "agree");
    b.el.classList.toggle("sr-disagreed", d === "disagree");
    b.agreeBtn.setAttribute("aria-pressed", d === "agree");
    b.disagreeBtn.setAttribute("aria-pressed", d === "disagree");
  }
  function decide(b, d) {
    const next = itemOf(b).decision === d ? null : d;
    review.items[b.id] = { ...itemOf(b), decision: next };
    paintDecision(b);
    if (next === "disagree") openNote(b);
    saveItem(b, { decision: next }).then(() => paintDecision(b));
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
        b.task.hidden = true;
        b.agreeBtn = h("button", { type: "button", class: "sr-agree", onclick: () => decide(b, "agree") }, "Agree");
        b.disagreeBtn = h("button", { type: "button", class: "sr-disagree", onclick: () => decide(b, "disagree") }, "Disagree");
        b.task.after(h("span", { class: "sr-ui sr-decide" }, b.agreeBtn, b.disagreeBtn));
        paintDecision(b);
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
    let section = "(top)", sec = "top", inQuestions = false;
    const seen = {};
    docEl.querySelectorAll("h1,h2,h3,h4,h5,h6,p,li,tr,pre,blockquote").forEach((el) => {
      const tag = el.tagName;
      if (tag === "P" && el.closest("li, blockquote, td, th")) return;
      if (tag === "PRE" && el.closest("li, blockquote")) return;
      if (tag === "TR" && el.parentElement.tagName === "THEAD") return;
      if (/^H\d$/.test(tag)) {
        section = el.textContent.replace(/\s+/g, " ").trim();
        sec = el.id || slug(section);
        if (+tag[1] <= 3) inQuestions = /open question/i.test(section);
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
      const b = { el, id, section, sec, text, order: blocks.size, task, question: !!task && inQuestions };
      blocks.set(id, b);
      decorate(b);
    });
  }

  // ---- header counts, toc badges, detached notes, summary -------------------------------
  function refresh() {
    const items = Object.entries(review.items);
    const notes = items.filter(([, it]) => (it.note || "").trim()).length;
    const questions = [...blocks.values()].filter((b) => b.question);
    const decided = questions.filter((b) => itemOf(b).decision).length;
    const ticks = items.filter(([, it]) => it.checked != null && it.checked !== it.md_checked).length;
    const parts = [`${notes} note${notes === 1 ? "" : "s"}`];
    if (questions.length) parts.push(`${decided}/${questions.length} questions`);
    if (ticks) parts.push(`${ticks} tick${ticks === 1 ? "" : "s"}`);
    $("#sr-counts").textContent = parts.join(" · ");

    const perSec = {};
    for (const [id] of items) {
      const b = blocks.get(id);
      if (b) perSec[b.sec] = (perSec[b.sec] || 0) + 1;
    }
    document.querySelectorAll(".sr-toc a[data-sec]").forEach((a) => {
      const n = perSec[a.dataset.sec] || 0;
      a.nextElementSibling.textContent = n ? String(n) : "";
    });
    renderDetached(items.filter(([id]) => !blocks.has(id)));
    renderBanners();
  }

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
          h("div", { class: "sr-orphan-text" }, it.note || (it.decision ? "Decision: " + it.decision : "Checkbox change")),
          h("button", { type: "button", class: "sr-link",
            onclick: () => post({ op: "item", id, fields: { note: "", decision: null, checked: null } }) }, "Dismiss"))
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
  function stateBanner() {
    const hist = review.history || [];
    const last = hist[hist.length - 1];
    const closed = last ? fmtTime(last.archived_at) : "";
    const said = last && last.message ? ` Claude: “${last.message}”` : "";
    switch (state.key) {
      case "submitted":
        return banner("sr-ok",
          `Review submitted ${fmtTime(review.submitted_at)}` +
            (review.edited_after_submit ? ", edited since. Submit again to flag it." : ". Tell Claude it's in; it reads it with spec-review feedback."));
      case "in-progress":
        return last
          ? banner("sr-info", `Round ${review.round} is open. Round ${last.round} closed ${closed}: ${VERDICT[last.verdict] || "no verdict"}.`)
          : null;
      case "requested":
        return banner("sr-warn", `Claude asked for another look (round ${review.round})` + (state.detail ? `: ${state.detail}` : "."));
      case "approved":
        return banner("sr-ok", `Round ${last.round} closed ${closed}: ${state.label}.${said} Nothing is waiting on you. A note you leave now opens round ${review.round}.`);
      case "re-review":
        return banner("sr-warn", `Round ${review.round} is ready for your re-review. Round ${last.round}'s changes were applied ${closed}.${said}`);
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
        "Hover any heading, paragraph, list item or table row and click ✎ to leave a note. Open questions have Agree / Disagree. Everything saves as you type; use Finish review when you're done. ",
        h("button", { type: "button", class: "sr-link",
          onclick: () => { localStorage.setItem("sr-tip-dismissed", "1"); renderBanners(); } }, "Got it")));
    }
    if (staleInfo) el.append(staleInfo);
  }

  // ---- finish dialog --------------------------------------------------------------------
  function buildSummary() {
    const list = $("#sr-summary");
    list.replaceChildren();
    const entries = Object.entries(review.items).sort((a, b) => (a[1].order ?? 1e9) - (b[1].order ?? 1e9));
    if (!entries.length) list.append(h("li", { class: "sr-muted" }, "No notes yet."));
    for (const [id, it] of entries) {
      const subject = it.kind === "question" || it.kind === "task" ? " “" + (it.excerpt || "").slice(0, 60) + "…”" : "";
      const what = it.decision
        ? (it.decision === "agree" ? "Agree" : "Disagree") + subject + (it.note ? ": " + it.note : "")
        : it.note
          ? it.note
          : (it.checked ? "Ticked" : "Unticked") + subject;
      const b = blocks.get(id);
      list.append(
        h("li", {},
          h("a", { href: "#", onclick: (ev) => {
            ev.preventDefault();
            $("#sr-finish").close();
            if (b) { b.el.scrollIntoView({ behavior: "smooth", block: "center" }); b.el.classList.add("sr-flash"); setTimeout(() => b.el.classList.remove("sr-flash"), 1400); }
          } }, it.section || "(top)"),
          " — ", what.length > 160 ? what.slice(0, 157) + "…" : what)
      );
    }
  }
  function setupFinish() {
    const dlg = $("#sr-finish");
    const general = $("#sr-general");
    $("#sr-finish-btn").addEventListener("click", () => {
      general.value = review.general || "";
      dlg.querySelectorAll('input[name="verdict"]').forEach((r) => (r.checked = r.value === review.verdict));
      $("#sr-submit").textContent = review.status === "submitted" ? "Submit again" : "Submit review";
      $("#sr-finish-status").textContent = "";
      buildSummary();
      dlg.showModal();
      grow(general);
    });
    dlg.querySelectorAll('input[name="verdict"]').forEach((r) =>
      r.addEventListener("change", () => post({ op: "verdict", verdict: r.value }))
    );
    general.addEventListener("input", () => {
      grow(general);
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
            j.round !== review.round ? "Claude applied this round and started a new one. " : "This file changed since you opened it. ",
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
