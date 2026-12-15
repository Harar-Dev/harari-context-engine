# Attested example bank

`harari_ctx.examples` turns every example phrase/sentence in the merged
dictionary and every aligned Harari<->English/Amharic pair into one
deduplicated JSONL stream with provenance. It is the raw material for the
corpus platform, grammar checking and downstream model work.

The bank is descriptive, not generative:

- `text` is exactly the spelling the source gives (whitespace collapsed only).
- `canonical` is a separate deduplication key, never a replacement.
- `translation` and `literal_translation` come only from the sources.

## Inputs

| Input | Used for |
| --- | --- |
| `dataset.slim.json` | examples at `entry.senses[].examples[]` |
| `results/parallel_corpus.jsonl` | aligned Harari<->parallel pairs |
| `results/lexicon_v1.json` | the 19,131-lexeme inventory matched inside examples |

Example objects in the dataset are not uniform. The reader handles the keys
that occur: `text`, `translation`, `literal_translation` (also spelled
`literal`), `type`, plus provenance from the entry (`id`, `source.label`,
`source.page`, `source.method`).

## Outputs

```
results/example_bank.jsonl     one JSON record per unique example
results/example_report.json    counts that make the run auditable
```

Reproduce with:

```bash
python -m harari_ctx.examples
python -m unittest tests.test_examples -v
```

Optional flags: `--dataset`, `--parallel`, `--lexicon`, `--out-dir`.

## Record schema

```json
{
  "text": "ṭil bāya",
  "canonical": "ṭil bāya",
  "type": "phrase",
  "token_count": 2,
  "translation": "be quiet",
  "translation_lang": "en",
  "literal_translation": "be silent",
  "translations": [
    {"text": "be quiet", "lang": "en", "source": "vision"}
  ],
  "literal_translations": ["be silent"],
  "lexemes": ["ṭil bāya", "bāya"],
  "sources": ["vision"],
  "provenance": [
    {
      "kind": "dataset_example",
      "entry_id": "har:example",
      "headword": "bāya",
      "source": "vision",
      "page": 42,
      "locator": "entry har:example sense 1 example 1",
      "method": "vision",
      "confidence": "medium"
    }
  ],
  "duplicate_count": 1
}
```

| Field | Meaning |
| --- | --- |
| `text` | source spelling, whitespace collapsed |
| `canonical` | `translit.to_canonical(text)` with whitespace collapsed; the dedupe key |
| `type` | `word`, `phrase`, `sentence`, `idiom`, `proverb` or `unknown` |
| `token_count` | tokens under the documented tokenizer |
| `translation` | primary translation from the richest record (may be `null`) |
| `translation_lang` | `en`, `am`, `other` or `unknown` |
| `literal_translation` | primary literal gloss (may be `null`) |
| `translations` | every distinct translation kept across merged records |
| `literal_translations` | every distinct literal gloss |
| `lexemes` | inventory lexemes matched by longest surface span |
| `sources` | distinct provenance sources |
| `provenance` | every contributing location, deduplicated |
| `duplicate_count` | raw records merged under this canonical text |
| `variants` | raw spellings in the group, only when more than one |

Provenance has two kinds:

- `dataset_example`: `entry_id`, `headword`, `source`, `page`, `locator`,
  `method`, `confidence`.
- `parallel_pair`: `source`, `locator`, `confidence`.

Empty provenance fields are omitted rather than written as `null`.

## Method

### 1. Extraction

One raw record per dataset example and one per parallel pair. A pair
contributes its `harari` side as `text`, its `parallel` side as `translation`,
and its `lang`, `source`, `locator` and `confidence` to provenance. Examples
with no `text` are skipped and counted in the report.

### 2. Deduplication

The key is the canonical text only:

```
key = " ".join(to_canonical(text).split())
```

`to_canonical` unifies *notation* (`x`/`ḫ`/`kh`, `ʾ`/`ʼ`/`'`, `š`/`sh`,
macron/circumflex, ...) and preserves contrasts the Ge'ez script keeps. A group
with the same key is merged:

