"""Build the 200-entry human gold sample review page.

WHY: the project owes a human gold sample - real human verdicts on a random,
stratified set of lexicon entries - so that later claims about the lexicon can
be checked against a person instead of only against models. Reviewing 19,131
lexemes is impossible, so this module draws a deterministic 200-entry sample
and turns it into one offline html page.

The sample is stratified on purpose. A plain random draw would be dominated by
the biggest dictionary source and by barely-attested lexemes, and the 200
verdicts would say almost nothing about the smaller sources or about words the
corpus actually uses. The strata are documented in docs/gold_sample.md and
reproduced in the page subtitle, so the sample can be audited and regenerated.

The page deliberately does NOT contain the machine's cross-source opinion.
The human verdict has to be independent of the model or it measures agreement
with itself, not correctness. Only lexicon facts and concordance counts from
results/lexicon_v1.json and results/concordance.jsonl are embedded.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
from datetime import datetime, timezone
from pathlib import Path

#: Fixed seed. Changing it changes the sample, so it is part of the contract.
SEED = 20261216
SAMPLE_SIZE = 200
#: How many source labels get their own stratum; the rest share "other".
SOURCE_STRATA = 5
#: 1-2 corpus occurrences is weak evidence, 3+ is real attestation.
WEAK_MAX = 2
BUCKET_ORDER = ("attested", "weakly_attested", "unattested")

DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_CONCORDANCE = "results/concordance.jsonl"
DEFAULT_OUT = "docs/gold_sample.html"


def load_concordance_counts(path: str | Path = DEFAULT_CONCORDANCE) -> dict[str, int]:
    """Map lexeme key -> occurrence count from the concordance JSONL."""
    counts: dict[str, int] = {}
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            lexeme = row.get("lexeme")
            if isinstance(lexeme, str):
                counts[lexeme] = int(row.get("count") or 0)
    return counts


def concordance_bucket(count: int) -> str:
    """Bucket a raw occurrence count for stratification and the summary.

    WHY these cuts: 0 means the running text never uses the lexeme, 1-2 is a
    hapax or near-hapax (weak evidence), and 3+ is repeated use. With this cut
    the three buckets are 406 / 9,148 / 9,577 lexemes, so none of them is a
    rounding error.
    """
    if count <= 0:
        return "unattested"
    if count <= WEAK_MAX:
        return "weakly_attested"
    return "attested"


def rank_sources(lexemes: dict) -> list[str]:
    """Source labels ordered by how many lexemes attest them, then by name.

    WHY membership, not entry ids: a lexeme can be attested by several
    dictionaries and we only need a stable priority for assigning it to one
    stratum.
    """
    counts: collections.Counter = collections.Counter()
    for record in lexemes.values():
        for source in set(record.get("sources") or []):
            counts[source] += 1
    return [source for source, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def source_stratum(record: dict, ranking: list[str], top_n: int = SOURCE_STRATA) -> str:
    """Assign a lexeme to the highest-ranked source it attests, else "other".

    WHY highest-ranked: strata must be disjoint to allocate the sample, and a
    fixed priority is reproducible. A lexeme in both Gey Sinan and Leslau lands
    in Gey Sinan because that source ranks higher by lexeme coverage.
    """
    sources = set(record.get("sources") or [])
    for source in ranking[:top_n]:
        if source in sources:
            return source
    return "other"


def allocate(sizes: dict[tuple[str, str], int], total: int) -> dict[tuple[str, str], int]:
    """Split ``total`` over non-empty strata, proportional with at least one each.

    WHY a minimum of one: with 200 items over 18 strata a pure proportional
    split would give a small source zero cards, and then the sample could not
    say anything about it. One guaranteed card per non-empty stratum costs 18
    cards; the remaining 182 follow the stratum sizes by largest remainder.
    """
    strata = [key for key, size in sizes.items() if size > 0]
    if not strata or total <= 0:
        return {key: 0 for key in sizes}
    if total >= len(strata):
        alloc = {key: 1 for key in strata}
        remaining = total - len(strata)
    else:
        alloc = {key: 0 for key in strata}
        remaining = total
    population = sum(sizes[key] for key in strata)
    quotas = {key: (sizes[key] / population) * remaining for key in strata}
    for key in strata:
        alloc[key] += int(quotas[key])
    left = total - sum(alloc.values())
    order = sorted(strata, key=lambda key: (-(quotas[key] - int(quotas[key])), key))
    for key in order[:left]:
        alloc[key] += 1
    # Never ask for more members than a stratum has; hand the surplus to the
    # largest strata that still have room, deterministically.
    for key in strata:
        alloc[key] = min(alloc[key], sizes[key])
    left = total - sum(alloc.values())
    while left > 0:
        candidates = sorted(
            (key for key in strata if alloc[key] < sizes[key]),
            key=lambda key: (-sizes[key], key),
        )
        if not candidates:
            break
        for key in candidates:
            if left == 0:
                break
            alloc[key] += 1
            left -= 1
    return alloc


def draw_sample(
    lexemes: dict,
    counts: dict[str, int],
    seed: int = SEED,
    size: int = SAMPLE_SIZE,
    top_sources: int = SOURCE_STRATA,
) -> list[dict]:
    """Draw the deterministic stratified sample.

    Each stratum gets its own RNG seeded with ``seed|source|bucket`` so adding
    a new source cannot reshuffle the other strata, and the final order is
    shuffled with ``seed|order`` so the cards are not visually grouped by
    stratum (which could bias the reviewer).
    """
    ranking = rank_sources(lexemes)
    labeled: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for key, record in lexemes.items():
        stratum = (source_stratum(record, ranking, top_sources), concordance_bucket(counts.get(key, 0)))
        labeled[stratum].append(key)
    sizes = {stratum: len(members) for stratum, members in labeled.items()}
    allocation = allocate(sizes, size)

    source_rank = {source: index for index, source in enumerate(ranking[:top_sources] + ["other"])}
    bucket_rank = {bucket: index for index, bucket in enumerate(BUCKET_ORDER)}
    picked: list[dict] = []
    for stratum in sorted(labeled, key=lambda s: (source_rank[s[0]], bucket_rank[s[1]])):
        source, bucket = stratum
        rng = random.Random(f"{seed}|{source}|{bucket}")
        members = sorted(labeled[stratum])
        for key in rng.sample(members, allocation.get(stratum, 0)):
            picked.append(
                {
                    "lexeme": key,
                    "source_stratum": source,
                    "concordance_bucket": bucket,
                    "concordance_count": counts.get(key, 0),
                }
            )
    random.Random(f"{seed}|order").shuffle(picked)
    return picked


def _script_forms(record: dict) -> dict[str, list[dict]]:
    """Keep only the fields a reviewer needs from each script form group."""
    out: dict[str, list[dict]] = {}
    for script in ("latin", "geez", "arabic"):
        forms = []
        for entry in (record.get("scripts") or {}).get(script) or []:
            form = entry.get("form")
            if not form:
                continue
            forms.append({"form": form, "count": entry.get("count", 0)})
        out[script] = forms
    return out


def _senses(record: dict) -> list[dict]:
    """Unified senses with every exact source variant, nothing invented."""
    senses = []
    for sense in record.get("senses") or []:
        variants = []
        for variant in sense.get("variants") or []:
            variants.append(
                {
                    "gloss": variant.get("gloss"),
                    "count": variant.get("count", 0),
                    "sources": variant.get("sources") or [],
                }
            )
        senses.append({"canonical_gloss": sense.get("canonical_gloss"), "variants": variants})
    return senses


def build_payload(
    lexemes: dict,
    counts: dict[str, int],
    sample: list[dict],
    seed: int = SEED,
) -> dict:
    """Collect the 200 review cards with the context a human needs to judge them."""
    items = []
    for row in sample:
        key = row["lexeme"]
        record = lexemes.get(key) or {}
        items.append(
            {
                "id": key,
                "lexeme": key,
                "headwords": record.get("headwords") or [],
                "pos": record.get("pos") or [],
                "scripts": _script_forms(record),
                "senses": _senses(record),
                "concordance_count": row["concordance_count"],
                "concordance_bucket": row["concordance_bucket"],
                "sources": record.get("sources") or [],
            }
        )
    strata: collections.Counter = collections.Counter()
    for row in sample:
        strata[(row["source_stratum"], row["concordance_bucket"])] += 1
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "size": len(items),
        "items": items,
        "strata": [
            {"source": source, "concordance_bucket": bucket, "count": count}
            for (source, bucket), count in sorted(strata.items())
        ],
    }


def _json_for_script(payload: dict) -> str:
    """Serialize safely for an inline application/json block.

    WHY the ``</`` escape: a gloss could contain ``</script>`` and would end
    the block early; ``\\/`` is a valid JSON escape so the data is unchanged.
    """
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/")


def render_html(payload: dict) -> str:
    """Fill the single data slot of the offline page template."""
    return _HTML_TEMPLATE.replace("__GOLD_DATA__", _json_for_script(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.build_gold_page")
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON, help="lexicon_v1.json")
    parser.add_argument("--concordance", default=DEFAULT_CONCORDANCE, help="concordance.jsonl")
    parser.add_argument("--out", default=DEFAULT_OUT, help="output html")
    parser.add_argument("--seed", type=int, default=SEED, help="sampling seed")
    parser.add_argument("--size", type=int, default=SAMPLE_SIZE, help="sample size")
    args = parser.parse_args(argv)

    lexemes = json.loads(Path(args.lexicon).read_text(encoding="utf-8"))["lexemes"]
    counts = load_concordance_counts(args.concordance)
    sample = draw_sample(lexemes, counts, seed=args.seed, size=args.size)
    payload = build_payload(lexemes, counts, sample, seed=args.seed)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(payload), encoding="utf-8")

    print(f"sample={len(sample)} seed={args.seed} strata={len(payload['strata'])}")
    for row in payload["strata"]:
        print(f"  {row['count']:3d}  {row['source']} :: {row['concordance_bucket']}")
    print(f"wrote {out}")
    return 0


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Harari gold sample review</title>
<style>
:root {
  color-scheme: dark;
  --bg: #12100e;
  --panel: #1c1815;
  --panel-2: #26201b;
  --text: #f2e9de;
  --muted: #b3a495;
  --line: #3a3028;
  --accent: #d99a4e;
  --accent-ink: #1a130b;
  --good: #7bbf8a;
  --good-bg: #1b2f22;
  --warn: #d9b04e;
  --warn-bg: #332a12;
  --bad: #d97b6c;
  --bad-bg: #361e1a;
  --shadow: 0 1px 0 rgba(0,0,0,.45);
}
[data-theme="light"] {
  color-scheme: light;
  --bg: #fbf6ef;
  --panel: #ffffff;
  --panel-2: #f3ece2;
  --text: #241d16;
  --muted: #6d5f51;
  --line: #ded2c2;
  --accent: #a9631b;
  --accent-ink: #ffffff;
  --good: #1a7f37;
  --good-bg: #dafbe1;
  --warn: #8a6100;
  --warn-bg: #fff1c2;
  --bad: #b42318;
  --bad-bg: #ffe2dd;
  --shadow: 0 1px 0 rgba(36,29,22,.08);
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); }
body {
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif;
  font-size: 16px;
  line-height: 1.45;
  padding-bottom: 96px;
}
button, input, textarea { font: inherit; }
button { color: inherit; }
.topbar {
  position: sticky; top: 0; z-index: 20;
  background: var(--bg);
  border-bottom: 1px solid var(--line);
  padding: 10px 12px 8px;
  box-shadow: var(--shadow);
}
.topbar::before {
  content: ""; display: block; height: 4px; margin: -10px -12px 8px;
  background: repeating-linear-gradient(90deg,
    var(--accent) 0 8px, transparent 8px 14px,
    var(--good) 14px 18px, transparent 18px 26px);
  opacity: .75;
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
.btn.primary { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 650; }
.progress { margin-top: 10px; }
.bar { height: 8px; background: var(--panel-2); border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
.bar > span { display: block; height: 100%; width: 0; background: var(--accent); transition: width .18s ease; }
.progress-meta { display: flex; justify-content: space-between; gap: 8px; margin-top: 4px; color: var(--muted); font-size: .76rem; font-variant-numeric: tabular-nums; }
.filters { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; align-items: center; }
.toggle { display: inline-flex; gap: 6px; align-items: center; color: var(--muted); font-size: .78rem; }
.toggle input { accent-color: var(--accent); width: 16px; height: 16px; }
.legend-inline { margin-left: auto; color: var(--muted); font-size: .76rem; font-variant-numeric: tabular-nums; }
main { padding: 0 12px; }
.card {
  background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
  padding: 14px; margin: 12px auto; max-width: 920px;
}
.card.current { outline: 2px solid var(--accent); outline-offset: 1px; }
.card.done { border-color: var(--good); }
.card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.lexeme { font-size: 1.18rem; font-weight: 650; overflow-wrap: anywhere; }
.badge {
  flex-shrink: 0; font-size: .68rem; text-transform: uppercase; letter-spacing: .07em;
  border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; color: var(--muted);
}
.badge.attested { color: var(--good); border-color: var(--good); }
.badge.weakly_attested { color: var(--warn); border-color: var(--warn); }
.meta { color: var(--muted); font-size: .82rem; margin-top: 3px; overflow-wrap: anywhere; }
.meta b { color: var(--text); font-weight: 600; }
.scripts { display: grid; gap: 6px; margin-top: 10px; }
.script-row { display: flex; gap: 8px; align-items: baseline; background: var(--panel-2); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; }
.script-name { flex-shrink: 0; width: 52px; color: var(--muted); font-size: .72rem; text-transform: uppercase; letter-spacing: .06em; }
.forms { display: flex; flex-wrap: wrap; gap: 6px 12px; }
.form { overflow-wrap: anywhere; }
.form.rtl { direction: rtl; font-family: "Noto Naskh Arabic", "Amiri", "Scheherazade New", serif; }
.form-count { color: var(--muted); font-size: .76rem; }
.senses { display: grid; gap: 8px; margin-top: 10px; }
.sense { border-left: 3px solid var(--accent); padding: 4px 0 4px 10px; }
.sense-head { display: flex; gap: 8px; align-items: baseline; }
.sense-n { color: var(--muted); font-size: .72rem; font-variant-numeric: tabular-nums; }
.gloss { font-weight: 600; overflow-wrap: anywhere; }
.variants { display: grid; gap: 2px; margin-top: 3px; }
.variant { font-size: .82rem; color: var(--muted); overflow-wrap: anywhere; }
.variant-gloss { color: var(--text); }
.variant-count { margin-left: 4px; font-variant-numeric: tabular-nums; }
.variant-sources { margin-left: 4px; }
.sources-line { margin-top: 10px; color: var(--muted); font-size: .78rem; overflow-wrap: anywhere; }
.sources-line b { color: var(--text); font-weight: 600; }
.verdicts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 14px; }
.verdict {
  background: var(--panel-2); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 8px; cursor: pointer; min-height: 48px; display: flex; gap: 8px;
  align-items: center; justify-content: center;
}
.verdict:hover { border-color: var(--accent); }
.verdict .kbd {
  min-width: 22px; height: 22px; display: inline-grid; place-items: center;
  border: 1px solid var(--line); border-radius: 5px; color: var(--muted); font-size: .72rem;
}
.verdict.picked { font-weight: 650; }
.verdict[data-verdict="correct"].picked { border-color: var(--good); background: var(--good-bg); color: var(--good); }
.verdict[data-verdict="partial"].picked { border-color: var(--warn); background: var(--warn-bg); color: var(--warn); }
.verdict[data-verdict="incorrect"].picked { border-color: var(--bad); background: var(--bad-bg); color: var(--bad); }
.fields { display: grid; gap: 8px; margin-top: 10px; }
.field { width: 100%; background: var(--panel-2); color: var(--text); border: 1px solid var(--line); border-radius: 8px; padding: 10px; min-height: 42px; }
.field:focus { outline: none; border-color: var(--accent); }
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
  h1 { font-size: 1.2rem; }
  main { padding: 0 20px; }
}
</style>
</head>
<body>
<header class="topbar">
  <div class="title-row">
    <div>
      <h1>Harari gold sample review</h1>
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
    <label class="toggle"><input type="checkbox" id="unreviewed-only"> Unreviewed only</label>
    <span class="legend-inline" id="verdict-counts"></span>
  </nav>
</header>
<main id="list"></main>
<div class="empty" id="empty" hidden>No entries match this filter.</div>
<footer class="hint">
  <span><b>j</b>/<b>k</b> next/prev</span>
  <span><b>1</b> correct</span>
  <span><b>2</b> partial</span>
  <span><b>3</b> incorrect</span>
  <span><b>g</b> corrected gloss</span>
  <span><b>n</b> note</span>
  <span><b>e</b> export</span>
</footer>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<script type="application/json" id="gold-data">__GOLD_DATA__</script>
<script>
(() => {
  "use strict";
  const DATA = JSON.parse(document.getElementById("gold-data").textContent);
  const ITEMS = DATA.items || [];
  ITEMS.forEach((item, index) => { item.idx = index; });
  const BY_LEXEME = new Map(ITEMS.map((item) => [item.lexeme, item]));
  const STORAGE_KEY = "harari.goldReview.v1";
  const THEME_KEY = "harari.goldReview.theme";
  const SCRIPT_LABEL = { latin: "Latin", geez: "Ge'ez", arabic: "Arabic" };
  const BUCKET_LABEL = { attested: "attested", weakly_attested: "weakly attested", unattested: "unattested" };
  const VERDICTS = ["correct", "partial", "incorrect"];

  let decisions = loadDecisions();
  let unreviewedOnly = false;
  let visible = [];
  let currentLexeme = null;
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
      else node.setAttribute(key, value);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined) continue;
      node.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid);
    }
    return node;
  }

  function decisionFor(item) {
    return decisions[item.lexeme] || null;
  }

  function verdictOf(item) {
    const decision = decisionFor(item);
    return decision && VERDICTS.includes(decision.verdict) ? decision.verdict : null;
  }

  function renderCard(item) {
    const decision = decisionFor(item) || {};
    const verdict = verdictOf(item);
    const card = el("article", {
      class: "card" + (verdict ? " done" : "") + (item.lexeme === currentLexeme ? " current" : ""),
      id: "card-" + item.idx,
      "data-lexeme": item.lexeme,
    });
    card.addEventListener("click", (event) => {
      if (event.target.closest("button, input, textarea, label")) return;
      setCurrent(item.lexeme);
    });

    card.appendChild(
      el("div", { class: "card-head" },
        el("div", { class: "lexeme", text: item.lexeme }),
        el("span", { class: "badge " + item.concordance_bucket, text: BUCKET_LABEL[item.concordance_bucket] || item.concordance_bucket })
      )
    );

    const context = [];
    if (item.headwords && item.headwords.length) context.push("headwords: " + item.headwords.join(" / "));
    if (item.pos && item.pos.length) context.push("pos: " + item.pos.join(", "));
    if (context.length) card.appendChild(el("div", { class: "meta", text: context.join(" · ") }));

    const scripts = el("div", { class: "scripts" });
    for (const script of ["latin", "geez", "arabic"]) {
      const forms = item.scripts[script] || [];
      if (!forms.length) continue;
      const row = el("div", { class: "script-row" });
      row.appendChild(el("span", { class: "script-name", text: SCRIPT_LABEL[script] }));
      const wrap = el("div", { class: "forms" });
      for (const form of forms) {
        wrap.appendChild(el("span", { class: "form" + (script === "arabic" ? " rtl" : "") },
          el("span", { text: form.form }),
          el("span", { class: "form-count", text: " ×" + form.count })
        ));
      }
      row.appendChild(wrap);
      scripts.appendChild(row);
    }
    if (scripts.childNodes.length) card.appendChild(scripts);

    const senses = el("div", { class: "senses" });
    (item.senses || []).forEach((sense, index) => {
      const box = el("div", { class: "sense" });
      box.appendChild(el("div", { class: "sense-head" },
        el("span", { class: "sense-n", text: "s" + (index + 1) }),
        el("span", { class: "gloss", text: sense.canonical_gloss || "(no gloss)" })
      ));
      const variants = el("div", { class: "variants" });
      (sense.variants || []).forEach((variant) => {
        variants.appendChild(el("div", { class: "variant" },
          el("span", { class: "variant-gloss", text: variant.gloss || "(empty)" }),
          el("span", { class: "variant-count", text: "×" + variant.count }),
          variant.sources && variant.sources.length
            ? el("span", { class: "variant-sources", text: " - " + variant.sources.join("; ") })
            : null
        ));
      });
      box.appendChild(variants);
      senses.appendChild(box);
    });
    if (senses.childNodes.length) card.appendChild(senses);

    card.appendChild(el("div", { class: "sources-line" },
      el("b", { text: "Concordance: " }),
      item.concordance_count + " occurrence" + (item.concordance_count === 1 ? "" : "s") +
        " (" + (BUCKET_LABEL[item.concordance_bucket] || item.concordance_bucket) + ")"
    ));
    card.appendChild(el("div", { class: "sources-line" },
      el("b", { text: "Sources: " }),
      item.sources && item.sources.length ? item.sources.join("; ") : "none recorded"
    ));

    const verdicts = el("div", { class: "verdicts" });
    for (const value of VERDICTS) {
      const picked = verdict === value;
      const button = el("button", {
        class: "verdict" + (picked ? " picked" : ""),
        type: "button",
        "data-verdict": value,
        "aria-pressed": picked ? "true" : "false",
      },
        el("span", { class: "kbd", text: String(VERDICTS.indexOf(value) + 1) }),
        el("span", { text: value.charAt(0).toUpperCase() + value.slice(1) })
      );
      button.addEventListener("click", () => setVerdict(item, value));
      verdicts.appendChild(button);
    }
    card.appendChild(verdicts);

    const fields = el("div", { class: "fields" });
    const corrected = el("input", {
      class: "field corrected",
      type: "text",
      placeholder: "Corrected gloss (optional; empty means the senses are fine)",
      value: decision.corrected_gloss || "",
    });
    corrected.addEventListener("input", () => setField(item, "corrected_gloss", corrected.value));
    const note = el("input", {
      class: "field note",
      type: "text",
      placeholder: "Note (optional)",
      value: decision.note || "",
    });
    note.addEventListener("input", () => setField(item, "note", note.value));
    fields.appendChild(corrected);
    fields.appendChild(note);
    card.appendChild(fields);

    return card;
  }

  function renderList() {
    const list = document.getElementById("list");
    list.replaceChildren(...visible.map(renderCard));
    document.getElementById("empty").hidden = visible.length > 0;
  }

  function applyFilter() {
    visible = ITEMS.filter((item) => !(unreviewedOnly && verdictOf(item)));
    if (!visible.some((item) => item.lexeme === currentLexeme)) {
      currentLexeme = visible.length ? visible[0].lexeme : null;
    }
    renderList();
    updateProgress();
    if (currentLexeme) scrollCard(currentLexeme);
  }

  function setVerdict(item, verdict) {
    const previous = decisions[item.lexeme] || {};
    decisions[item.lexeme] = {
      verdict: verdict,
      corrected_gloss: previous.corrected_gloss || "",
      note: previous.note || "",
      updated_at: new Date().toISOString(),
    };
    saveDecisions();
    setCurrent(item.lexeme);
    updateCard(item);
    updateProgress();
  }

  function setField(item, field, value) {
    const decision = decisions[item.lexeme] || { verdict: null, corrected_gloss: "", note: "" };
    decision[field] = value;
    decision.updated_at = new Date().toISOString();
    decisions[item.lexeme] = decision;
    saveDecisions();
    updateProgress();
  }

  function updateCard(item) {
    const card = document.getElementById("card-" + item.idx);
    if (!card) return;
    const verdict = verdictOf(item);
    card.classList.toggle("done", Boolean(verdict));
    card.querySelectorAll(".verdict").forEach((button) => {
      const picked = verdict === button.dataset.verdict;
      button.classList.toggle("picked", picked);
      button.setAttribute("aria-pressed", picked ? "true" : "false");
    });
  }

  function updateProgress() {
    const total = ITEMS.length;
    const reviewed = ITEMS.filter((item) => verdictOf(item));
    const counts = { correct: 0, partial: 0, incorrect: 0 };
    for (const item of reviewed) counts[verdictOf(item)] += 1;
    const pct = total ? (reviewed.length / total) * 100 : 0;
    document.getElementById("progress-fill").style.width = pct + "%";
    document.getElementById("progress-text").textContent = reviewed.length + " / " + total + " reviewed";
    document.getElementById("progress-pct").textContent = pct.toFixed(1) + "%";
    document.getElementById("verdict-counts").textContent =
      "correct " + counts.correct + " · partial " + counts.partial + " · incorrect " + counts.incorrect;
    document.getElementById("subtitle").textContent =
      total + " entries · seed " + DATA.seed +
      " · stratified by dictionary source and concordance bucket · verdicts stay in this browser";
  }

  function setCurrent(lexeme) {
    if (!lexeme) return;
    currentLexeme = lexeme;
    document.querySelectorAll(".card.current").forEach((card) => card.classList.remove("current"));
    const item = BY_LEXEME.get(lexeme);
    const card = item ? document.getElementById("card-" + item.idx) : null;
    if (card) card.classList.add("current");
    scrollCard(lexeme);
  }

  function scrollCard(lexeme) {
    const item = BY_LEXEME.get(lexeme);
    const card = item ? document.getElementById("card-" + item.idx) : null;
    if (card) card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function move(delta) {
    if (!visible.length) return;
    let index = visible.findIndex((item) => item.lexeme === currentLexeme);
    if (index === -1) index = delta > 0 ? -1 : visible.length;
    const next = Math.max(0, Math.min(visible.length - 1, index + delta));
    setCurrent(visible[next].lexeme);
  }

  function exportDecisions() {
    const rows = ITEMS
      .filter((item) => verdictOf(item))
      .map((item) => {
        const decision = decisions[item.lexeme];
        return {
          lexeme: item.lexeme,
          verdict: decision.verdict,
          corrected_gloss: (decision.corrected_gloss || "").trim() || null,
          note: (decision.note || "").trim() || null,
        };
      });
    if (!rows.length) {
      toast("No verdicts to export yet.");
      return;
    }
    const text = rows.map((row) => JSON.stringify(row)).join("\n") + "\n";
    const blob = new Blob([text], { type: "application/x-ndjson" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "gold_sample_verdicts_" + new Date().toISOString().slice(0, 10) + ".jsonl";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Exported " + rows.length + " verdict" + (rows.length === 1 ? "" : "s") + ".");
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
    const item = currentLexeme ? BY_LEXEME.get(currentLexeme) : null;
    if (event.key === "j" || event.key === "ArrowDown") {
      event.preventDefault();
      move(1);
    } else if (event.key === "k" || event.key === "ArrowUp") {
      event.preventDefault();
      move(-1);
    } else if (/^[123]$/.test(event.key)) {
      if (!item) return;
      setVerdict(item, VERDICTS[Number(event.key) - 1]);
    } else if (event.key === "g") {
      if (!item) return;
      const field = document.querySelector("#card-" + item.idx + " .corrected");
      if (field) field.focus();
    } else if (event.key === "n") {
      if (!item) return;
      const field = document.querySelector("#card-" + item.idx + " .note");
      if (field) field.focus();
    } else if (event.key === "e") {
      exportDecisions();
    }
  });

  try {
    const theme = localStorage.getItem(THEME_KEY);
    if (theme === "light" || theme === "dark") {
      document.documentElement.dataset.theme = theme;
      document.getElementById("theme").textContent = theme === "dark" ? "Light" : "Dark";
    }
  } catch (err) { /* theme is cosmetic */ }
  applyFilter();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
