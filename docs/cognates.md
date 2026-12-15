# Cross-language cognate and parallel-lexeme links

Leslau's *Etymological Dictionary of Harari* records cognates and loan sources
inside prose entries (`from Ar. bila`, `G. ʾabra 'be dry'`, `Ga. abār
'famine'`). Those citations are the only etymological evidence in the corpus,
but as prose they cannot be checked, counted or joined to the rest of the
lexicon. This stage lifts every citation into one auditable record per
(Harari lexeme, parallel form).

Artifacts:

- `results/cognate_links.jsonl` - one JSON record per link
- `results/cognate_report.json` - counts, coverage, capped examples, rejects
- `harari_ctx/cognates.py` - the implementation (stdlib only)
- `tests/test_cognates.py` - inline fixtures

Reproduce:

```bash
python -m harari_ctx.cognates --out results
```

## Inputs

| input | role |
|---|---|
| `dataset.slim.json` | 31,756 merged entries; `etymology.cognates`, `etymology.loanword_source`, senses |
| `results/parallel_corpus.jsonl` | explicit Harari -> Amharic translation pairs |
| `corpus/harari_oromo_amharic.jsonl` | Harari headword with Oromo and Amharic glosses |

All three are read-only. The external dictionary and corpus are not modified;
the module only writes under `results/`.

## Method

### 1. One group per lexeme

Entries are grouped by `headword_normalized`. The merged dataset contains the
same word from several sources (Leslau, Glosbe, Gey Sinan, the Harari-Amharic
dictionary, the Ritma trilingual dictionary, corpus attestation), so cognate
evidence for a lexeme is the union over its entries. 31,756 entries collapse
to 18,972 lexemes.

### 2. Language labels

Leslau mixes short and long labels. The mapping is explicit:

| code | labels |
|---|---|
| `ar` | `Ar.`, `Ar`, `Arabic` |
| `gez` | `G.`, `Geez`, `Ge'ez`, `Eth.`, `Ethiopic` |
| `am` | `Amh.`, `Amh`, `Amharic` |
| `ti` | `Tna.`, `Tna`, `Tigrinya` |
| `om` | `Ga.`, `Ga`, `Galla`, `Oromo`, `Orom.` |

`Te.` / `Tigre` is deliberately **not** Tigrinya. `A.` is a Gurage language in
Leslau's dictionary, not Arabic, so it is not mapped to `ar`. `Galla` is the
older exonym for Oromo. `Ethiopic` is treated as Ge'ez because the dictionary's
own abbreviation list says `Eth. = Ethiopic (Ge'ez)`, but links built on it are
capped at medium confidence and say so in the evidence.

### 3. Consonant skeletons

Semitic cognates share consonants and vary in vowels, so forms are compared by
consonant skeleton:

1. vowels and vowel diacritics are dropped (`bärädä` -> `b-r-d`);
2. emphatic and plain consonants are kept distinct while extracting
   (`ṭ` -> `T`, `t` -> `t`);
3. Ethiopic fidel are reduced to their consonant by syllable position, so a
   fidel form can be compared with a Latin one;
4. for comparison only, laryngeals (`ʔ ʕ h ḥ`) are dropped (Harari loses or
   weakens them) and a small set of documented correspondences is folded:
   `k~x`, `s~š`, `t~ṭ`, `d~ḍ`, `z~ẓ`, `g~ġ`, `l~r`, `b~w`, `p~f`.

The displayed `root` is the longest common subsequence of the **actual**
consonants, not the folded class letters, so a match through `l~r` still shows
`b-r` rather than `b-l`. When no consonant is shared, the parallel's own
skeleton is shown and the evidence says `no shared consonant; link rests on the
source citation`.

### 4. Classification

Each candidate is one of four relations:

| relation | when |
|---|---|
| `cognate` | the source cites a parallel form as related, and the consonant skeletons overlap. The root is the shared consonant core. |
| `loanword` | the source gives a `loanword_source` for that language, or cites the same form as both cognate and loan. Direction is always source -> Harari (`ar->har`, `am->har`, ...), as stated by `loanword_source`. |
| `translation_equivalent` | an explicit translation pair with no etymological claim (Amharic and Oromo only). Always `root: ""`. |
| `rejected` | the candidate cannot be used: empty/placeholder citation, no consonant skeleton, identical form with no borrowing direction, or a one-syllable gloss that is likely a grammatical morpheme. The reason is in `evidence`. |

