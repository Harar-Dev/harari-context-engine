"""Build the self-contained human review page for script conflicts.

Why: 1,035 (lexeme, script) conflicts could not be settled by deterministic
evidence, so the project owner has to decide them by hand. A 1,080-line
markdown table is not a workable queue, and a page that fetches its data from a
server would not open offline. This module embeds the real review records from
the artifacts into ONE html file with inline CSS and JS, so the page works from
``file://`` and can be regenerated after every new adjudication.

Nothing is invented here: every candidate, count, score, source and model
evidence comes from results/script_conflict_final.json,
results/script_items.json and results/lexicon_v1.json.
"""
from __future__ import annotations

import argparse
import collections
import json
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = ("geez", "arabic")
DEFAULT_FINAL = "results/script_conflict_final.json"
DEFAULT_ITEMS = "results/script_items.json"
DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_OUT = "docs/script_review.html"


def _sources_by_form(lexeme: dict, script: str) -> dict[str, list[str]]:
    """Map each attested form of this lexeme to its dictionary sources.

    Why: the score table says how many entries attest a candidate; only the
    lexicon record knows which sources those entries came from, and a reviewer
    needs that to judge whether two counts are independent.
    """
    sources: dict[str, list[str]] = {}
    for entry in ((lexeme.get("scripts") or {}).get(script) or []):
        form = entry.get("form")
        if not form:
            continue
        bucket = sources.setdefault(form, [])
        for source in entry.get("sources") or []:
            if source not in bucket:
                bucket.append(source)
    return sources


def _glosses(lexeme: dict, limit: int = 6) -> list[str]:
    """Unique canonical glosses, short enough to keep the page scannable."""
    out: list[str] = []
    for sense in lexeme.get("senses") or []:
        gloss = sense.get("canonical_gloss")
        if gloss and gloss not in out:
            out.append(gloss)
        if len(out) >= limit:
            break
    return out


def build_payload(final_doc: dict, items: list[dict], lexicon_doc: dict) -> dict:
    """Collect every review record with the context a human needs to decide it.

    Why a separate payload: the html template stays data-free, so the same
    template is used for Ge'ez and Arabic and a regenerated page cannot drift
    from the artifacts.
    """
    lexemes = lexicon_doc.get("lexemes") or {}
    item_index = {(item.get("lexeme"), item.get("script")): item for item in items}
    records = [
        record
        for record in (final_doc.get("records") or [])
        if record.get("method") == "review"
    ]

    embedded: list[dict] = []
    for record in records:
        lexeme_name = record.get("lexeme")
        script = record.get("script")
        if script not in SCRIPTS:
            continue
        lexeme = lexemes.get(lexeme_name) or {}
        item = item_index.get((lexeme_name, script)) or {}
        sources = _sources_by_form(lexeme, script)
        candidates = []
        for score in record.get("scores") or []:
            form = score.get("form")
            candidates.append(
                {
                    "form": form,
                    "count": score.get("count", 0),
                    "score": score.get("score", 0),
                    "components": score.get("components") or {},
                    "sources": sources.get(form, []),
                }
            )
        embedded.append(
            {
                "id": record.get("id"),
                "lexeme": lexeme_name,
                "script": script,
                "headwords": item.get("headwords") or lexeme.get("headwords") or [],
                "glosses": _glosses(lexeme),
                "pos": lexeme.get("pos") or [],
                "margin": record.get("margin"),
                "runner_up": record.get("runner_up"),
                "geez_fixed_used": record.get("geez_fixed_used"),
                "derivation_reasons": record.get("derivation_reasons") or [],
                "candidates": candidates,
                "pass1": record.get("pass1") or {},
                "pass2": record.get("pass2") or {},
            }
        )

    per_script = collections.Counter(item["script"] for item in embedded)
    method = final_doc.get("method") or {}
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_generated_at": final_doc.get("generated_at"),
        "counts": {
            "total": len(embedded),
            "geez": per_script.get("geez", 0),
            "arabic": per_script.get("arabic", 0),
        },
        "weights": method.get("weights") or {},
        "review_margin": method.get("review_margin"),
        "items": embedded,
    }


def _json_for_script(payload: dict) -> str:
    """Serialize the payload safely for an inline application/json block.

    Why the ``</`` escape: a string in the evidence could contain ``</script>``
    and would end the block early; ``\\/`` is a valid JSON escape, so the data
    survives unchanged.
    """
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/")


