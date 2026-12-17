"""Build the static demo page for Tuesday's 08:15 demo.

WHY a generator instead of a hand-written page: a demo page that shows numbers
is only honest if every number can be traced back to an artifact.  Typing
"19,131" into HTML makes it a claim nobody can check; reading it from
``results/lexicon_v1.json`` makes it a value that changes when the artifact
changes.  The template therefore contains no statistics at all - only
``{{placeholders}}`` that this module fills from files.

WHY examples are collected, never written: the same rule applies to the
translation cards.  If ``SUBQ_API_KEY`` is set we ask the real in-context engine
and record its output; otherwise we reuse rows already saved in
``results/translate_eval.json`` and label them as saved stub output.  An example
that did not come from one of those two places is never rendered.

Everything is stdlib and offline: the page is one self-contained HTML file with
no network requests, so the demo works on a laptop with no internet.
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Artifact -> the one fact it is allowed to contribute to the page.
ARTIFACTS = {
    "retrieval": "results/retrieval_eval.json",
    "mt_narrow": "results/mt_run1_eval.json",
    "mt_wide": "results/mt_run2_wide_eval.json",
    "master_parallel": "results/master_parallel_report.json",
    "lexicon": "results/lexicon_v1.json",
    "translate_eval": "results/translate_eval.json",
}
DEFAULT_OUT = "docs/demo/index.html"
DEFAULT_EXAMPLES_OUT = "results/demo_examples.json"

#: How many saved rows the page shows, and how many live engine calls it makes.
SAVED_LIMIT = 4
ENGINE_LIMIT = 3

DIRECTION_LABEL = {
    "en-har": "English &rarr; Harari",
    "am-har": "Amharic &rarr; Harari",
    "har-en": "Harari &rarr; English",
}


def default_paths(root: Path = ROOT) -> dict[str, Path]:
    """Resolve the artifact table against a repository root."""
    return {name: Path(root) / rel for name, rel in ARTIFACTS.items()}


def load_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _count(value: object) -> str:
    """Thousands-separated integer, exactly as the artifact stores it."""
    return f"{int(value):,}"


def _percent(fraction: object) -> str:
    """0.9813 -> "98.1", 1.0 -> "100".

    One decimal is enough to show the gap between top-1 and top-5 and avoids
    printing "100.0%" when the artifact means a clean 100%.
    """
    text = f"{float(fraction) * 100:.1f}"
    return text[:-2] if text.endswith(".0") else text


def _chrf(value: object) -> str:
    """Keep the artifact's precision without padding fake trailing zeros."""
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return text or "0"


def build_figures(paths: dict[str, Path]) -> dict[str, str]:
    """Read the headline numbers out of their artifacts.

    WHY this exact set: these are the claims the demo makes - lexicon size,
    parallel data size, retrieval hits and the two MT chrF lab numbers.  Each
    one is indexed by artifact key so the source footnote in the page is the
    same fact, not a second copy.
    """
    retrieval = load_json(paths["retrieval"])["scores"]["ALL"]
    master = load_json(paths["master_parallel"])["totals"]
    lexicon = load_json(paths["lexicon"])["stats"]
    mt_narrow = load_json(paths["mt_narrow"])
    mt_wide = load_json(paths["mt_wide"])
    return {
        "lexemes": _count(lexicon["lexemes"]),
        "parallel_pairs": _count(master["unique_pairs"]),
        "retrieval_top1": _percent(retrieval["top1"]),
        "retrieval_top5": _percent(retrieval["top5"]),
        "mt_narrow_chrf": _chrf(mt_narrow["overall"]["chrf"]),
        "mt_wide_chrf": _chrf(mt_wide["overall"]["chrf"]),
        "mt_eval_rows": _count(mt_wide["sentences"]),
    }


def _saved_rows(paths: dict[str, Path]) -> tuple[str, list[dict]]:
    document = load_json(paths["translate_eval"])
    direction = document.get("direction") or "en-har"
    rows = [row for row in document.get("rows") or [] if row.get("output")]
    return direction, rows


def _default_translate(text: str, direction: str) -> dict:
    """Call the real in-context engine only when a request is actually made."""
    from .translate import TARGET_SCRIPT, translate

    return translate(text, direction, script=TARGET_SCRIPT[direction])


