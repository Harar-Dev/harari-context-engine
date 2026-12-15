# Attested concordance

`harari_ctx/concordance.py` answers one question about the 19,131-lexeme
lexicon: which lexemes actually occur in running text, and how often. Frequency
and attestation decide what the corpus platform should surface first and which
entries are dubious, so every count here comes from real source lines - nothing
is estimated.

```sh
python3 -m harari_ctx.concordance
python3 -m unittest tests.test_concordance
```

Outputs:

- `results/concordance.jsonl` - one record per **attested** lexeme
  (`lexeme`, `count`, `lines`, `sources`, `examples`, `match`), sorted by
  descending count.
- `results/concordance_report.json` - attestation counts, hapax, the top 100,
  per-source coverage, match levels, the count distribution, and the most
  frequent unmatched and ambiguous tokens.

## Inputs

| source | file | field |
|---|---|---|
| `hararibooks_harari` | `results/hararibooks_harari.jsonl` | `text` |
| `example_bank` | `results/example_bank.jsonl` | `text` |
| `parallel_corpus` | `results/parallel_corpus.jsonl` | `harari` |

Lexemes come from `results/lexicon_v1.json` (schema: `docs/lexicon_schema.md`),
and optional inflection links from `results/lemma_links.jsonl`.

Because two of the three inputs are dictionary-derived example banks, almost
every lexeme with an example is attested at least once. That is a property of
the inputs, not a claim that every lexeme occurs in ordinary prose: the
frequency ranking, not the bare attested/unattested split, is what separates
common words from citation-only ones.

## Tokenization

`tokenize(text)` keeps only Ethiopic syllable runs (U+1200-U+135A, plus the
combining marks U+135D-U+135F) and Latin letter runs (with combining marks).
Everything else separates tokens: whitespace, Ethiopic punctuation (`፣ ፡ ።`),
digits, Arabic script and symbols. Apostrophes stay inside a token because they
write the glottal stop, and some headwords begin with one (`'ddd ahli`). A
hyphen stays only between two word characters, so `yirgābgi-ma` is one token but
a stray trailing dash is not.

## Matching ladder

For each token position the longest span (up to 6 tokens, the longest lexicon
headword) is tried at each step in this order:

1. **`exact`** - `normalize(token)` equals a lexeme key or one of that
   lexeme's Latin/Ge'ez script forms. `normalize` strips diacritics, removes
   modifier letters, turns parentheses into spaces and casefolds, so `gar`
   reaches `gār`. If the normalized span is itself a lexeme key, that key wins
   over a script-form hit; otherwise a span with several candidate lexemes is
   **ambiguous**.
2. **`canonical`** - `to_canonical(token)` equals `to_canonical` of a Latin
   form. This unifies notation only (`x`/`ḫ`/`kh`, `ʾ`/`'`/`ʼ`, `č`/`ch`,
   `š`/`sh`, ...), never a phonemic contrast (see `docs/translit.md`).
3. **`lemma`** - the token is a headword in `lemma_links.jsonl` and its
   `base_headword` is a lexeme. Applied only when steps 1 and 2 fail, and
   recorded as `lemma` in the output.

The longest span wins inside a step, so an exact multiword headword beats its
own parts, and a matched span is consumed (the greedy longest-match rule also
used by `harari_ctx.examples.LexemeMatcher`).

Nothing else is merged. There is no edit distance, no stemming beyond the lemma
links, and no script conversion of Ge'ez text into Latin.

## Counting

- `count` - number of matched occurrences of the lexeme.
- `lines` - number of distinct `(source, line text)` pairs containing it.
- `sources` - occurrences per input file.
- `examples` - up to three distinct source lines with their source name.
- `match` - the strongest level at which the lexeme was ever matched
  (`exact` > `canonical` > `lemma`).

Tokens that match several lexemes equally well are counted as `ambiguous` and
tokens with no entry as `unmatched`; neither is assigned to a lexeme. Both are
counted per normalized token in the report, and per-source token coverage is
`matched_tokens / tokens`.

## Limits

- **Spelling noise.** OCR variants, optional parenthetical material written
  without a space (`(a)batala` vs `abatala`) and unattested script spellings do
  not match. No fuzzy matching is attempted, so some real occurrences stay
  unmatched.
- **Inflection.** An inflected form is only attributed to its base where
  `lemma_links.jsonl` has a link (933 links over the whole dictionary). Without
  a link it stays unmatched even if the base is in the lexicon.
- **Homography.** Short Ge'ez forms are shared by many lexemes (`ል` belongs to
  `-al`, `-lə`, `agal`, `al-`, ...). The ambiguity rule refuses to guess when a
  token has several candidates, but a token with exactly one candidate still
  counts for that lexeme - so frequencies of very short or bound lexemes are
  inflated by homography.
- **Mixed text.** The hararibooks archive and the parallel corpus contain
  Amharic, proper nouns and OCR debris; those tokens are unmatched rather than
  forced onto Harari lexemes.
- **Script.** Only Ethiopic and Latin runs are tokenized; Arabic-script
  material in the lexicon is never reached from these inputs.
