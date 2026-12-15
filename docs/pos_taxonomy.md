# Canonical POS taxonomy

`harari_ctx/pos.py` maps every raw part-of-speech label in the project's data to
one closed taxonomy and resolves per-lexeme disagreements. The machine output is
`results/pos_normalization.json`; this document records the taxonomy, every
judgment call, and what was deliberately left undecided.

Regenerate with:

```sh
python3 -m harari_ctx.pos
# reads  /home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json
#        results/lexicon_v1.json
#        data/sample_pages/*.json
#        data/external/gey_sinan_dictionary.csv
# writes results/pos_normalization.json
```

Nothing in the dataset or the lexicon is rewritten.

## Why a closed taxonomy

The merged dataset attributes POS to entries from 152 distinct source labels.
Those source families do not share a spelling: Leslau writes `n.` and
`affirmative particle`, Gey Sinan writes `verb phrase`, `noun/food` and
`proper noun`, the Ritma dictionary writes plain `noun` and `verb`. Grouping,
exporting or filtering by the raw string therefore splits one category into
many buckets. One canonical vocabulary fixes that, provided the mapping is
auditable and unclassifiable labels are named rather than guessed.

## The taxonomy

The list is closed. A class is in it only if the data attests it or a raw label
requires it. The order is also the tie-break priority (see below).

| class | dataset occurrences | why it is in the taxonomy |
|---|---:|---|
| noun | 9,152 | largest attested class |
| verb | 5,700 | includes copulas and auxiliary/verb-form labels; the grammar reference files copulas, jussives, imperatives and converbs under verbs |
| adjective | 1,644 | attested |
| adverb | 201 | attested |
| pronoun | 87 | attested; includes demonstratives (grammar reference section 1) |
| numeral | 35 | attested; also covers `number` and `ordinal` |
| conjunction | 56 | attested |
| preposition | 54 | attested |
| interjection | 50 | attested; also covers `exclamation` |
| particle | 12 | attested; also covers `affirmative particle` |
| postposition | 3 | attested; Harari has postpositions as well as prepositions |
| phrase | 525 | attested; multiword units need a class of their own |
| affix | 11 | `suffix` 7 + `prefix` 3 + `affix` 1 |
| expression | 6 | attested; fixed formulae and idioms |
| unknown | 0 labels | reserved for a label that cannot be classified; never used as a synonym for "no POS recorded" |

Counts are entry-level plus sense-level POS occurrences in `dataset.slim.json`
(16,958 entry-level labels + 578 sense-level labels = 17,536). 14,798 entries
carry no POS at all. That absence is left empty, not turned into `unknown`: there
is no label to classify. The upstream build report does fold missing POS into
`unknown`; this pass does not, because "no evidence" and "unclassifiable
evidence" are different facts and only the second belongs in a conflict count.

`phrase` is a structural class, not a word class. It is kept because the
dataset uses it 525 times and because a multiword unit otherwise has to be
forced into its head's class, which hides that it is multiword.

## How a raw label is mapped

1. **Normalize.** Casefold; punctuation becomes a separator; `/` separates the
   parts of a compound; whitespace is collapsed. `Noun`, `N.` and `n` all key
   to `n`; `v.phr.` keys to `v phr`; `noun/adjective` keys to
   `noun / adjective`.
2. **Override table.** `_OVERRIDES` in `harari_ctx/pos.py` pins the labels whose
   tokens alone would be misleading. Overrides are looked up on the normalized
   key, so spelling variants share one entry.
3. **Token fallback.** Otherwise each token is looked up in `_CLASS_WORDS`
   (`n`/`noun`, `v`/`verb`, `adj`, `adv`, `pron`, `num`, `prep`, `postp`,
   `conj`, `part`, `interj`/`intj`/`exclamation`, `phr`/`phrase`, `expr`,
   `suffix`/`prefix`/`affix`, `copula`, `demonstrative`, `idiom`, ...). Tokens
   that only qualify a class (`affirmative`, `proper`, `plural`, a domain tag
   such as `food`) carry no class and are ignored when another token does.
