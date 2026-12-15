# Token segmentation

The concordance explains 121,123 of 211,849 running-text tokens (57.2%). The tokens it
rejects are mostly not unknown words: `ጩቅቲያች` is `ጩቅቲ` "the one who buys" plus the plural,
`ባይቲቤ` is `ባይቲ` "house" plus the postposition `-be` "in", `ዪዞም` is `ዪ` + `-zo` + `-m`.
Splitting such tokens is what makes the remaining text readable, and it is also the only
way to get frequency evidence for the affixes themselves: every split is one observation
"affix X attaches to base lexeme Y", and an affix that recurs across hundreds of unrelated
bases is a productive morpheme. The morphology is therefore learned from the corpus, not
assumed from a grammar.

The segmentation is an analysis layer. Source tokens are never rewritten; the output is
`results/token_segmentation.json`.

## Method

1. **Unmatched set.** The concordance matching ladder (`exact` normalized lexeme form,
   `canonical` transliteration, `lemma` link) is re-run over the three sources and only the
   rejected tokens are kept, with per-source counts. The recomputation reproduces the
   published report exactly (211,849 tokens, 121,123 matched), and the report is loaded and
   cross-checked.
2. **Base set.** A base must be a lexeme surface (a lexeme key or one of its Latin/Ge'ez
   script forms) after `normalize()`. No fuzzy matching is used for bases: a token only
   counts as segmented if the part left over is a word that actually exists.
3. **Affix observations.** For every unmatched token and every split position,
   `token = base + suffix` and `token = prefix + base` are recorded when the base is in the
   base set and at least two characters long. Each affix surface accumulates: tokens,
   distinct base types, how many base types also occur as independent running-text tokens,
   and the residual (what is left when the affix does not produce a lexeme).
4. **Admission.** A surface enters the inventory at a confidence tier:

   | tier | suffix rule | prefix rule |
   |---|---|---|
   | high | 30 base types, 25 attested, 50 tokens, 70% attested share | 50 types, 40 attested, 150 tokens, 75% |
   | medium | 10 types, 5 attested, 20 tokens, 50% | 15 types, 10 attested, 40 tokens, 60% |
   | low | listed with counts, **never used as a rule** | same |

   "Attested share" is the fraction of base types that also occur as independent tokens.
   Prefixes need more evidence because a word-initial syllable (`መ`, `በ`) precedes many
   unrelated words and a prefix split is much easier to produce by coincidence.
5. **Seeds.** The grammar reference and the community forms contribute morphs a source
   states: the possessive suffixes, plural `-āč/-yāč`, feminine `-it/-t`, converb `-ma`,
   the perfect endings and imperfect prefixes (cited to `docs/grammar_reference.md`), and
   the negative circumfix `al-…-m` (cited to `community_forms.json`). A seed is admitted
   without corpus support, but a one-letter seed without corpus support is listed and not
   used (`-e`, `-t`, `y-` would fire on almost every word).
6. **Segmentation.** `prefix* + base + suffix*` with at most 2 prefixes and 3 suffixes,
   longest base first, then fewest affix parts, then highest confidence. Anything that
   does not fit stays unmatched.

### Two scripts

Ge'ez surfaces are learned from the Ge'ez running text (`ቤ`, `ች`, `ዞ`, `ም`, …); Latin
surfaces from the grammar, the community forms and the Latin running text (`ach`, `zo`,
`m`, `be`, …). A Ge'ez surface is linked to a grammar morpheme by transliterating it with
the project's own fidel table (`data/script_maps/har-latn2ethi.map`) and matching the
consonant skeleton - only as a hint, never as proof, because Ge'ez does not write the
final vowel: `ያች` links to `-yāč`, but bare `ች` is the same plural with an unwritten vowel
and is *not* auto-linked.

## Coverage

| source | tokens | coverage before | coverage after | gain |
|---|---|---|---|---|
| hararibooks_harari | 145,369 | 38.7% | 56.0% | +25,159 |
| example_bank | 30,060 | 97.2% | 97.6% | +111 |
| parallel_corpus | 36,420 | 97.8% | 98.1% | +111 |
| **all sources** | **211,849** | **57.2%** | **69.2%** | **+25,381** |

9,556 token types were segmented (25,381 occurrences). 93.1% of the segmented occurrences
have a base that is independently attested as a running-text token; the rest are bases
known only from the lexicon.

## The affix inventory

