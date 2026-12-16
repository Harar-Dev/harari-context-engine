# Near-duplicate analysis of the derived lexicon (dedupe v2)

The before/after quality check (`docs/quality_delta.md`) found duplicates were
the only section that improved beyond the model's own noise (25 -> 13 reported
clusters in v2), but 13 remained - e.g. `addünya`/`addinya`,
`harbānño`/`harbaniio`/`harbāño`, `qurān`/`qur'an`/`quran`. The pipeline merged
lexemes by normalized spelling, so spellings that differ in vowels, apostrophes
or gemination survived as separate lexemes.

`harari_ctx/dedupe.py` clusters the 19,131 lexemes of `data/derived/dataset_v2.json`
under an explicit equivalence ladder, checks every candidate against the
phonemic contrasts that `harari_ctx/phonology.py` keeps, and records a verdict
per cluster. **Nothing is merged.** The artifact is a proposal for a curator.

```sh
python3 -m harari_ctx.dedupe
# reads  data/derived/dataset_v2.json
#        results/quality_delta.json (optional: the model's findings, input only)
# writes results/dedupe_v2.json
```

The run is deterministic: the same inputs produce the same artifact byte for
byte (checked by hashing two runs). The tests are `tests/test_dedupe.py`
(inline fixtures, no dataset needed).

## The equivalence ladder

Each level is the previous one plus one documented fold. The folds only touch
*notation*: none of them maps one phoneme onto another.

| level | rule | clusters | multi-member clusters | lexemes in them |
|---|---|---|---|---|
| E0 | `normalize()` - the v1 lexeme key | 19,131 | 0 | 0 |
| E1 | E0 + apostrophe/glottal notation | 19,046 | 83 | 168 |
| E2 | E1 + vowel-length notation | 18,986 | 118 | 263 |
| E3 | E2 + gemination/hyphen | 18,769 | 315 | 677 |

**E0 is the identity partition.** `normalize()` is the key `dataset_v2` is built
on (one record per normalized headword, verified for all 19,131), so at E0 every
lexeme is alone by construction. That is a fact about the input, not a result.
E0 also already strips every combining diacritic - vowel length, `ä`/`a`,
`ṭ`/`t`, `ḥ` -> `h` - which is why the phonemic rule below is enforced on the
*raw* spellings, not only on the ladder keys.

**E2 mostly repeats E1.** Folding `ā` to `a` is a no-op after E0, which already
removed the macron. E2's only effective fold is a doubled vowel letter
(`arbiin` = `arbīn`), and a doubled vowel can also be hiatus (`fu'ur`), so E2 is
diagnostic only.

**E3 is where the homographs are.** Collapsing a doubled consonant finds the
minimal pairs (`ala` cane / `alla` God, `asir` texts / `assir` ten), so E3 is
diagnostic only as well.

## The phonemic rule

`phonemic_guard()` builds the contrast list from `phonology.KEPT_DISTINCT`
(plus a check that `GEMINATION["phonemic"]` and `VOWEL_LENGTH["phonemic"]` are
true and that both are listed). The contrasts are:

`h/ḥ`, `s/š`, `s/ṣ`, `s/ś`, `t/ṭ`, `d/ḍ`, `k/q`, `g/ǧ`, `z/ž`, `b/p/v`, `n/ñ`,
`ʾ/ʿ`, `a/ä`, `e/i/ə`, short/long vowel, single/geminate consonant.

A merge proposal is refused when:

1. a pair differs in one of those contrasts (`phonemic_conflicts`: both
   spellings contain a member of the group and the members differ - `h` vs `ḥ`,
   `s` vs `š`, `ʾ` vs `ʿ`, ...);
2. the join needs the E2 (length) or E3 (gemination) fold - the ladder's
   `merge_licensed` flag is true only for E0 and E1;
3. the raw spellings differ in more than separators (apostrophe, hyphen,
   space) and the Ge'ez forms do **not** agree. Length is phonemic, but the
   Ge'ez field marks length, so an agreeing script form is evidence that a
   Latin length difference is notation. Without shared script, it is a variant.

A group present in one spelling only is not a contrast: adding or dropping `ʾ`
is exactly the apostrophe notation E1 is allowed to fold. `ʾ` vs `ʿ` (both
present, different) is a contrast.

283 of the 336 decided clusters were vetoed at least once; 260 by the notation
rule, 251 by an unlicensed join level, 176 by a listed contrast. The contrasts
actually seen: `a/ä` 91, gemination 57, `h/ḥ` 26, `t/ṭ` 22, `s/š` 12, `n/ñ` 10,
`g/ǧ` 5, `ʾ/ʿ` 4, `s/ṣ` 3, `s/ś` 1, `e/i/ə` 1.

## Verdicts

The E3 partition is decided first; a cluster that splits further at E2 or E1 is
decided again as a nested subcluster, so an alias pair inside a gemination
cluster is not lost. Four verdicts:

