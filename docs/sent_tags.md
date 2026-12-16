# Sentence-pair language and script tags

`harari_ctx/langtag.py` adds two *heuristic* tags to every sentence pair and
rebuilds the existing sentence split with those tags recorded in the manifest.
A tag is evidence with a confidence, never a certainty.

```
python -m harari_ctx.langtag
```

writes `results/sentence_pairs_tagged.jsonl`, regenerates `data/mt_sent/` and
writes `results/sent_tags_report.json`.

## Rules

### Target language (`target_lang`)

Script is checked first, then language-specific cues.

| Input | Tag | Why |
| --- | --- | --- |
| Arabic script is the largest script | `ar` | Arabic letters are unambiguous here. |
| Ethiopic only, Harari marker share < 0.5 | `am` | The corpus's Ethiopic translation side is overwhelmingly Amharic. |
| Ethiopic only, Harari marker share >= 0.5 | `other` | It is Harari itself, not one of the named target languages. |
| Ethiopic + Latin, one side >= 3x the other | dominant side's tag | A quoted fragment inside a longer text should not decide the tag. |
| Ethiopic + Latin, balanced | `other` | A bilingual mix is not one language. |
| Latin only | `en` / `de` / `om` by function-word profile | See below. |
| No recognised letters | `unknown` | Nothing to classify. |

Latin profiles count function words, not content words. A word that belongs to
more than one profile (German `was` and English `was`, Oromo reflexive `of` and
English `of`) gets fractional weight, so one ambiguous token cannot decide the
language. Weak spelling cues are added: Oromo doubled vowels and `dh`/`ny`/`ph`,
German umlauts/`ß`/`sch`, English `th`/`wh`. A profile must reach 0.55 after
length normalisation; otherwise the tag is `unknown` with low confidence.

The Harari marker share is a proxy, not a lexicon lookup: it counts Ethiopic
tokens containing distinctive Harari fidel (`ኸ ጨ ዺ ኀ ...`) or ending in a
characteristic suffix (`ዛል ኩት ዞ ...`). It is deliberately conservative.

### Harari script style (`harari_script_style`)

| Style | Rule |
| --- | --- |
| `fidel` | Ethiopic letters only. |
| `latin_plain` | Latin letters and no academic marks. |
| `latin_academic` | Latin with underdotted/caron letters (`ḥ ṭ ṣ ḫ ǧ š č ...`), macrons (`ā ē ī ō ū`) or other phonetic marks. |
| `arabic` | Arabic letters only. |
| `mixed` | More than one script, or no recognised letters (the fallback claims nothing). |

## Distributions

All 26,642 input pairs:

| Target language | Rows |
| --- | ---: |
| `am` | 15,468 |
| `en` | 342 |
| `om` | 3,193 |
| `de` | 0 |
| `ar` | 0 |
| `other` | 299 |
| `unknown` | 7,340 |

Confidence buckets: high 15,682, medium 3,572, low 6,562, none 826.

| Harari script style | Rows |
| --- | ---: |
| `fidel` | 26,492 |
| `latin_plain` | 101 |
| `latin_academic` | 2 |
| `arabic` | 0 |
| `mixed` | 47 |