A cognate whose citation is hedged (`probably`, `perhaps`, `doubtful`,
`rather than`) is capped at medium or low confidence, and the evidence says
`source hedges`.

### 5. Translation equivalents

Only **single-token** glosses are used: a multi-word gloss is a definition, not
a parallel lexeme. The Harari side must match a dataset headword exactly
(through `headword_geez` for fidel), and the fidel spelling must point at one
lexeme - ambiguous homographs are skipped. At most two glosses per language are
kept, and translation links are suppressed for a language that already has an
etymological link, so translations add coverage without competing with cognate
evidence.

### 6. Deduplication

The same form is often cited twice under a short and a long label (`Ga.` and
`Galla`, `Ar.` and `Arabic`). Records are deduplicated on `(language, folded
form)` per lexeme, keeping the strongest confidence and preferring `loanword`
over `cognate`.

## Results

| | |
|---|---|
| Entries read | **31,756** |
| Lexemes | **18,972** |
| Links written | **14,928** |
| Cognate | 2,629 |
| Loanword | 1,010 |
| Translation equivalent | 11,283 |
| Rejected | 6 |
| Lexemes with any link | **9,353 (49.3%)** |
| Lexemes with an etymological link | **2,010 (10.6%)** |

Per language:

| lang | cognate | loanword | translation | rejected |
|---|---:|---:|---:|---:|
| Arabic (`ar`) | 158 | 788 | - | 1 |
| Ge'ez (`gez`) | 490 | 1 | - | - |
| Amharic (`am`) | 870 | 38 | 6,678 | 5 |
| Tigrinya (`ti`) | 689 | 1 | - | - |
| Oromo (`om`) | 422 | 182 | 4,605 | - |

Most of the coverage comes from translation equivalents; the etymological core
is 2,010 lexemes. Arabic is overwhelmingly loanwords, while Ge'ez, Tigrinya and
Oromo are mostly cognate links, which matches what the source claims.

Record shape:

```json
{"harari": "abār", "parallel": "abār", "lang": "om",
 "relation": "cognate", "root": "b-r",
 "evidence": "har abār [br]; ~ Ga. abār [br]; skeleton b-r; gloss match: 'famine'; cited under Cushitic; source: dataset.slim.json har:abar p.25",
 "confidence": "high"}
```

Every record has the same seven keys. Every evidence string carries the forms
compared, the skeleton, the gloss match (or its absence), any correspondence
applied, and the source locator.

## What this does and does not claim

A `cognate` link means *the source claims a relationship and the consonant
skeletons are compatible*. It is not a proof of common descent; skeleton
matching is a filter, not a comparative-linguistics argument. A `loanword` link
means *the source states the borrowing*, with the direction it states. A
`translation_equivalent` link means *these two forms gloss each other in one
source* - there is no etymological claim at all.

## Limitations and uncertainties

- **Vowels are ignored.** Short words with the same consonants can match by
  chance (`kal` vs `kūl`). Confidence is `low` when fewer than two consonants
  are shared.
- **Laryngeal loss** in Harari is real but irregular. Dropping `ʔ ʕ h ḥ` makes
  short words look alike; the notes record when it happened.
- **Correspondence classes are heuristic.** `k~x`, `s~š`, `t~ṭ`, `d~ḍ`,
  `z~ẓ`, `g~ġ`, `l~r`, `b~w`, `p~f` are regular enough to propose matches, not
  to decide them.
- **Label ambiguity.** `Ethiopic` is a family label in some citations and a
  language label in others; it is mapped to Ge'ez only as a language and capped
  at medium confidence. `A.` is not Arabic.
- **Translation equivalents are shallow.** A single-token Amharic or Oromo
  gloss is a translation, sometimes an inflected verb form, not necessarily a
  lexical equivalent. They are marked `medium` and make no etymological claim.
- **OCR damage is inherited.** Forms are reproduced as printed in the merged
  dataset; nothing is repaired or normalized beyond the skeleton step.
- **Oromo is only partly covered.** It comes from Leslau's `Ga.`/`Galla`
  citations plus single-token Oromo glosses; other Cushitic languages in the
  dictionary are deliberately not folded into it.
