# Dataset gaps: the 12 absent headwords and the 165 sense mismatches

## The question

`results/backup_diff.json` showed that the pre-missing backups are strict
subsets of the current page extractions, so they cannot restore anything.  It
also showed that 177 backup/current entries do not line up one-to-one with
`dataset.slim.json`:

- 12 entries whose normalized headword is absent from the dataset;
- 165 entries whose headword is present but whose sense text differs.

Those are questions about the dataset build, not about the backups: did the
merger drop the entry, rename it, or update its sense on purpose?  This report
answers that by looking the records up in the whole 31,756-entry book again.

## Method

`python3 -m harari_ctx.dataset_gaps` recomputes the 177 records from the same
inputs as the backup diff (the diff artifact keeps only three examples per
page, and the gap records are not among them), then for each record:

1. **Search by every available key.** The page spelling is expanded through
   its parenthesized variants (`(ad)däräqa` -> `addäräqa`, `däräqa`), and each
   variant is looked up under `normalize` and under the canonical
   transliteration.  The dataset's stored `headword_normalized` field is also
   used as a key, because it does not always equal `normalize(headword)`.
2. **Search by script.** If the page entry carries a Ge'ez or Arabic form,
   the dataset is searched by that form too (length marks and Arabic vowel
   marks ignored).  Only 8 page entries carry a Ge'ez form and 4 an Arabic
   form, so this route is rare but real.
3. **Search the same page.** Entries whose `source.page` equals the record's
   page are always candidates.  This is what finds words the merger rewrote
   beyond recognition (`wəy` -> `wāy`, `mäčča` -> `mēča`).
4. **Score by meaning.** A candidate wins on how much of the page sense it
   covers, first within one sense and then across the whole entry, with
   headword similarity and same-page origin as tie-breakers.  A homonym with
   a similar spelling therefore cannot beat the entry that actually explains
   the gloss.

Sense pairs are then classified as `superset` (the dataset keeps everything
the page says and adds more), `subset` (the page says something the entry
lacks), `reword` (paraphrase, or notation-only: punctuation, diacritics, a
split sense) or `contradiction` (low token overlap).  A headword is
`merged_under_variant` when a candidate covers at least half the page sense,
`uncertain` when it covers less, and `truly_absent` when nothing does.

The harari dataset and pages are read-only throughout; the only write is
`results/dataset_gaps.json` in this checkout.

## Counts

| group | records | verdicts |
| --- | ---: | --- |
| absent headword | 12 | `merged_under_variant` 12 |
| sense mismatch | 165 | `superset` 117, `reword` 47, `subset` 1, `contradiction` 0 |

All 47 `reword` records are notation-only: the dataset has the same words with
different punctuation, diacritics, or split across two sense objects.  No
genuine contradiction remains after whole-book matching.

A first pass that matched only on the normalized headword produced four
spelling-variant mismatches (`bāyag`/`biyag`, `gəy`/`gay`, `ġāt`/`qat`,
`ġuma`/`guma`) and one apparent contradiction: page `ṣubḥi` was compared with
the imported `har:subhi-9c9295` ("after ificic") instead of `har:subhi`
("after ṭǝf ṭǝrār").  Searching the whole book found the latter with the exact
page text, so the contradiction was a homonym artifact, not a dataset error.

## The 12 absent headwords

None was lost.  Each page headword resolves to an existing entry; the exact
key missed because of a spelling convention or because the merger folded the
entry into a neighbour.