4. **Compounds.** `noun/adjective` and `noun / conjunction / adverb` denote all
   of their parts. A part that names no class is dropped if another part does.
5. **Nothing classifiable -> `unknown`.** The label is listed in the report's
   `unmapped` section with a reason. It is never assigned to the nearest
   plausible class.

### Phrase labels

`verb phrase`, `noun phrase`, `adjective phrase`, `adverb phrase`,
`pronoun phrase`, `preposition phrase` and `v.phr.` all map to `phrase`. The
head class is reported separately (`phrase_head`: verb, noun, adjective, ...).
Keeping both would make every phrase a false noun/verb conflict; keeping only
the head would hide that the unit is multiword. `phrase` alone has no head.

### Domain tags

`noun/food`, `noun/body`, `noun/animal` and `noun/medicine` map to `noun`. The
second element is a semantic domain, not a part of speech. A bare `food`
category maps to `unknown`, because it names a domain and nothing else.

## Judgment calls

| raw label | canonical | decision and reason |
|---|---|---|
| `n.`, `v.`, `adj.`, `adv.`, `conj.`, `prep.`, `pron.`, `intj.` | noun, verb, ... | Leslau's abbreviations, expanded by the dataset's own abbreviation map |
| `affirmative particle` | particle | "affirmative" says what the particle does, not what it is |
| `exclamation` | interjection | older name for the same class; the dataset uses both |
| `copula` | verb | a copula is a verb subtype; a separate class would split the verb paradigm |
| `proper noun` | noun | properness is a feature, not a different part of speech |
| `demonstrative`, `demonstrative pronoun` | pronoun | the sources treat these as pronouns; `determiner` is not justified by the data |
| `number`, `ordinal` | numeral | both name the numeral class |
| `idiom` | expression | a fixed multiword formula, which is what `expression` is for |
| `suffix`, `prefix`, `affix` | affix | positional subtypes of one class; the raw label stays in provenance |
| `morpheme` | unknown | not observed in the inputs and not safely classifiable in general |
| `interrogative` | unknown | sentence function, not a class: the examples span pronoun, adverb and numeral |
| `onom.` | unknown | onomatopoeia is a word-formation type, not a part of speech |
| `food` | unknown | semantic domain only |
| `unknown` | unknown | already the fallback |

The 9 Leslau abbreviations name parts of speech. The other grammatical
abbreviations in the dataset front matter (`m.`, `f.`, `pl.`, `sg.`, `def.`,
`indef.`) name features, not parts of speech, and are not fed in as labels.

## Multi-class labels

14 raw labels name more than one class. The canonical set keeps all of them:

| raw label | canonical set |
|---|---|
| `adjective/adverb` | adjective, adverb |
| `adjective/noun` | noun, adjective |
| `adverb/noun` | noun, adverb |
| `interjection/adverb` | adverb, interjection |
| `noun/adjective` | noun, adjective |
| `noun/adverb` | noun, adverb |
| `noun/conjunction` | noun, conjunction |
| `noun/interjection` | noun, interjection |
| `noun/preposition` | noun, preposition |
| `noun/suffix` | noun, affix |
| `numeral/noun` | noun, numeral |
| `preposition/adjective` | adjective, preposition |
| `preposition/conjunction` | conjunction, preposition |
| `verb/noun` | noun, verb |

Sets are printed in priority order. A lexeme carrying one of these labels gets
all named classes, so the label can create a conflict where the raw single
string had none. That is intentional: the second class is real information.

## Per-lexeme resolution

`resolve_lexemes` groups entries by `harari_ctx.normalize.normalize(headword)`,
the same key the unified lexicon uses, and reads entry-level and sense-level
POS. For each canonical class it counts **distinct source labels**, not
entries. One source repeating itself is one source; two independent sources
agreeing is evidence.

- `primary`: the class with the most distinct sources.
- Tie: broken by taxonomy order. The order puts lexical word classes first,
  then function-word classes, then structural labels (`phrase`, `affix`,
  `expression`), with `unknown` last. Within the first two blocks the order is
  the observed frequency rank, so a tie prefers the more informative and more
  common analysis. This is a deterministic display choice, not a claim that the
  primary is linguistically correct.
