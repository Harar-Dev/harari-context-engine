# Script-conflict crosscheck

Two adjudication passes over the same 1,188 script-conflict items
(329 Ge'ez, 859 Arabic) were made independently, then compared item by item.
`results/script_adjudication_crosscheck.json` is the resulting artifact.

## Method

Each item is one lexeme and one script with two to four candidate spellings.
A pass chooses exactly one of that item's own candidates and writes a short
evidence string. Pass 2 was decided from:

- the whole corpus view (`harari_ctx.dataset.load_dataset` +
  `build_view`) over the 31,756-entry `dataset.slim.json`;
- `results/grammar_reference.json`;
- the TECkit Latin-to-script maps already in `data/script_maps/`.

For each candidate, pass 2 gathered:

1. exact matches against the matching entries' `headword_geez` /
   `headword_arabic` fields;
2. containment inside those fields;
3. prefix-stripped TECkit transliterations of the item's headwords;
4. a phoneme-fit score that keeps Harari's plain/emphatic contrasts distinct
   (`h`/`ḥ`, `t`/`ṭ`, `s`/`š`/`ṣ`, `d`/`ḍ`, `z`/`ẓ`);
5. a source weight for the entries that attest it (Leslau > Ritma Academy >
   Gey Sinan > community/OCR);
6. the lexicon attestation count and whole-corpus spelling frequency.

Candidates were ranked by those signals in that order. The evidence string in
`results/script_adjudication_choices_pass2.jsonl` names the first signal that
separated the winner from the runner-up and repeats the key numbers. In 31
items every signal tied and the first candidate was kept; the evidence says so.
The grammar reference contains Latin grammatical forms, not script spellings,
so it can confirm that a headword is a known grammatical form but cannot by
itself choose between two spellings.

Pass 1 was not used to build pass 2. Its evidence strings show a different
strategy, for example pairing a Ge'ez and an Arabic candidate by consonant
skeleton; that difference is visible only in the comparison, after both passes
existed.

## Independence rule

Before pass 2 started, `results/script_adjudication_choices.jsonl` was moved to
`.tmp/pass1_choices.jsonl`. It was not opened until
`results/script_adjudication_choices_pass2.jsonl` had all 1,188 records on
disk, and only then was it restored and compared. This is enforced by file
order and by the comparison being a separate step, **not by sandboxing**: a
reader of this repository cannot prove from the files alone that no peek
happened, only that the recorded order allows it.

## Agreement

| scope | compared | agree | flips | agreement |
| --- | ---: | ---: | ---: | ---: |
| all | 1,188 | 541 | 647 | 45.5% |
| Ge'ez | 329 | 199 | 130 | 60.5% |
| Arabic | 859 | 342 | 517 | 39.8% |

Every flip is stored with both forms and both evidence strings in the
artifact's `agreement.flips`. Ge'ez agrees much more often than Arabic,
consistent with the Arabic TECkit map's narrow upstream coverage and with the
many Arabic spelling variants (matres lectionis, `h`/`ḥ`, `t`/`ṭ`).

## Consolidated confidence

A choice is `high` only when both passes picked the same candidate. Any
disagreement, duplicate, invalid form or missing side stays `review`; there is
no third vote or tie-break.

| scope | high | review |
| --- | ---: | ---: |
| all | 541 | 647 |
| Ge'ez | 199 | 130 |
| Arabic | 342 | 517 |

## Limits

- Both passes were produced in this project by the same model family (SubQ).
  Agreement therefore measures **consistency, not independent truth**; two
  passes can agree and still be wrong.
- There is no external gold standard here. Corpus attestation is evidence of
  use, not proof of a canonical spelling, and some corpus sources are OCR or
  community-contributed.
- Pass 2 uses a fixed signal order. A different but defensible weighting could
  flip many of the 647 disagreements, especially the 686 items where the
  phoneme-fit score was the deciding signal.
- The consolidated `high` label means "both passes chose this form", not
  "verified".

## Reproduction

```sh
python -m harari_ctx.script_crosscheck
python -m unittest tests.test_script_crosscheck -v
```

`harari_ctx/script_crosscheck.py` validates both JSONL files (each id exactly
once, each form in that item's candidates), computes the per-script agreement,
lists every flip and writes the consolidated view. It is stdlib-only and does
not touch the CLI.