def render_html(payload: dict) -> str:
    """Fill the single data slot of the offline page template."""
    return _HTML_TEMPLATE.replace("__REVIEW_DATA__", _json_for_script(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.build_review_page")
    parser.add_argument("--final", default=DEFAULT_FINAL, help="script_conflict_final.json")
    parser.add_argument("--items", default=DEFAULT_ITEMS, help="script_items.json")
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON, help="lexicon_v1.json")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output html")
    args = parser.parse_args(argv)

    final_doc = json.loads(Path(args.final).read_text(encoding="utf-8"))
    items = json.loads(Path(args.items).read_text(encoding="utf-8"))
    lexicon_doc = json.loads(Path(args.lexicon).read_text(encoding="utf-8"))

    payload = build_payload(final_doc, items, lexicon_doc)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(payload), encoding="utf-8")

    counts = payload["counts"]
    print(f"items={counts['total']} geez={counts['geez']} arabic={counts['arabic']}")
    print(f"wrote {out}")
    return 0


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Script conflict review</title>
<style>
:root {
  color-scheme: dark;
  --bg: #0e1116;
  --panel: #161b22;
  --panel-2: #1c232d;
  --text: #e6edf3;
  --muted: #9aa7b4;
  --line: #2b3440;
  --accent: #6ea8fe;
  --good: #56d364;
  --good-bg: #12351f;
  --warn: #e3b341;
  --bad: #ff7b72;
  --shadow: 0 1px 0 rgba(0,0,0,.35);
}
[data-theme="light"] {
  color-scheme: light;
  --bg: #f6f8fa;
  --panel: #ffffff;
  --panel-2: #f0f3f6;
  --text: #1f2328;
  --muted: #59636e;
  --line: #d0d7de;
  --accent: #0969da;
  --good: #1a7f37;
  --good-bg: #dafbe1;
  --warn: #9a6700;
  --bad: #cf222e;
  --shadow: 0 1px 0 rgba(31,35,40,.08);
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); }
body {
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif;
  font-size: 16px;
  line-height: 1.45;
  padding-bottom: 96px;
}
button, input { font: inherit; }
button { color: inherit; }
.topbar {
  position: sticky; top: 0; z-index: 20;
  background: var(--bg);
  border-bottom: 1px solid var(--line);
  padding: 10px 12px 8px;
  box-shadow: var(--shadow);
}
.title-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
h1 { font-size: 1.05rem; margin: 0; letter-spacing: .01em; }
.sub { margin: 2px 0 0; color: var(--muted); font-size: .78rem; }
.actions { display: flex; gap: 6px; flex-shrink: 0; }
.btn {
  background: var(--panel-2); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 10px; cursor: pointer; min-height: 40px;
}
.btn:hover { border-color: var(--accent); }
.btn.primary { background: var(--accent); color: #08111f; border-color: var(--accent); font-weight: 650; }
[data-theme="light"] .btn.primary { color: #fff; }
.progress { margin-top: 10px; }
.bar { height: 8px; background: var(--panel-2); border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
.bar > span { display: block; height: 100%; width: 0; background: var(--good); transition: width .18s ease; }
.progress-meta { display: flex; justify-content: space-between; gap: 8px; margin-top: 4px; color: var(--muted); font-size: .76rem; font-variant-numeric: tabular-nums; }
.filters { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; align-items: center; }
.filter {
  background: transparent; border: 1px solid var(--line); border-radius: 999px;
  padding: 5px 10px; cursor: pointer; color: var(--muted); font-size: .8rem;
}
.filter.active { color: var(--text); border-color: var(--accent); background: var(--panel-2); }
.toggle { display: inline-flex; gap: 6px; align-items: center; color: var(--muted); font-size: .78rem; margin-left: auto; }
.toggle input { accent-color: var(--accent); width: 16px; height: 16px; }
.legend { margin-top: 6px; color: var(--muted); font-size: .76rem; }
.legend summary { cursor: pointer; }
.legend div { padding: 4px 0 0 14px; }
main { padding: 0 12px; }
.card {
  background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
  padding: 14px; margin: 12px auto; max-width: 920px;
}
.card.current { outline: 2px solid var(--accent); outline-offset: 1px; }
.card.done { border-color: var(--good); }
.card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.lexeme { font-size: 1.12rem; font-weight: 650; overflow-wrap: anywhere; }
.badge {
  flex-shrink: 0; font-size: .68rem; text-transform: uppercase; letter-spacing: .07em;
  border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; color: var(--muted);
}
.meta { color: var(--muted); font-size: .82rem; margin-top: 3px; overflow-wrap: anywhere; }
.candidates { display: grid; gap: 8px; margin-top: 12px; }
.cand {
  width: 100%; text-align: left; background: var(--panel-2); border: 1px solid var(--line);
  border-radius: 10px; padding: 10px; cursor: pointer; min-height: 48px;
}
.cand:hover { border-color: var(--accent); }
.cand.picked { border-color: var(--good); background: var(--good-bg); }
.cand-top { display: flex; gap: 8px; align-items: baseline; }
.kbd {
  flex-shrink: 0; min-width: 22px; height: 22px; display: inline-grid; place-items: center;
  border: 1px solid var(--line); border-radius: 5px; color: var(--muted); font-size: .72rem;
  font-variant-numeric: tabular-nums;
}
.form { font-size: 1.2rem; overflow-wrap: anywhere; flex: 1; }
.form.arabic { direction: rtl; text-align: right; font-family: "Noto Naskh Arabic", "Amiri", "Scheherazade New", serif; }
.score { flex-shrink: 0; font-weight: 650; color: var(--good); font-variant-numeric: tabular-nums; }
.detail { color: var(--muted); font-size: .78rem; margin-top: 4px; overflow-wrap: anywhere; }
.evidence { display: grid; gap: 8px; margin-top: 12px; }
.ev { background: var(--panel-2); border-left: 3px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: .86rem; }
.ev b { color: var(--text); }
.ev .ev-form { color: var(--muted); font-weight: 400; }
.note {
  width: 100%; margin-top: 10px; background: var(--panel-2); color: var(--text);
  border: 1px solid var(--line); border-radius: 8px; padding: 10px; min-height: 42px;
}
.note:disabled { opacity: .55; cursor: not-allowed; }
.keep {
  margin-top: 8px; background: transparent; border: 1px dashed var(--line); color: var(--muted);
  border-radius: 8px; padding: 9px 10px; cursor: pointer; min-height: 44px; width: 100%;
}
.keep:hover { border-color: var(--warn); color: var(--text); }
.keep.picked { border-style: solid; border-color: var(--warn); color: var(--warn); }
.empty { text-align: center; color: var(--muted); padding: 40px 12px; }
.hint {
  position: fixed; left: 0; right: 0; bottom: 0; z-index: 20;
  background: var(--bg); border-top: 1px solid var(--line);
  color: var(--muted); font-size: .76rem; padding: 7px 12px;
  display: flex; gap: 10px; flex-wrap: wrap; justify-content: center;
}
.hint b { color: var(--text); font-weight: 600; }
.toast {
  position: fixed; left: 50%; bottom: 56px; transform: translateX(-50%) translateY(8px);
  background: var(--panel-2); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 12px; font-size: .84rem; opacity: 0; pointer-events: none;
  transition: opacity .15s ease, transform .15s ease; z-index: 30; max-width: calc(100vw - 24px);
}
.toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
@media (min-width: 720px) {
  .candidates { grid-template-columns: 1fr 1fr; }
  h1 { font-size: 1.2rem; }
  main { padding: 0 20px; }
}
</style>
</head>
<body>
<header class="topbar">
  <div class="title-row">
    <div>
      <h1>Script conflict review</h1>
      <p class="sub" id="subtitle"></p>
    </div>
    <div class="actions">
      <button class="btn" id="theme" type="button">Light</button>
      <button class="btn primary" id="export" type="button">Export</button>
    </div>
  </div>
  <div class="progress">
    <div class="bar"><span id="progress-fill"></span></div>
    <div class="progress-meta"><span id="progress-text"></span><span id="progress-pct"></span></div>
  </div>
  <nav class="filters" aria-label="Filters">
    <button class="filter active" data-filter="all" type="button">All <span id="count-all"></span></button>
    <button class="filter" data-filter="geez" type="button">Ge'ez <span id="count-geez"></span></button>
    <button class="filter" data-filter="arabic" type="button">Arabic <span id="count-arabic"></span></button>
    <label class="toggle"><input type="checkbox" id="unreviewed-only"> Unreviewed only</label>
  </nav>
  <details class="legend">
    <summary>Scoring and shortcuts</summary>
    <div id="legend"></div>
  </details>
</header>
<main id="list"></main>
<div class="empty" id="empty" hidden>No items match this filter.</div>
<footer class="hint">
  <span><b>j</b>/<b>k</b> next/prev</span>
  <span><b>1</b>-<b>4</b> pick</span>
  <span><b>u</b> keep unclear</span>
  <span><b>n</b> note</span>
  <span><b>e</b> export</span>
</footer>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script type="application/json" id="review-data">__REVIEW_DATA__</script>
<script>
(() => {
  "use strict";
  const DATA = JSON.parse(document.getElementById("review-data").textContent);
  const ITEMS = DATA.items || [];
  const BY_ID = new Map(ITEMS.map((item) => [item.id, item]));
  const STORAGE_KEY = "harari.scriptReview.v1";
  const THEME_KEY = "harari.scriptReview.theme";
  const SCRIPT_LABEL = { geez: "Ge'ez", arabic: "Arabic" };

  let decisions = loadDecisions();
  let filter = "all";
  let unreviewedOnly = false;
  let visible = [];
  let currentId = null;
  let toastTimer = null;

  function loadDecisions() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : {};
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch (err) {
      return {};
    }
  }

  function saveDecisions() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions));
    } catch (err) {
      toast("Could not save to localStorage: " + err.message);
    }
  }

  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "value") node.value = value;
      else if (key === "checked") node.checked = Boolean(value);
      else if (key === "disabled") node.disabled = Boolean(value);
      else node.setAttribute(key, value);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined) continue;
      node.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid);
    }
    return node;
  }

  function formatScore(value) {
    const number = Number(value);
    return Number.isFinite(number) ? String(Math.round(number * 10) / 10) : "?";
  }

  function componentsText(components) {
    const parts = Object.entries(components || {}).map(([key, value]) => key + " " + formatScore(value));
    return parts.length ? parts.join(" · ") : "no score components";
  }

  function decisionFor(item) {
    return decisions[item.id] || null;
  }

  function renderLegend() {
    const legend = document.getElementById("legend");
    const weights = Object.entries(DATA.weights || {}).map(([key, value]) => key + " " + formatScore(value)).join(" · ");
    const margin = DATA.review_margin == null ? "?" : formatScore(DATA.review_margin);
    legend.textContent =
      "Score weights: " + (weights || "not recorded") + ". Review margin: " + margin +
      " - a form is final only when it beats the runner-up by at least the margin. " +
      "A note without a pick keeps the item unclear. Decisions are stored in this browser.";
  }

  function renderCard(item) {
    const decision = decisionFor(item);
    const card = el("article", {
      class: "card" + (decision ? " done" : "") + (item.id === currentId ? " current" : ""),
      id: "card-" + item.id,
      "data-id": item.id,
    });

    card.appendChild(
      el("div", { class: "card-head" },
        el("div", { class: "lexeme", text: item.lexeme }),
        el("span", { class: "badge", text: SCRIPT_LABEL[item.script] || item.script })
      )
    );

    const context = [];
    if (item.headwords && item.headwords.length) context.push("headwords: " + item.headwords.join(" / "));
    if (item.pos && item.pos.length) context.push("pos: " + item.pos.join(", "));
    if (item.glosses && item.glosses.length) context.push("gloss: " + item.glosses.join("; "));
    if (context.length) card.appendChild(el("div", { class: "meta", text: context.join(" · ") }));

    const extra = [];
    if (item.geez_fixed_used) extra.push("Ge'ez form used for Arabic derivation: " + item.geez_fixed_used);
    if (item.derivation_reasons && item.derivation_reasons.length) extra.push("derivation: " + item.derivation_reasons.join(", "));
    if (item.margin != null) extra.push("margin over runner-up: " + formatScore(item.margin));
    if (extra.length) card.appendChild(el("div", { class: "meta", text: extra.join(" · ") }));

    const candidates = el("div", { class: "candidates" });
    (item.candidates || []).forEach((candidate, index) => {
      const picked = decision && decision.form === candidate.form;
      const button = el("button", {
        class: "cand" + (picked ? " picked" : ""),
        type: "button",
        "aria-pressed": picked ? "true" : "false",
      },
        el("div", { class: "cand-top" },
          el("span", { class: "kbd", text: String(index + 1) }),
          el("span", { class: "form" + (item.script === "arabic" ? " arabic" : ""), text: candidate.form }),
          el("span", { class: "score", text: formatScore(candidate.score) })
        ),
        el("div", { class: "detail", text: "count " + candidate.count + " · " + componentsText(candidate.components) }),
        candidate.sources && candidate.sources.length
          ? el("div", { class: "detail", text: "source: " + candidate.sources.join("; ") })
          : null
      );
      button.addEventListener("click", () => pick(item, candidate.form));
      candidates.appendChild(button);
    });
    card.appendChild(candidates);

    const evidence = el("div", { class: "evidence" });
    evidence.appendChild(evidenceBlock("Pass 1", item.pass1));
    evidence.appendChild(evidenceBlock("Pass 2", item.pass2));
    card.appendChild(evidence);

    const note = el("input", {
      class: "note",
      type: "text",
      placeholder: decision ? "Reviewer note (optional)" : "Pick a form or keep unclear first to add a note",
      value: decision ? decision.reviewer_note || "" : "",
      disabled: decision ? null : "disabled",
    });
    note.addEventListener("input", () => setNote(item, note.value));
    card.appendChild(note);

    const keep = el("button", {
      class: "keep" + (decision && decision.form === null ? " picked" : ""),
      type: "button",
      "aria-pressed": decision && decision.form === null ? "true" : "false",
      text: "Keep unclear",
    });
    keep.addEventListener("click", () => keepUnclear(item));
    card.appendChild(keep);

    return card;
  }

  function evidenceBlock(label, pass) {
    const form = pass && pass.form ? pass.form : "no vote";
    const text = pass && pass.evidence ? pass.evidence : "no evidence recorded";
    return el("div", { class: "ev" },
      el("b", {}, label + " ", el("span", { class: "ev-form", text: "· " + form })),
      el("div", { text: text })
    );
  }

  function renderList() {
    const list = document.getElementById("list");
    list.replaceChildren(...visible.map(renderCard));
    document.getElementById("empty").hidden = visible.length > 0;
  }

  function applyFilter() {
    visible = ITEMS.filter((item) => {
      if (filter !== "all" && item.script !== filter) return false;
      if (unreviewedOnly && decisions[item.id]) return false;
      return true;
    });
    if (!visible.some((item) => item.id === currentId)) {
      currentId = visible.length ? visible[0].id : null;
    }
    renderList();
    updateProgress();
    if (currentId) scrollCard(currentId);
  }

  function pick(item, form) {
    const previous = decisions[item.id] || {};
    decisions[item.id] = {
      lexeme: item.lexeme,
      script: item.script,
      form: form,
      reviewer_note: previous.reviewer_note || "",
      updated_at: new Date().toISOString(),
    };
    saveDecisions();
    updateCard(item);
    updateProgress();
  }

  function keepUnclear(item) {
    pick(item, null);
  }

  function setNote(item, value) {
    const decision = decisions[item.id];
    if (!decision) return;
    decision.reviewer_note = value;
    decision.updated_at = new Date().toISOString();
    saveDecisions();
  }

  function updateCard(item) {
    const card = document.getElementById("card-" + item.id);
    if (!card) return;
    const decision = decisionFor(item);
    card.classList.toggle("done", Boolean(decision));
    card.querySelectorAll(".cand").forEach((button, index) => {
      const picked = Boolean(decision) && decision.form === item.candidates[index].form;
      button.classList.toggle("picked", picked);
      button.setAttribute("aria-pressed", picked ? "true" : "false");
    });
    const keep = card.querySelector(".keep");
    if (keep) {
      const kept = Boolean(decision) && decision.form === null;
      keep.classList.toggle("picked", kept);
      keep.setAttribute("aria-pressed", kept ? "true" : "false");
    }
    const note = card.querySelector(".note");
    if (note && decision) {
      note.disabled = false;
      note.placeholder = "Reviewer note (optional)";
    }
  }

  function updateProgress() {
    const total = ITEMS.length;
    const reviewed = ITEMS.filter((item) => decisions[item.id]);
    const done = reviewed.length;
    const pct = total ? (done / total) * 100 : 0;
    document.getElementById("progress-fill").style.width = pct + "%";
    document.getElementById("progress-text").textContent = progressText(reviewed);
    document.getElementById("progress-pct").textContent = pct.toFixed(1) + "%";
    document.getElementById("subtitle").textContent =
      DATA.counts.total + " review items · Ge'ez " + DATA.counts.geez + " · Arabic " + DATA.counts.arabic +
      " · generated from " + (DATA.source_generated_at || "the artifacts");
  }

  function progressText(reviewed) {
    const counts = { geez: [0, DATA.counts.geez], arabic: [0, DATA.counts.arabic] };
    for (const decision of reviewed) {
      if (counts[decision.script]) counts[decision.script][0] += 1;
    }
    return reviewed.length + " / " + DATA.counts.total + " reviewed · Ge'ez " +
      counts.geez[0] + "/" + counts.geez[1] + " · Arabic " +
      counts.arabic[0] + "/" + counts.arabic[1];
  }

  function setCurrent(id) {
    if (!id) return;
    currentId = id;
    document.querySelectorAll(".card.current").forEach((card) => card.classList.remove("current"));
    const card = document.getElementById("card-" + id);
    if (card) card.classList.add("current");
    scrollCard(id);
  }

  function scrollCard(id) {
    const card = document.getElementById("card-" + id);
    if (card) card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function move(delta) {
    if (!visible.length) return;
    let index = visible.findIndex((item) => item.id === currentId);
    if (index === -1) index = delta > 0 ? -1 : visible.length;
    const next = Math.max(0, Math.min(visible.length - 1, index + delta));
    setCurrent(visible[next].id);
  }

  function exportDecisions() {
    const rows = ITEMS
      .filter((item) => decisions[item.id])
      .map((item) => ({
        lexeme: item.lexeme,
        script: item.script,
        form: decisions[item.id].form,
        reviewer_note: decisions[item.id].reviewer_note || "",
      }));
    if (!rows.length) {
      toast("No decisions to export yet.");
      return;
    }
    const text = rows.map((row) => JSON.stringify(row)).join("\n") + "\n";
    const blob = new Blob([text], { type: "application/x-ndjson" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "script_review_decisions_" + new Date().toISOString().slice(0, 10) + ".jsonl";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Exported " + rows.length + " decision" + (rows.length === 1 ? "" : "s") + ".");
  }

  function toast(message) {
    const node = document.getElementById("toast");
    node.textContent = message;
    node.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove("show"), 2600);
  }

  document.getElementById("export").addEventListener("click", exportDecisions);
  document.getElementById("theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    document.getElementById("theme").textContent = next === "dark" ? "Light" : "Dark";
    try { localStorage.setItem(THEME_KEY, next); } catch (err) { /* theme is cosmetic */ }
  });
  document.querySelectorAll(".filter").forEach((button) => {
    button.addEventListener("click", () => {
      filter = button.dataset.filter;
      document.querySelectorAll(".filter").forEach((other) => other.classList.toggle("active", other === button));
      applyFilter();
    });
  });
  document.getElementById("unreviewed-only").addEventListener("change", (event) => {
    unreviewedOnly = event.target.checked;
    applyFilter();
  });

  document.addEventListener("keydown", (event) => {
    const tag = (event.target.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || event.target.isContentEditable;
    if (typing) {
      if (event.key === "Escape") event.target.blur();
      return;
    }
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const item = BY_ID.get(currentId);
    if (event.key === "j" || event.key === "ArrowDown") {
      event.preventDefault();
      move(1);
    } else if (event.key === "k" || event.key === "ArrowUp") {
      event.preventDefault();
      move(-1);
    } else if (/^[1-9]$/.test(event.key)) {
      if (!item) return;
      const candidate = item.candidates[Number(event.key) - 1];
      if (candidate) pick(item, candidate.form);
    } else if (event.key === "u" || event.key === "0") {
      if (item) keepUnclear(item);
    } else if (event.key === "n") {
      if (!item) return;
      const note = document.querySelector("#card-" + item.id + " .note");
      if (note && !note.disabled) note.focus();
    } else if (event.key === "e") {
      exportDecisions();
    }
  });

  document.getElementById("count-all").textContent = DATA.counts.total;
  document.getElementById("count-geez").textContent = DATA.counts.geez;
  document.getElementById("count-arabic").textContent = DATA.counts.arabic;
  try {
    const theme = localStorage.getItem(THEME_KEY);
    if (theme === "light" || theme === "dark") {
      document.documentElement.dataset.theme = theme;
      document.getElementById("theme").textContent = theme === "dark" ? "Light" : "Dark";
    }
  } catch (err) { /* theme is cosmetic */ }
  renderLegend();
  applyFilter();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