- `secondary`: every other class. It is kept and flagged, never discarded.
- `basis`: `single`, `source_majority`, `priority_tie` or `no_pos`.

In the report a conflict counts as **resolved** only when the primary has more
sources than every other class (`source_majority`). A tie is **flagged**
(`priority_tie`): a primary is still elected so downstream code has one value,
but a human should look at it.

## The run

From `results/pos_normalization.json`:

| metric | value |
|---|---:|
| raw labels covered | 58 |
| observed in the four label corpora | 49 |
| documented only (Leslau abbreviations) | 9 |
| unmapped labels | 3 |
| multi-class labels | 14 |
| phrase labels with a head | 7 |
| lexemes | 19,131 |
| lexemes with at least one POS | 15,388 |
| multi-POS lexemes before | 161 |
| multi-POS lexemes after | 161 |
| collapsed by mapping | 0 |
| introduced by mapping | 0 |
| primary by source majority (resolved) | 17 |
| primary by priority tie (flagged) | 144 |
| secondary classes kept | 167 |

The three unmapped labels are `food` (1 occurrence), `interrogative` (8) and
`onom.` (0 observed, documented from the abbreviation map). All map to
`unknown` and are listed with a reason.

The 161 before/after are unchanged because the merged dataset's own labels are
already atomized: none of them combines two classes, and no lexeme carries both
`prefix` and `affix`. The mapping still matters for the raw source vocabularies
and for any future label. 144 of the 161 conflicts are ties, so most primaries
are a priority choice rather than a majority finding.

Examples of resolved conflicts (more sources, not a tie):

- `amin`: adjective from 2 sources, noun from 1 -> primary adjective.
- `besa`: noun from 2 sources, verb from 1 -> primary noun.
- `maga`: verb from 2 sources, adjective and phrase from 1 each -> primary verb.

Examples of flagged ties:

- `-x`: particle and affix, one source each -> primary particle, secondary affix.
- `-yow`: interjection and affix, one source each -> primary interjection.
- `a wazaa`: noun and verb, one source each -> primary noun.

## What was not decided

- **Noun vs proper noun.** Proper nouns are folded into `noun`; a separate
  `proper` feature or class was not added.
- **Determiner vs pronoun.** Demonstratives are `pronoun`; `determiner` is not
  a class.
- **Participle, gerund, converb.** No raw label distinguishes them, so they
  stay `verb`. The grammar reference's converb forms are verbs.
- **Ideophone / onomatopoeia.** `onom.` is `unknown`; an `ideophone` class was
  not invented.
- **Interrogative words.** `interrogative` as a label is `unknown`; individual
  lexemes keep whatever POS their other sources attest.
- **Homonymy.** Two genuinely different words under one normalized headword
  (for example `bala`) are not split. The lexeme keeps a primary plus flagged
  secondary classes.
- **Phrase vs expression.** Both are kept, but the boundary is fuzzy: an idiom
  is `expression`, a syntactic unit is `phrase`. No source defines the line.
- **Whether `phrase` is a POS at all.** It is kept because the dataset uses it,
  but it describes a unit's shape rather than a word class.
- **Gender, number, definiteness, TAM, valency, transitivity, register.** These
  are features, not parts of speech, and are not modelled here.
- **Domain tags.** `food`, `body`, `animal`, `medicine` are not classes and are
  dropped from the canonical set.
- **Re-attributing raw source categories to lexemes.** The per-lexeme pass uses
  the merged dataset's labels. The Gey Sinan CSV's raw categories and the
  sample pages are used to test label coverage, not to re-decide individual
  lexemes.

## Limits

- The dataset's POS labels were already atomized upstream, so the messy-label
  part of the run comes from the sample pages, the Gey Sinan word list and the
  abbreviation map. The raw page files outside this worktree were not re-read.
- Counts are kept per origin (`dataset_entries`, `lexicon_v1`, `sample_pages`,
  `gey_sinan_csv`, `abbreviation_map`) and are not summed into one total: the
  origins overlap, since Gey Sinan words are also inside the merged dataset.
- No entry was relabelled by hand. Only the documented override table and the
  token rules decide a mapping.
