# Lemmatization

`harari_ctx.lemma` links an entry that is an inflected or derived form to the
base lexeme it belongs to. The lexicon is keyed by headword, so without these
links `əḥit` "younger sister" and `aḥ` "sister" are two unrelated words, and a
form such as `abäqa` (listed under `bäqa`) is only an unresolved string.

```sh
python3 -m harari_ctx.lemma          # writes results/lemma_links.jsonl + results/lemma_report.json
python3 -m unittest tests.test_lemma
```

## Inputs

- `dataset.slim.json` - 31,756 entries with `headword`, `senses`,
  `derived_forms`, `cross_references` and `part_of_speech`.
- `results/lexicon_v1.json` - the 19,131 base lexemes. **A base is only ever
  chosen from this inventory.** A form whose base is not a lexeme stays
  unlinked, even if a gloss names it.
- `results/dangling_resolution.json` - forms the graph could not resolve. Only
  targets the resolver called `derived/inflected form` or `resolved` are
  examined (571 of 867); OCR fragments and citations are not forms.
- `results/grammar_reference.json` - attested paradigm cells and the
  `-it` feminine / `-āč` plural statements.
- `harari_ctx/normalize.py` - the key function (diacritics stripped,
  parentheses to spaces, casefolded).

## Method

For every entry the module collects evidence, groups it by the lexeme each item
points at, and decides once with the whole inventory in view.

1. **Explicit dataset statements.** A parent entry's `derived_forms` lists the
   form, sometimes with a type (`feminine`, `causative`, `passive`,
   `verbal noun`, `variant`, ...). A gloss can also name a base
   (`plural of X`, `fem. of X`, `causative of X`, ...). These are the strongest
   evidence.
2. **Grammar reference.** A verb paradigm cell carries its `lemma`
   (`sabara` is a form of `sabar`). A noun/pronoun record can confirm a feature
   (feminine gender, plural number) for the exact form, which upgrades the
   matching shape rule.
3. **Reference targets.** A `see` cross-reference that resolves to a lexeme,
   or a dangling form resolved by `harari_ctx.refs`, is supporting evidence
   only - a cross-reference does not assert derivation.
4. **Morphological shape.** `-it` (feminine), `-āč/-yāč` (plural), `t-/tä-`
   (passive/reflexive), `a-/as-` (causative), `mä-` (verbal noun), and
   reduplication. Shape is weak evidence and **never decides a link alone**.

The candidate's base must exist in `lexicon_v1` and must not be the entry
itself. Each candidate is scored from its strongest evidence plus a bonus for
agreeing evidence of different kinds. If two candidates tie, the decision is
`ambiguous` with the candidates and their reasons; the code never breaks a tie
by alphabet. Otherwise the best candidate is linked, or the entry is left
unlinked with the reason.

`base_id` is the `lexicon_v1` key - the normalized headword, which is the
schema's identity for a lexeme. `entry_id` is the dataset entry id; for
dangling forms, which are not dataset entries, it is the etymology graph node
id `dangling:<raw>`.

## Relations

| relation | meaning |
| --- | --- |
| `plural` | plural of a singular base (`-āč/-yāč`; e.g. `ya'āč` from `ya'`) |
| `feminine` | feminine counterpart (`-it`; e.g. `gumnit` from `gumna`) |
| `causative` | causative of a verb (`a-/as-`; e.g. `amasata` from `mäsäta`) |
| `passive` | passive/reflexive of a verb (`t-/tä-`; e.g. `taraxaba` from `räxäba`) |
| `diminutive` | diminutive of a base |
| `verbal_noun` | verbal noun (`mä-`; e.g. `mäsdäri` from `asäla`) |
| `variant` | spelling/notation variant or metathesis of the same lexeme |
| `other` | a derived form whose relation the sources do not name |

Confidence is `high` when an explicit typed statement or a fully agreeing
combination decides, `medium` when one labelled source decides, and `low`
when only weak evidence would decide (no such link is emitted: two weak
signals are not enough).

## Results

933 links (`other` 808, `causative` 74, `passive` 19, `variant` 16,
`feminine` 8, `plural` 5, `verbal_noun` 3); confidence: 107 high, 826 medium.
Of these, 562 are dataset entries and 371 are dangling forms; 13 decisions are
ambiguous and 197 dangling forms stay unlinked (all multiword phrases).

The 13 ambiguous decisions (10 entries, 3 dangling forms) are compounds or
homograph forms that two different parents could claim, for example `dūssār`
(`dūs` vs `zär`), `maṭṭāča` (`attāča` vs `āča`), and `satara` (`satir` vs
`sēṭara`).

## Limits and counter-examples

- **Gloss patterns are noisy OCR.** `plural of` and `pl. of` occur only a
  handful of times, and the captured base is often an Arabic word
  (`pl. of midfa'`) or the English word inside a phrase (`form of address`).
  A pattern is accepted only when the captured word is a lexeme.
- **Suffix rules have counter-examples.** The grammar attests the morphemes,
  not a rule that every word ending in them is a form:

  | suffix | counter-example (entry -> base that the rule finds) |
  | --- | --- |
  | `-t` | `ḥarat` "four" -> `hara` "go"; `dinät` "wealth" -> `dina` "cloud"; `ġännät` "Paradise" -> `ganna` "rainy season"; `ḥamāṭ` "mother-in-law" -> `hama` "slander" |
  | `-it` | `fāṭit` "rope" -> `fāṭ` "pole"; `märīt` "smallpox" -> `mār` "earwax"; `sanit` "ironsmith" -> `san` "groin"; `šāqīt` "grocery" -> `saq` "money" |
  | `-āč` | `arač` "anger" -> `ar` "shame"; `āwāč` "elderly people" -> `aw` "or"; `gäräbāč` "about" -> `gäräb` "direction" |
  | `t-/tä-` | `tabaga` "be satisfied" -> `baga` "syphilis"; `tafaga` "seek one another" (reciprocal, not passive) |
  | `a-` | `aba'ara` "make deep" -> `ba'ara` "ox" (the homograph, not the root) |
  | `mä-` | `mäftaḥ` "key" is an instrument noun, not a verbal noun; `mahasa` "destroy" -> `hasa` "rub" |

  For this reason `-t` is recorded in the report but excluded from decisions
  entirely, and `-it`/`-āč` are accepted only with a confirming gloss,
  grammar record or explicit dataset statement.
- **Prefixes are ambiguous.** `t-` is also the 2nd person imperfect prefix and
  a reflexive/reciprocal marker; `a-` is not always causative; `mä-` also marks
  instrument and place nouns. Prefix shapes are only used when a parent entry
  or the grammar names the relation.
- **Multiword forms are not lemmas.** A phrase such as `absum zālāšo` is listed
  under `absum`, but it is a compound whose head is one component. Multiword
  forms with no named relation are kept as weak evidence and stay unlinked
  (197 dangling phrases and the untyped entry phrases).
- **Homographs and duplicate entries.** The dataset has many entries for the
  same headword; each entry gets its own decision, so the same link can appear
  more than once with different entry ids. The base is the shared lexeme.
- **No semantic check.** The decision compares spellings and source labels,
  not meanings. A shape plus a homographic base can still be wrong, which is
  why such links are `medium`, not `high`.