| verdict | meaning |
|---|---|
| `true_duplicate` | merge proposed; survivor by most sources, then source priority, then shortest |
| `homograph` | keep both; the glosses name different senses |
| `variant` | keep both, marked as variant; same word by gloss, but a phonemic contrast differs |
| `uncertain` | keep both; the evidence needed to decide is missing |

| scope | true_duplicate | homograph | variant | uncertain |
|---|---|---|---|---|
| top-level clusters (315) | 28 | 110 | 161 | 16 |
| all nodes, nested included (336) | 30 | 117 | 169 | 20 |

Of the 30 proposals, 21 were formed at E1 (apostrophe notation) and 9 at E3
(hyphen/space only); 61 headwords would be folded into 30 survivors.

The survivor election reuses the documented source priority of
`docs/writeback.md` (`harari_ctx.writeback.source_rank`): most distinct
sources, then best source rank, then shortest spelling, then string order. The
artifact records which criterion decided (`survivor_reason`).

## Examples

`true_duplicate` - `usuʼ` / `usu'` / `usu’` (E1): the three spellings differ only
in the apostrophe glyph, the glosses agree ("man, mankind, somebody") and no
contrast is crossed. Survivor `usu'`.

`true_duplicate` at E3 - `kullu` / `kullu-`: the hyphen is a notation of a bound
form, the glosses and the Ge'ez form (ኩልሉ) agree. Survivor `kullu-` because it
is attested by more sources; the rule, not taste, decided.

`homograph` - `ala` / `alla` (E3): glosses "cane (of durra/sorghum) when still
fresh, stem of sorghum with sweet taste" vs "God", Ge'ez ለ vs ልለ. The minimal
pair `phonology.GEMINATION` documents; kept apart.

`homograph` - `arbiin` / `arbīn` (E2): "deposit of money" vs "forty", with the
same Ge'ez (ርቢን). Same script, different senses: exactly why length variants are
never merged automatically.

`variant` - `harbānño` / `harbāño` (E3): both gloss "hare", but they differ in
`n` vs `ñ` (ሀርበንኞ vs ሀርበኞ), a listed contrast. Kept, marked. `harbaniio` is not
in the cluster: it differs in `i` vs `n` as well, which no notation fold covers.

`variant` - `haya'am` / `ḥayāʾām` (E1): same gloss, but `h` vs `ḥ` (ሀየአም vs
ሐየአም) is a contrast, so no merge.

`variant` - `arba'in` / `arbaʿīn` (E1): "forty" both, but `ʾ` vs `ʿ` and the
Ge'ez differs (ርበኢን vs ርበዒን).

`uncertain` - `qur'ān gābāta` / `qurʔān gābāta` (E1): same meaning ("large wooden
bowl..."), but the Ge'ez forms are disjoint (ቁርአን ገበተ vs ቁረን ገበተ), so the script
does not corroborate a merge and one of the two fields may be wrong.

## What the model reported

`results/quality_delta.json` is input, not truth: its 13 v2 duplicate findings
are headwords without member lists. Each is looked up and recorded in
`model_findings`:

- 2 land in a decided cluster: `bāra` (homograph, with `ba'ara`/`baʾara`/
  `barra-`) and `harbānño` (variant, with `harbāño`).
- 5 are one lexeme whose raw headword list already contains the model's
  variant spellings - `addünya`, `quran` (`quran`, `qurān`), `ṭāqēt` (3
  spellings), `ṭäy` (`tay`, `ṭäy`), `tuxān` - so v1 already merged them.
- 6 name a single lexeme with no near neighbour under the ladder:
  `mätnāsa'`, `qumāy`, `sibab`, `sūs`, `wāčāra`, `wäḥri`.

`addünya`/`addinya` is the instructive miss: they differ in `u` vs `i`
(Ge'ez ዱ vs ዲ), a vowel-quality difference. The vowel inventory is phonemic and
there is no notation rule for `ü`/`i`, so the ladder deliberately does not fold
it; whether they are one word, two words or a source error needs script
adjudication.

## Limits

- Nothing is merged: every `true_duplicate` needs review.
- Glosses are noisy, fragmentary and sometimes in Amharic or Oromo; gloss
  agreement is token overlap, not a semantic analysis.
- E0 already erases length and every diacritic, so a length-only difference is
  invisible above E0 by construction; the guard sees it only in the raw forms.
- The Ge'ez fields are uneven and sometimes fragments; a script disagreement
  can be a bad field rather than a different word.
- The source priority is a curation policy, not measured reliability, and only
  breaks ties.
- 117 lexemes carry two spellings in one headword (e.g. `qur'an, qurān`,
  `arba'in, arbin`). The ladder clusters whole headwords, so these do not join
  their single-spelling twins - one reason the model's `qurān` finding is not
  resolved here.
- Vowel quality is never folded (`addünya`/`addinya`), and `ğ` (g with breve),
  `ġ`, `ň` and the other unresolved graphemes of `docs/translit.md` keep their
  literal value in the guard.