Target language by Harari script style (the cross-tab lives in the report and
in each split's `tags` block of the manifest):

| target | fidel | latin_plain | latin_academic | mixed |
| --- | ---: | ---: | ---: | ---: |
| `am` | 15,452 | 0 | 0 | 16 |
| `en` | 223 | 91 | 2 | 26 |
| `om` | 3,193 | 0 | 0 | 0 |
| `other` | 297 | 0 | 0 | 2 |
| `unknown` | 7,327 | 10 | 0 | 3 |

German is 0 because no German translation occurs in this input; the classifier
still has a German profile and an inline test fixture. Oromo is 3,193 of the
10,481 rows labelled `om`; the rest are mostly one-word glosses with no function
word or spelling cue, so they honestly stay `unknown`.

## Split rebuild

`rebuild_splits()` imports `scripts/mt/prepare_sent_data.py` and calls its own
`filter_confidence`, `filter_length`, `dedupe_rows`, `drop_containment` and
`assign_splits` with the same seed (1729) and token range (2-40). No core rule is
re-implemented or changed, and no tag-driven filter is applied.

Membership is therefore unchanged. The split files (`*.src`, `*.tgt`,
`*.direction`) have the same SHA-256 hashes as the untagged build, and the leak
check still passes. The manifest keeps every original field and adds:

* `splits.<name>.tags` and `totals.tags`: `by_target_lang`, `by_script_style`,
  `cross_tab` and `by_target_lang_confidence`.
* `tag_filter`: `applied: false`, `rows_changed_split: 0`, plus counterfactuals.
  Requiring `target_lang == lang` *would* remove 20 rows (all currently labelled
  `en` but tagged `am`); it is reported for review, not applied.

Final split (9,124 rows): `am` 6,538, `en` 306, `om` 986, `other` 99,
`unknown` 1,195; script styles `fidel` 9,007, `latin_plain` 82,
`latin_academic` 2, `mixed` 33.

## Suspected mislabels

The report lists 26 label disagreements: 25 `en -> am` and 1 `om -> en`.
Examples are included at confidence >= 0.6 (all 25 `en -> am` rows, confidence
0.65). These are Ethiopic-dominant parallel sides in sources labelled `en`; the
Ethiopic text may be Amharic or Harari, so this is a review flag, not proof.
No disagreement reaches 0.75. The `om -> en` row is an Oromo phrase containing
an English-looking word and is more likely a classifier false positive than a
mislabelled pair.

## Lexicon-overlap pass (v2)

Pass 1 left 7,340 rows `unknown`, mostly one-word glosses with no function word
or spelling cue. The v2 pass re-tags **only** those rows from lexicon evidence
and leaves every pass-1 tag untouched:

```
python -m harari_ctx.langtag --lexicon-pass
```

writes `results/sentence_pairs_tagged_v2.jsonl` (old tag kept in
`target_lang_pass1`), `results/sent_tags_report_v2.json`, and regenerates the
manifest tag breakdowns. `--no-rebuild` skips the split rebuild.

### Rule

For each parallel text, every word token counts once in the denominator. A
token attested by `n` language lexicons contributes `1/n` to each of them, the
same fractional idea the Latin profiles use. A language wins only when its
share is **>= 0.5** and leads the runner-up by **>= 0.2**; otherwise the row
stays `unknown`. There is no majority vote and no use of the source `lang`
label to fill a tie.

### Lexicons

| Language | Evidence | Forms |
| --- | --- | ---: |
| Harari (`other`) | `harari_fidel_lexicon.json` + Ge'ez forms in `results/lexicon_v1.json` | 16,111 |
| Harari (`other`) | Latin forms in `results/lexicon_v1.json` | 6,180 |
| Amharic (`am`) | `amharic_fidel_lexicon.json` | 8,362 |
| Oromo (`om`) | `oromo` field of `harari_oromo_amharic.jsonl` + inline `_OM_WORDS` | 9,232 |
| English (`en`) | inline `_EN_WORDS` stopword/word list | 99 |

`harari_latin_lexicon.json` was inspected but is deliberately **not** loaded:
it is mostly English headwords (`about`, `abstract`, `accent`, ...). Using it
wholesale made English phrases look Harari and dropped English
agreement-when-fired from 0.96 to 0.64.

### Calibration (honesty check)

The rule alone, run on rows pass 1 had already labelled. Pass-1 tags are
heuristics, not gold, so these are agreement rates, not accuracy.

| Pass-1 label | Rows | Fired | Agreed | Agreement | Agreement when fired |
| --- | ---: | ---: | ---: | ---: | ---: |
| `am` | 15,468 | 12,245 | 11,783 | 0.762 | 0.962 |
| `en` | 342 | 169 | 163 | 0.477 | 0.964 |
| `om` | 3,193 | 3,184 | 3,184 | 0.997 | 1.000 |
| `other` | 299 | 253 | 10 | 0.033 | 0.040 |
| **overall** | 19,302 | 15,851 | 15,140 | 0.784 | 0.955 |

The `other` number is the important bad one: pass 1's marker proxy calls many
Amharic strings Harari (e.g. `አዞ`, `ጉዳይ መጨረስ`), so the lexicon rule mostly
disagrees with that label. That is evidence about the proxy, not proof the
rows are Amharic. `en` agreement is lower than when-fired because 173 of 342
English-labelled rows have no lexicon hit at all (one-word glosses).

### Result

| | Rows |
| --- | ---: |
| Unknown before | 7,340 |
| Resolved | 7,208 |
| -> `om` | 7,199 |
| -> `other` | 8 |
| -> `en` | 1 |
| Remaining `unknown` | 132 |

The 132 remaining rows split into 75 with no lexicon token at all and 57 with
a lexicon hit but no margin (often a word shape shared by Oromo and Harari).
They stay `unknown` on purpose. The 8 Harari and 1 English resolutions are
single-word glosses that hit exactly one lexicon; they are evidence-based but
still only as good as that lexicon.

The split is rebuilt from the v2 file. Split-file SHA-256 hashes are compared
before and after and are identical (membership unchanged, leak check passes);
only the tag breakdowns in `manifest.json` change. Final split (9,124 rows):
`am` 6,538, `en` 307, `om` 2,160, `other` 99, `unknown` 20.

## Limits

* Heuristics only. `unknown` is a real outcome, not a failure.
* The v2 calibration for `other` is low because the pass-1 Harari marker proxy
  over-calls Amharic; the number is reported as measured.
* A lexicon hit is membership evidence, not a translation judgement: a
  loanword can hit exactly one lexicon and still be misclassified.
* English and Oromo share Latin script; short glosses cannot be separated.
* The Harari marker share can miss Harari written in plain Amharic fidel and
  can over-count an Amharic token containing `ጨ`.
* Balanced mixed-script text is `other`, which says "not one language", not
  which languages are mixed.
* The tags describe the *parallel* side (`target_lang`) and the *Harari* side
  (`harari_script_style`); they are not a translation-quality judgement.