def collect_examples(
    paths: dict[str, Path],
    *,
    api_key: str | None = None,
    translate_fn=None,
    limit: int = SAVED_LIMIT,
) -> dict:
    """Return the examples document, with provenance, for the page.

    WHY the saved rows are reused rather than paraphrased: the committed
    evaluation was an offline nearest-example stub, so its outputs are real
    engine-plumbing output, not model translations.  Labelling them "saved"
    keeps the demo from implying the model ran when it did not.
    """
    direction, rows = _saved_rows(paths)

    if api_key:
        call = translate_fn or _default_translate
        live: list[dict] = []
        for row in rows[:ENGINE_LIMIT]:
            result = call(row["input"], direction)
            if not result.get("translation"):
                continue
            live.append(
                {
                    "direction": direction,
                    "input": row["input"],
                    "output": result["translation"],
                    "reference": row.get("reference", ""),
                    "confidence": result.get("confidence", ""),
                    "model_confidence": result.get("model_confidence"),
                    "provenance": "engine",
                    "source": "harari_ctx.translate",
                }
            )
        if live:
            return {
                "generated_by": "harari_ctx.build_demo_page",
                "provenance": "engine",
                "source_artifact": "harari_ctx.translate",
                "note": "Live output of the in-context engine; confidence is derived from evidence.",
                "examples": live,
            }

    picked = []
    for row in rows[:limit]:
        picked.append(
            {
                "direction": direction,
                "input": row["input"],
                "output": row["output"],
                "reference": row.get("reference", ""),
                "confidence": row.get("confidence", ""),
                "provenance": "saved",
                "source": "results/translate_eval.json",
            }
        )
    return {
        "generated_by": "harari_ctx.build_demo_page",
        "provenance": "saved",
        "source_artifact": "results/translate_eval.json",
        "note": (
            "Saved outputs: SUBQ_API_KEY was not set, so no model was called. "
            "The committed run used the offline nearest-example stub - these cards "
            "show retrieval, not model quality."
        ),
        "examples": picked,
    }


def _provenance_line(example: dict) -> str:
    if example.get("provenance") == "engine":
        return f"engine output &middot; {html.escape(example.get('source', 'harari_ctx.translate'))}"
    return (
        f"saved output &middot; {html.escape(example.get('source', 'results/translate_eval.json'))}"
        " &middot; offline stub, no model called"
    )


def render_example(example: dict) -> str:
    """One card. Every value is escaped; Ge'ez gets its own font class."""
    direction = example.get("direction", "")
    label = DIRECTION_LABEL.get(direction, html.escape(direction))
    confidence = example.get("confidence") or "unknown"
    reference = example.get("reference") or ""
    reference_html = (
        f'<p class="ex-ref">corpus reference <span class="harari">{html.escape(reference)}</span></p>'
        if reference
        else ""
    )
    return f"""      <article class="example" data-provenance="{html.escape(example.get('provenance', ''))}">
        <div class="ex-meta"><span class="tag">{label}</span><span class="tag tag-conf">confidence: {html.escape(confidence)}</span></div>
        <p class="ex-in">{html.escape(example.get('input', ''))}</p>
        <p class="ex-out harari">{html.escape(example.get('output', ''))}</p>
        {reference_html}
        <p class="ex-src">{_provenance_line(example)}</p>
      </article>"""


def render_examples(document: dict) -> str:
    cards = [render_example(example) for example in document.get("examples") or []]
    return "\n".join(cards)


def fill_template(template: str, values: dict[str, str]) -> str:
    """Replace ``{{name}}`` slots and refuse to ship an unfilled one.

    WHY fail loudly: a leftover placeholder would show up in the demo as
    ``{{mt_wide_chrf}}``, which is worse than a build error.
    """
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", str(value))
    if "{{" in out or "}}" in out:
        raise ValueError("unfilled template placeholder")
    return out