- the richest record supplies `text`, `translation`, `literal_translation`
  and `translation_lang`. Richness is: has translation, has literal, higher
  confidence, longer text.
- all distinct spellings are kept in `variants`;
- all distinct translations are kept in `translations`;
- all provenance is kept and deduplicated.

So a merge hides which sense a primary translation belonged to, but does not
lose the other translations or the trail back to the sources.

### 3. Classification

`classify` uses form first:

| Rule | Type |
| --- | --- |
| source hint contains `proverb` | `proverb` |
| source hint contains `idiom` | `idiom` |
| terminal punctuation `. ! ? ። ፧ ‽` | `sentence` |
| 6 or more tokens | `sentence` |
| exactly 1 token | `word` |
| 2 to 5 tokens | `phrase` |
| no tokens | `unknown` |

Idiom and proverb are only assigned from an explicit source label because
token count and punctuation cannot prove idiomaticity. None of the current
sources label examples that way, so both classes are empty in the current run.

### 4. Translation language

A declared language (`parallel_corpus.jsonl`'s `lang`) wins. Otherwise the
script decides: Ethiopic -> `am`, Arabic -> `other`, Latin -> `en`, empty or
unrecognized -> `unknown`.

### 5. Lexeme matching

Every example is tokenized and normalized with `harari_ctx.normalize`, then
matched against the lexicon inventory by longest contiguous token span (up to
6 tokens). Longest-match-wins prevents a compound such as `gārā abāt` from
also emitting `gārā` and `abāt` as independent matches.

### 6. Tokenizer

Punctuation separates tokens except hyphen and apostrophe, which stay inside a
word (`yirgābgi-ma`, `usuʼ`). Combining marks stay attached. Ethiopic
characters are always word characters.

## Report

`results/example_report.json` contains:

- `totals`: raw examples, unique examples, collapsed duplicates, records with
  and without translation, literal translations, lexeme coverage;
- `by_type`: totals and translated/untranslated counts for all six classes;
- `by_translation_language`: `en`, `am`, `other`, `unknown`;
- `by_source_records` and `by_source_provenance`;
- `dedupe`: groups with multiple records, records with multiple provenance,
  spelling variants, multiple translations, largest group, most translations;
- `skipped`: extracted-then-dropped records by reason;
- `classification`: the thresholds used;
- `longest_examples`: the 20 longest records, capped.

`by_source_records` counts a record once per distinct source, so its total can
exceed the number of unique records.

## Limits

- **OCR noise.** Entries from `vision` and `ocr+vision` sources may contain
  fused words, wrong characters, missing diacritics and embedded English
  glosses. The bank keeps them as given and marks those provenance entries
  `confidence: medium`; it does not repair them.
- **Translation languages are not always marked.** The script heuristic can
  label a Ge'ez gloss as Amharic, an Oromo (or other Latin-script) gloss as
  English, or an unrecognized script as `unknown`.
- **Dedupe can hide distinct senses.** Two homographs or polysemous uses of the
  same text collapse into one record. Every translation is retained in
  `translations`, but `translation` is only one of them, and `duplicate_count`
  is the only signal that a merge happened.
- **Canonicalization is a choice.** It unifies notation and can therefore
  merge spellings that are genuinely different (the transliteration module
  records its suspicious collapses), while length differences that sources
  omit are not merged.
- **The parallel artifact mixes registers.** It contains both lexical
  headword glosses and example phrases. Provenance keeps the source but the
  bank does not re-label the pair type.
- **Lexeme matching is exact-form.** Inflected or clitic-bound forms are not
  matched, and an affix written inside a hyphenated word is not seen as a
  separate token.
- **Token counts can be inflated by embedded glosses.** A source example such
  as `bād-le bād 'from country to country'` reaches the sentence threshold
  because the English gloss is part of the example text.
- **Source labels can be noisy.** Some vision entries carry a long free-text
  label as their source, and that string is preserved in provenance.
- **Punctuation-only rows survive.** A malformed parallel pair whose Harari
  side is `)` becomes an `unknown` record rather than being silently dropped.
