# Latinization: Harari in Latin with diacritics

`harari_ctx.latinize` converts Harari between Fidel and a Latin spelling with
diacritics, and measures whether that conversion is safe. The MT A/B then asks
the only question that matters: does NLLB translate better when the Harari side
of a parallel pair is Latin instead of Ethiopic?

The code needs no model or tokenizer, so everything below is measured locally
except where a line is explicitly marked as a projection.

## Why try it at all

- Ethiopic is an abugida: one character per consonant+vowel, so it is compact
  in characters but each character carries a lot of information. The working
  figure for Ethiopic tokenizers is about 1.5 characters per token.
- Latin is longer in characters but usually about 4 characters per token, and
  it is the script most of NLLB's vocabulary is built around.
- Leslau-era material is already Latin, so one Latin representation would
  normalize the whole dataset instead of maintaining two script pipelines.
- NLLB has no Harari language token. The current source surrogate is Amharic
  (`amh_Ethi`), which is Ethiopic-script. That is an argument in both
  directions and is exactly why this has to be measured, not assumed.

## Method

The source of truth is the bidirectional TECkit map
`data/script_maps/har-latn2ethi.map` (parsed with the existing
`harari_ctx.scripts.parse_teckit_map`). Its Ethiopic side is an abugida, so the
reverse conversion reads each syllable as **consonant row + vowel order +
optional length mark** rather than picking an arbitrary Latin rule for a
many-to-one Ethiopic string. The row inventory comes from
`harari_ctx.phonology.CONSONANTS`; the vowel orders are the map's own
conventions. `harari_ctx.translit.to_canonical` is applied last, so the output
is the project's canonical spelling (`ā`, `ḥ`, `š`, `č`, `ǧ`, ...).

Conventions that follow `docs/translit.md` and `docs/phonology.md`:

