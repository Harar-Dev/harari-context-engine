# Gloss cleaning: atomic references and typo flags

`harari_ctx.gloss_clean` proposes a cleaner reading of the English glosses in
the merged Harari dictionary. It writes two artifacts and never touches the
source dataset:

- `results/clean_glosses.json` - per entry id: the original definition, its
  atomic references, and review flags.
- `results/gloss_typos.json` - every flagged token with a suggestion, the
  entries it appears in, and the reference context.

Reproduce:

```sh
python3 -m harari_ctx.gloss_clean --lexicon results/lexicon_v1.json
python3 -m unittest tests.test_gloss_clean
```

## Why

The MT diagnosis showed that the references are messy English glosses:
comma-packed lists (`Item,device,equioment`), typos (`Manustration`),
parentheticals, and sometimes whole non-English definitions. Cleaning them
improves the dictionary itself and makes any future word-glossing evaluation
fair: one meaning per reference, multiple references per sense, no silent
corrections.

## Inputs and counts

| input | what was read |
| --- | --- |
| `dataset.slim.json` | 31,745 entries, 32,823 non-empty sense definitions |
| `results/lexicon_v1.json` | unified lexeme keys, mapped onto entry ids |
| `data/mt/eval.tgt` | the evaluation references that motivated the task |
| `harari_ctx/normalize.py` | existing normalization conventions |

`lexicon_v1.json` reports 31,756 entries because it was built from a slightly
older snapshot of the dataset; the file read here has 31,745. The numbers in
this document are from the file actually read, not copied from the lexicon.

There is no `translations` field in this dataset snapshot, so only
`senses[].definition` is cleaned.

## Summary of the run

| count | value |
| --- | --- |
| entries scanned | 31,745 |
| definitions scanned | 32,823 |
| atomic references | 38,043 |
| distinct normalized references | 21,514 |
| definitions with more than one reference | 3,622 |
| entries with more than one reference | 3,550 |
| references flagged non-English | 20,951 (20,944 with non-Latin script, 7 Latin only) |
| entries flagged non-English | 19,465 |
| references that are only a parenthetical | 52 |
| entries with a parenthetical-only reference | 52 |
| suspected typo tokens | 255 in 238 definitions / 238 entries |
| definitions with no reference left | 15 |
| separator/placeholder fragments dropped | 465 |
| duplicate references dropped inside a definition | 2 |
| corpus vocabulary (ASCII tokens) | 6,642 |
| known words used for suggestions | 2,809 |

## Method

### 1. Split into atomic references

Separators are comma, semicolon, slash, and standalone `or`.

- Parentheses are protected: a separator inside `(man or cattle)` never
  splits. An unbalanced `(` protects the rest of the string, which is the safe
  choice.
- `or` splits only when it really enumerates: every fragment must be at most
  four words and none may be a bare connective (`or`, `and`, `either`,
  `whether`). `to or toward or from` and `be frightened or be startled` split;
  `one another`, `either... or`, and long prose with `or` do not.
- Fragments are then normalized: trim, lowercase, collapse whitespace, strip
  edge punctuation. Empty fragments and placeholders (`...`, `?`, `-`) are
  dropped. Standalone connectives left by a split are dropped too.
- Duplicate references inside one definition are collapsed; the original
  definition string is kept verbatim in the artifact.

Examples:

| original definition | references |
| --- | --- |
| `Item,device,equioment` | `item`, `device`, `equioment` |
| `even if / even though` | `even if`, `even though` |
| `hatch, produce many children (man or cattle)` | `hatch`, `produce many children (man or cattle)` |
| `be frightened or be startled` | `be frightened`, `be startled` |
| `elder sister; mother` | `elder sister`, `mother` |

### 2. Group identical references

Every normalized reference is counted across all definitions
(`reference_counts`). This is what shows a repeated gloss such as `be` (41
definitions), `kind of` (19) or `(v.)` (18) - the last is also flagged
`parenthetical_only`.

### 3. Suspect typos

A token is flagged only when all of these hold:

1. it is ASCII letters, at least four characters, and not a Harari headword
   token;
2. its corpus frequency is at most `--max-suspect-frequency` (default 1, i.e.
   it is not seen elsewhere as the same spelling);
3. it is not a known word and is not explainable as a suffix/prefix form of a
   known word (`chapters` -> `chapter`, `running` -> `run`);
4. it is not a British/US or doubled-letter variant of a known word
   (`colour` -> `color`, `woollen` -> `woolen`);
5. a known neighbour exists with the same first letter and edit distance 1
   (2 for tokens of eight or more letters).

The known-word dictionary is `/usr/share/dict/words` when that file exists,
plus corpus tokens seen at least `--min-known-frequency` times (default 3). On
this machine `/usr/share/dict/words` is absent, so the dictionary is corpus
only. A suggestion is never applied to the text: the artifact only records
`{token, suggestion, distance}`.

The heuristic is deliberately conservative but not perfect. With a real word
list it would miss fewer words; with the corpus-only fallback it produces
false positives for valid English words that simply never occur elsewhere in
this dictionary. Examples from this run:

| token | suggestion | verdict |
| --- | --- | --- |
| `clotrh` | `cloth` | likely typo |
| `bannana` | `banana` | likely typo |
| `medecine` | `medicine` | likely typo |
| `remmember` | `remember` | likely typo |
| `wafer` | `water` | false positive, `wafer` is a word |
| `palace` | `place` | false positive, `palace` is a word |

`Manustration` and `equioment` are flagged as suspicious spellings only if a
close neighbour exists; with the corpus-only dictionary `menstruation` and
`equipment` never occur, so no suggestion is produced. That is the documented
cost of not having an English word list installed.

### 4. Other flags

- `multi_reference`: the definition produced more than one atomic reference.
- `non_english`: a reference whose script is not Latin and dominates the
  reference, or a Latin-only reference where every token is unknown and at
  least one carries transliteration diacritics. A single Ge'ez example inside
  English prose stays English. One English word keeps a mixed reference
  English.
- `parenthetical_only`: the whole reference is one balanced parenthetical,
  such as `(v.)` or `(24 hours)`.

Flags are recorded per sense and unioned per entry, so entries can be filtered
without walking every sense.

## What a human should review

1. **Typo flags with high-frequency suggestions.** A flag is a suspicion, not
   a correction. Confirm `clotrh` -> `cloth`, but reject `wafer` -> `water`.
2. **Non-English references.** 20,944 of 20,951 are script-based, mostly Ge'ez
   quotations embedded in definitions. Decide per entry whether the Ge'ez is a
   useful example or should move out of the English gloss.
3. **Parenthetical-only references.** 52 entries have a reference such as
   `(v.)`; decide whether that is a part of speech that belongs in a field
   rather than a gloss.
4. **The 15 definitions with no reference left.** They were placeholder or
   punctuation-only text.
5. **Multi-reference splits.** Check the `or` splits in particular: a short
   parallel `or` is split, but a long prose `or` is kept whole.

## Limitations

- The source dataset is never rewritten; this is a proposal artifact only.
- No English word list is installed here, so typo suggestions are limited to
  words that already occur in the corpus. Install `/usr/share/dict/words` or
  pass `--word-list PATH` to improve recall.
- Non-English detection cannot reliably recognize romanized Amharic written
  without diacritics; it focuses on script and explicit diacritics.
- Splitting is syntactic, not semantic: a long prose fragment can remain one
  reference. A comma inside a quoted example is split, because only
  parentheses are protected.
- Harari headword tokens are excluded from typo flags, but foreign words that
  are not headwords can still be suggested as English typos.