| page | page headword | matched entry | other entry covering the sense | why the exact key missed |
| ---: | --- | --- | --- | --- |
| 67 | `(ad)däräqa` | `har:addaraqa` (`addaraqa`) | `har:daraqa` (`däräqa`, causative sense) | parenthesized variant: page key `ad daraqa` vs `addaraqa` |
| 75 | `(ta)gəba` | `har:a-gaba` (`(a)gäba`) | - | merged into the `(a)gäba` entry, which lists `sit` and the derived form `(ta)gəbäla` |
| 75 | `gəbära` | `har:a-gabara` (`(a)gäbära`) | `har:gebara` (`gēbāra`) | headword rewritten with a prefix; both entries carry the bride sense |
| 85 | `ġuḥ` | `har:guh` (`ġuħ`) | - | normalizer drops `ħ` but not `ḥ`: page key `guh` vs dataset `gu` |
| 101 | `kāngi` | `har:kangi` (`kāŋi`) | - | `ng` in the page vs `ŋ` in the dataset (Ge'ez `ከ፞ŋi`) |
| 111 | `mäčča` | `har:meca` (`mēča`) | `har:ta-macca` (`(ta)mäčča`, duplicate senses) | merged into two entries; the page senses are also duplicated under `(ta)mäčča` |
| 115 | `(a)mälaṭa` | `har:amalata` (`amalata`) | `har:malata` (`mäläta`) | parenthesized variant; both entries carry `escape` |
| 132 | `(tä)qlāqäla` | `har:a-qlaqala` (`(a)qläqäla`) | - | page prefix `tä`, dataset prefix `a` |
| 139 | `(a)qāṭära` | `har:qatara` (`qāṭära`) | `har:aqatara` (`aqatara`) | parenthesized variant; both entries carry `line up in a circle` |
| 144 | `sābaḥa` | `har:sabaha` (`sābaħa`) | - | `ḥ` vs `ħ` notation |
| 150 | `säraära` | `har:sarara` (`ṣärära`) | `har:as-saraara` (`(as)säraära`) | vowel notation `äa` vs `a`; two entries share the sense |
| 170 | `wəy` | `har:way` (`wāy`) | - | `ə` vs `ā`; the page lists `wəy` `hot` separately from `wāy` `woe!, misery`, the dataset merged both |

The pattern is the same for most of them: the merger renamed or folded the
entry, and the backup diff's exact key could not follow.  Two cases are worth
a human look: `mäčča` has its senses duplicated under `(ta)mäčča` and
`mēča`, and `wəy` `hot` was appended to the homonym `wāy` `woe!, misery`.

## The 165 sense mismatches

- **117 superset.** The page text is present and the dataset entry has more:
  another sense of the same word, a fuller gloss, or a second homonym that
  the merger put in the same record.  Example: page `i` "yes, certainly" vs
  `har:i` "yes, certainly" + "yes".  No correction is warranted.
- **47 reword (notation only).** Same words, different punctuation,
  diacritics or sense splitting.  Example: page `əbiʾ` "tear (n.)" vs
  `har:abi` "tear n.".
- **1 subset.** Page `dūs` lists "honey" twice while `har:dus` has it once.
  That is a duplicated page sense, not a lost meaning, so no correction is
  proposed.

## Proposed corrections, ranked by confidence

Every proposal is an `add_alias` on the entry that already holds the sense:
the data is present, only the page spelling cannot reach it.  Nothing was
applied.

### High confidence (exact sense match, score 1.0)

| page headword | alias on entry |
| --- | --- |
| `(ad)däräqa` | `har:addaraqa` |
| `kāngi` | `har:kangi` |
| `(a)mälaṭa` | `har:amalata` |

### Medium confidence (sense matches, but the spelling or the merge is ambiguous)

| page headword | alias on entry | note |
| --- | --- | --- |
| `(ta)gəba` | `har:a-gaba` | also `har:ta-geba` / `har:tageba` mean `sit` |
| `gəbära` | `har:a-gabara` | `har:gebara` carries the same sense |
| `ġuḥ` | `har:guh` | `ħ`/`ḥ` notation |
| `mäčča` | `har:meca` | senses duplicated under `har:ta-macca` |
| `(tä)qlāqäla` | `har:a-qlaqala` | prefix differs (`tä` vs `a`) |
| `(a)qāṭära` | `har:qatara` | also `har:aqatara` |
| `sābaḥa` | `har:sabaha` | `ḥ`/`ħ` notation |
| `säraära` | `har:sarara` | also `har:as-saraara` |
| `wəy` | `har:way` | different word from `wāy`; consider a split |

## Reproduce

```
python3 -m harari_ctx.dataset_gaps
python3 -m unittest discover -s tests -p 'test_dataset_gaps.py'
```

The first command rewrites `results/dataset_gaps.json`; the second runs the
inline-fixture tests.