13,957 surfaces were observed. 146 are admitted (68 high, 78 medium), 143 of them usable as
rules; the other 13,811 are listed compactly with their counts and are never used. The
inventory is heavily suffixal (8,090 suffixes, 5,867 prefixes; 11,563 Ge'ez, 2,394 Latin).

Top admitted affixes by explained tokens (`types` = distinct bases, `att.` = share of base
types also attested as independent tokens):

| kind | form | hint | conf. | tokens | types | att. | link | gloss |
|---|---|---|---|---|---|---|---|---|
| suffix | `ቤ` | be | high | 4,883 | 869 | 97% | -be (lexeme) | postposition "in, at" |
| suffix | `ዞ` | zo | high | 1,151 | 364 | 96% | -zo | his (possessive) |
| suffix | `ሌ` | le | high | 1,021 | 373 | 98% | -le (lexeme) | unlabelled productive suffix |
| suffix | `ው` | w | high | 968 | 274 | 97% | | unlabelled productive suffix |
| suffix | `ዋ` | wâ | high | 813 | 395 | 97% | | unlabelled productive suffix |
| suffix | `ያች` | yâch | high | 649 | 63 | 100% | -yāč | plural after a vowel |
| suffix | `ች` | ch | high | 578 | 99 | 99% | (-āč, not linked) | plural |
| prefix | `ዚ` | zi | high | 560 | 172 | 94% | | unlabelled (relative zi?) |
| suffix | `ማ` | mâ | high | 543 | 251 | 91% | -ma | converb |
| suffix | `ም` | m | high | 459 | 170 | 95% | -m | negative / focus |
| suffix | `ንታ` | ntâ | high | 397 | 159 | 100% | | unlabelled (copula -nta?) |
| suffix | `ዞው` | zow | high | 381 | 184 | 98% | composite | ዞ + ው |
| suffix | `ላ` | lâ | high | 367 | 120 | 98% | | unlabelled productive suffix |
| suffix | `ዞቤ` | zobe | high | 340 | 121 | 99% | composite | ዞ + ቤ |
| suffix | `ነት` | nat | high | 272 | 86 | 99% | | unlabelled (nominalizer -nät?) |
| suffix | `ቲ` | ti | high | 268 | 60 | 92% | | feminine / 3f `-ti` |
| suffix | `ዞም` | zom | high | 237 | 52 | 94% | composite | ዞ + ም |
| suffix | `ዚዩ` | ziyu | high | 231 | 119 | 98% | -ziyu | their (possessive) |
| prefix | `ዚት` | zit | high | 225 | 60 | 95% | | unlabelled (relative `zi` + `t`?) |
| prefix | `መ` | ma | medium | 222 | 59 | 66% | | unlabelled (agent-noun mä-?) |
| suffix | `ቤም` | bem | high | 211 | 100 | 97% | composite | ቤ + ም |
| suffix | `ያቹው` | yâchuw | high | 198 | 33 | 100% | | plural + ው |
| prefix | `ዪ` | yi | medium | 194 | 39 | 85% | | unlabelled (3m/3pl y-?) |
| suffix | `ዚዩው` | ziyuw | high | 176 | 97 | 98% | composite | ዚዩ + ው |
| suffix | `be` | be | high | 174 | 84 | 100% | | Latin postposition |
| suffix | `ኩት` | kut | high | 169 | 77 | 100% | | unlabelled productive suffix |
| prefix | `አል` | al | high | 155 | 71 | 100% | al- | negative |
| suffix | `ን` | n | high | 151 | 81 | 86% | | unlabelled productive suffix |
| suffix | `ባሕ` | bâh | high | 147 | 83 | 99% | | unlabelled productive suffix |
| suffix | `ach` | ach | high | 115 | 26 | 100% | -āč | plural |

A gloss with a question mark is an interpretation of the recurring context, not a grammar
claim; "unlabelled productive suffix" means the evidence is strong but the morpheme's
meaning is unknown.

A few examples with the evidence behind them:

- `ቤ` (high): 4,883 tokens, 869 base types, 97% of those bases also occur alone
  (`ጋርቤ` = `ጋር` + `ቤ`), and `-be` is a standalone lexeme in the dictionary. No grammar
  record names it, so the gloss comes from the lexeme, not from a paradigm.
- `ች` (high): 578 tokens, 99 base types, 99% attested (`ጠባች` = `ጠባ` + `ች`). It is the
  plural `-āč`; the link is not automatic because the final vowel is unwritten.
- `አል` (high): 155 tokens, 71 base types, all attested (`አልኹንቲ` = `አል` + `ኹንቲ`), matching
  the community-attested negative circumfix `al-…-m`.
- `ነት` (high): 272 tokens, 86 base types (`መስኪንነት` = `መስኪን` + `ነት`,
  `ዘይያርነት` = `ዘይያር` + `ነት`), an abstract-noun suffix with no grammar record.

## Boundary ambiguity and residuals

The segmenter reports how many analyses share the winning base length. 111 token types
(447 occurrences) are ambiguous, for example `ኡስጡቤ` (`ኡስጡ` + `ቤ` or `ኡ` + `ስጡቤ`). The
longest-base rule picks one, and the ambiguity is counted, not hidden.

For every admitted affix the report also keeps the top residuals: what is left when the
affix is stripped but no lexeme results. For `ች` the top residual is `ጩቅቲያ` (361) - that
token was analysed as `ጩቅቲ` + `ያች` instead, a boundary choice, not a missing word. For
`ነት` the top residual is `መስኪ` (14), an OCR variant of `መስኪን`.

## Limits

- **Ge'ez homographs.** The fidel have no way to distinguish many lexemes; `መ` is a script
  form of dozens of dictionary entries. A base being "a lexeme" is therefore weaker in
  Ge'ez than in Latin, and one-syllable bases are excluded for that reason.
- **OCR noise.** The scanned sources contain damaged words (`ሙÑ>ር`, `መስኪነት` for
  `መስኪንነት`). Segmentation cannot repair them; they stay unmatched or split wrongly, and
  the residual lists show them.
- **Ambiguous boundaries.** `ሐረጋች` can be `ሐረ` + `ጋች` or `ሐረጋ` + `ች` or `ሐ` + `ረጋች`.
  Longest-base-first is a documented heuristic, not a proof.
- **Affix homography.** A recurring surface can be a coincidence of short lexical material
  (`ጊር` recurs as a suffix with 42 bases but has no grammar label). Tiers say how much
  evidence there is, not that a morpheme is understood; the gloss "unlabelled productive
  suffix" means exactly that.
- **Glottal stop and apostrophes.** The tokenizer keeps apostrophes inside tokens; a token
  made only of them normalizes to the empty string and is counted as unmatched, not
  segmented.
- **Not claimed:** no lemma is added, no source token is changed, and nothing outside the
  exact base set is matched. A token that fails to segment is left unmatched.

## Reproduce

```
python3 -m harari_ctx.segmentation
python3 -m unittest tests.test_segmentation
```

The module is stdlib-only and has its own `__main__`; `harari_ctx/cli.py` is untouched.