| feature | Fidel | Latin |
|---|---|---|
| short vowel | 1st order `a` | `a` |
| long `ā` | 4th order (the map's `â`) | `ā` |
| long `ē ī ō ū` | 5th/3rd/7th/2nd order + `U+0301` | `ē ī ō ū` |
| length mark | `U+135E` after a syllable | honoured as the same long vowel |
| gemination | doubled syllable (`ደብበል`) | doubled consonant (`dabbal`) |
| 6th order | vowel-less (clusters, first half of a geminate) | no vowel |
| glottal carrier | `አ` row | the vowel alone (`አ` = `a`), `እ` = `ʼ` |
| `h` vs `ḥ` | `ሀ` vs `ሐ` | `h` vs `ḥ` |

The glottal rule matters: writing `ʼa` for `አ` round-trips to `እአ`, because the
map reads `ʼ` as the 6th order. The carrier itself is the glottal stop.

`fidelize()` is the display direction: canonical Latin is first rewritten into
the map's own orthography (`ḥ` -> `h`, `h` -> `ḣ`, `ṭ` -> `x`, `ā` -> `â`, ...)
and then the forward TECkit rules are applied with longest match.

## Round-trip check on the real dictionary

`python -m harari_ctx.latinize roundtrip` reads
`dataset.slim.json` and takes every entry that has both a Latin headword and a
Fidel field: `Fidel -> latinize -> fidelize`.

The dataset has **31,745 entries**. **30,678** of them carry a Fidel field
(1,067 do not), so the round-trip is measured on 30,678 headwords.

| comparison | matches | rate |
|---|---:|---:|
| exact, raw Fidel field | 26,044 | **84.89%** |
| exact, after converting Latin stand-ins in the field | 28,142 | **91.73%** |
| normalized (`normalize_ethiopic`, the project's comparison) | 30,427 | **99.18%** |

The raw exact rate is the strict number and it is honest to report it: about
15% of strings come back with a different but equivalent spelling. The two
dominant causes are length notation (`U+135E` versus the map's `U+0301`) and
sources that mix Latin letters into the Fidel field (`aብ` for `አብ`). The second
row cleans those Latin runs with the same map before comparing - the same thing
`harari_ctx.scripts.canonicalize_geez_field` does - and the third ignores length
notation the way the project's normalizer does.

99.18% normalized is the number that decides safety: the conversion preserves
the word for all but about 0.8% of headwords. Those losses are exactly the
documented ambiguities of the map (`gn` as `ñ` vs `g`+`n`, rare rows such as
`ጰ`/`ፀ`, mixed-script segmentation). They are not hidden.

The Latin produced by the converter matches the dataset's own Latin headword
only about 22% of the time. That is expected and not a failure: the dataset's
headwords use many source spellings, while the converter always produces one
canonical form. The round-trip is the test of the converter, not agreement with
each source's spelling.

## Character cost on the MT rows

`data/mt_sent_v2` has 12,717 rows. Only the Harari side (`src`) is converted;
`tgt` (Amharic/Ethiopic or English) and `direction` are copied byte for byte.

| split | rows | Fidel chars/word | Latin chars/word | char ratio |
|---|---:|---:|---:|---:|
| train | 11,435 | 4.0452 | 5.6568 | 1.3982 |
| dev | 641 | 4.0692 | 5.5924 | 1.3743 |
| eval | 641 | 4.0896 | 5.7130 | 1.3961 |
| **all** | **12,717** | **4.0486** | **5.6555** | **1.3969** |

So Latin costs about **40% more characters** for the same words. That is the
opposite of what a token-cost argument needs - unless the tokenizer's
characters-per-token rate is much better for Latin, which is the whole premise.

### Expected token effect (projection, not a measurement)

No tokenizer is available offline, so **no token count is claimed here**. Using
the working rates quoted above (Ethiopic ~1.5 chars/token, Latin ~4):

```
Fidel tokens/word ~ 4.0486 / 1.5 = 2.70
Latin tokens/word ~ 5.6555 / 4.0 = 1.41
projected token ratio ~ (173715/4) / (124357/1.5) = 0.524
```

That projects roughly **48% fewer source tokens** in Latin, even though Latin
has 40% more characters. Whether NLLB's actual tokenizer behaves like those
rates is exactly what the training run would reveal; the numbers above are an
assumption, not evidence. A shorter token sequence also means less truncation at
`--max-source-length`.

## What the A/B will show

Both arms use the same rows, targets, seed and wide-LoRA recipe; only the Harari
source script changes. Each arm is trained, predicts on `eval`, and is scored
with chrF overall and per direction (`har-am`, `har-en`, `har-om`).

- A clear chrF gain for `latin` means the tokenizer/script effect dominates and
  the 0.8% round-trip loss is not what limits translation.
- A tie or a loss for `latin` means the Fidel signal (or NLLB's Amharic
  surrogate tokenization) is worth more than the token savings, or that the
  Latin normalization collapsed a contrast that mattered.
- The per-direction numbers matter: `har-en` has a Latin target while `har-am`
  keeps an Ethiopic target, so the source-script effect can differ between them.
- chrF differences of a few tenths on 641 eval rows are within noise; read the
  per-direction split and the mean sentence chrF as well as the corpus score.

## Files and commands

| file/dir | content |
|---|---|
| `harari_ctx/latinize.py` | conversion, round trip, MT builder, CLI |
| `data/mt_sent_v2_lat/` | v2 splits, Harari side Latinized, `manifest.json` |
| `scripts/mt/train_runner_lat.py` | Colab runner: wide LoRA, predict, chrF, archive |
| `tests/test_latinize.py` | inline conversion and round-trip fixtures |
| `results/latinization.json` | the measured round-trip numbers |

```bash
python3 -m harari_ctx.latinize roundtrip      # measure the round trip
python3 -m harari_ctx.latinize build-mt       # rewrite data/mt_sent_v2_lat
python3 -m harari_ctx.latinize convert "ሐረር"  # one string
python3 -m harari_ctx.latinize convert --to fidel "ḥarar"
python3 -m unittest tests.test_latinize
```

The prepared A/B command (needs a GPU, not run here):

```bash
python scripts/mt/train_runner_lat.py --arms latin fidel
```