def render_page(figures: dict[str, str], examples: dict) -> str:
    """Fill the static template with artifact values and example cards."""
    values = dict(figures)
    values["example_cards"] = render_examples(examples)
    values["examples_note"] = html.escape(examples.get("note", ""))
    return fill_template(_HTML_TEMPLATE, values)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.build_demo_page")
    parser.add_argument("--out", default=str(ROOT / DEFAULT_OUT), help="output html")
    parser.add_argument(
        "--examples-out",
        default=str(ROOT / DEFAULT_EXAMPLES_OUT),
        help="examples document with provenance",
    )
    parser.add_argument("--root", default=str(ROOT), help="repository root for artifacts")
    args = parser.parse_args(argv)

    paths = default_paths(Path(args.root))
    figures = build_figures(paths)

    import os

    api_key = os.environ.get("SUBQ_API_KEY")
    examples = collect_examples(paths, api_key=api_key)

    examples_out = Path(args.examples_out)
    examples_out.parent.mkdir(parents=True, exist_ok=True)
    examples_out.write_text(json.dumps(examples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_page(figures, examples), encoding="utf-8")

    print(f"examples={len(examples['examples'])} provenance={examples['provenance']}")
    print(f"wrote {examples_out}")
    print(f"wrote {out}")
    return 0


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Harari Context Engine - demo</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #050505;
    --surface: #1A1A1A;
    --surface-2: #222020;
    --copper: #B87333;
    --copper-soft: #D9A066;
    --text: #EDE4D8;
    --muted: #A79A8B;
    --line: #332C25;
    --good: #8FAE7E;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: "DM Sans", "Segoe UI", system-ui, -apple-system, sans-serif;
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }
  .harari { font-family: "Abyssinica SIL", "Noto Sans Ethiopic", "DM Sans", serif; }
  h1, h2, h3 {
    font-family: "Syne", "DM Sans", "Segoe UI", system-ui, sans-serif;
    font-weight: 700;
    letter-spacing: -0.01em;
  }
  a { color: var(--copper-soft); text-decoration: none; }
  a:hover { text-decoration: underline; }
  .wrap { max-width: 1080px; margin: 0 auto; padding: 0 24px; }

  header.hero { padding: 72px 0 48px; border-bottom: 1px solid var(--line); }
  .eyebrow {
    margin: 0 0 18px; color: var(--copper); text-transform: uppercase;
    letter-spacing: .22em; font-size: 12px; font-weight: 600;
  }
  h1 { font-size: clamp(32px, 5vw, 56px); line-height: 1.05; margin: 0 0 20px; max-width: 18ch; }
  .lede { margin: 0; max-width: 62ch; color: var(--muted); font-size: 17px; }

  section { padding: 48px 0; border-bottom: 1px solid var(--line); }
  section:last-of-type { border-bottom: 0; }
  h2 { font-size: 24px; margin: 0 0 8px; }
  .section-note { margin: 0 0 28px; color: var(--muted); font-size: 14px; max-width: 70ch; }

  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 16px; }
  .stat {
    background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
    padding: 22px 22px 18px; display: flex; flex-direction: column; gap: 6px;
  }
  .stat-value {
    font-family: "Syne", "DM Sans", sans-serif; font-size: 40px; font-weight: 700;
    color: var(--copper-soft); line-height: 1; letter-spacing: -0.02em;
  }
  .stat-value .unit { font-size: 18px; color: var(--muted); margin-left: 3px; }
  .stat-label { font-weight: 600; font-size: 15px; }
  .stat-sub { color: var(--muted); font-size: 13px; }
  .stat-src {
    margin-top: auto; padding-top: 10px; border-top: 1px solid var(--line);
    color: #8A7D6E; font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: 11px;
  }
  .lab {
    display: inline-block; margin-left: 6px; padding: 1px 6px; border: 1px solid var(--copper);
    border-radius: 999px; color: var(--copper); font-size: 10px; text-transform: uppercase;
    letter-spacing: .08em; vertical-align: middle;
  }

  .examples { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 16px; }
  .example {
    background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
    padding: 20px; display: flex; flex-direction: column; gap: 10px;
  }
  .ex-meta { display: flex; flex-wrap: wrap; gap: 8px; }
  .tag {
    border: 1px solid var(--line); border-radius: 999px; padding: 2px 9px;
    color: var(--muted); font-size: 11px; letter-spacing: .04em; text-transform: uppercase;
  }
  .tag-conf { color: var(--copper-soft); border-color: #4A3A2A; }
  .ex-in { margin: 4px 0 0; color: var(--muted); font-size: 14px; }
  .ex-out { margin: 0; font-size: 24px; line-height: 1.3; color: var(--text); }
  .ex-ref { margin: 0; color: var(--muted); font-size: 12px; }
  .ex-src {
    margin: auto 0 0; padding-top: 10px; border-top: 1px solid var(--line);
    color: #8A7D6E; font-size: 11px;
  }

  .steps { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; counter-reset: step; }
  .steps li {
    background: var(--surface); border: 1px solid var(--line); border-radius: 14px;
    padding: 22px; position: relative;
  }
  .steps li::before {
    counter-increment: step; content: counter(step, decimal-leading-zero);
    color: var(--copper); font-family: "Syne", sans-serif; font-size: 12px; letter-spacing: .12em;
  }
  .steps h3 { margin: 8px 0 6px; font-size: 18px; }
  .steps p { margin: 0; color: var(--muted); font-size: 14px; }

  .links { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; }
  .links a {
    display: block; background: var(--surface); border: 1px solid var(--line);
    border-radius: 14px; padding: 20px 22px; color: var(--text);
  }
  .links a:hover { border-color: var(--copper); text-decoration: none; }
  .links strong { display: block; font-family: "Syne", sans-serif; font-size: 18px; color: var(--copper-soft); }
  .links span { display: block; margin-top: 4px; color: var(--muted); font-size: 13px; }

  footer { padding: 32px 0 64px; color: #8A7D6E; font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">

  <header class="hero">
    <p class="eyebrow">Harar Context Engine</p>
    <h1>Harari translation, built on the whole corpus</h1>
    <p class="lede">The whole-context translation engine, the unified lexicon and the measured MT results. Every figure below is read from a committed artifact when this page is built.</p>
  </header>

  <section id="numbers">
    <h2>Headline numbers</h2>
    <p class="section-note">Generated by <code>harari_ctx/build_demo_page.py</code> from <code>results/</code>; no number on this page is typed by hand.</p>
    <div class="stats">

      <div class="stat">
        <div class="stat-value">{{lexemes}}</div>
        <div class="stat-label">lexemes</div>
        <div class="stat-sub">one record per unified headword</div>
        <div class="stat-src">results/lexicon_v1.json</div>
      </div>

      <div class="stat">
        <div class="stat-value">{{parallel_pairs}}</div>
        <div class="stat-label">parallel pairs</div>
        <div class="stat-sub">deduplicated across every aligned source</div>
        <div class="stat-src">results/master_parallel_report.json</div>
      </div>

      <div class="stat">
        <div class="stat-value">{{retrieval_top1}}<span class="unit">%</span></div>
        <div class="stat-label">retrieval top-1</div>
        <div class="stat-sub">top-5 {{retrieval_top5}}% on covered words; an unseen form returns no candidate</div>
        <div class="stat-src">results/retrieval_eval.json</div>
      </div>

      <div class="stat">
        <div class="stat-value">{{mt_wide_chrf}}</div>
        <div class="stat-label">MT chrF, wide LoRA <span class="lab">lab number</span></div>
        <div class="stat-sub">narrow LoRA {{mt_narrow_chrf}} &middot; single-reference chrF on {{mt_eval_rows}} eval rows; not product quality</div>
        <div class="stat-src">results/mt_run2_wide_eval.json &middot; results/mt_run1_eval.json</div>
      </div>

    </div>
  </section>

  <section id="examples">
    <h2>Example translations</h2>
    <p class="section-note">{{examples_note}}</p>
    <div class="examples">
{{example_cards}}
    </div>
  </section>

  <section id="how">
    <h2>How it works</h2>
    <ol class="steps">
      <li>
        <h3>Retrieval</h3>
        <p>The input is matched against every lexeme spelling and gloss and against the parallel corpus, so the evidence that actually touches it is selected first.</p>
      </li>
      <li>
        <h3>Whole-context engine</h3>
        <p>One request carries the matched terms, the nearest parallel examples and an attested grammar slice. The reply must fit a strict schema, or the engine returns an explicit empty answer.</p>
      </li>
      <li>
        <h3>Confidence</h3>
        <p>Published confidence is computed from term coverage, round trip and example overlap - evidence a reader can inspect, not the model's own label.</p>
      </li>
    </ol>
  </section>

  <section id="links">
    <h2>Explore the corpus</h2>
    <div class="links">
      <a href="https://corpus.harar.dev">
        <strong>corpus.harar.dev</strong>
        <span>Parallel texts and running-text evidence behind the alignment.</span>
      </a>
      <a href="https://dictionary.harar.dev">
        <strong>dictionary.harar.dev</strong>
        <span>The unified lexicon, with senses, scripts and provenance.</span>
      </a>
    </div>
  </section>

  <footer>
    Static page, generated offline from committed artifacts. No network requests, no emoji, no hand-typed statistics.
  </footer>

</div>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
