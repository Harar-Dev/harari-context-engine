# Harari grammar reference

A machine-readable and human-readable reference for Harari (ISO 639-3 `har`) compiled for the harar.dev digitization project. The companion JSON is `results/grammar_reference.json`; this document renders the same records with notes and citations.

**Evidence rule.** Every cell below is a form actually seen in a listed source, with its locator. Cells that are not attested are simply absent; nothing is reconstructed or invented. Forms whose source is ambiguous, OCR-damaged or internally duplicated in a paradigm table are marked `low`, with the problem stated in the locator. `medium` marks a form that is attested but whose grammatical label is inferred from its position in a table or from a gloss.

**Sources.**

- *Breakdown of Harari Grammar*, Ali Naji (2012) — `BreakdownHarariGrammerEH.pdf` / `.txt`. Cited by printed page and text line of the extracted text.
- *Gleanings in Harari Grammar I*, Wolf Leslau (1965), JAOS 85/2 — `Gleanings-in-Harari-Grammar-I-Leslau.pdf` / `.txt`. Cited by printed page and text line.
- *Etymological Dictionary of Harari*, Wolf Leslau (1963) — merged in `dataset.slim.json` (31,756 entries) and page JSONs in `extracted/dictionary/`. Cited by entry and page.
- The two long grammars available as scans (`Harari-Characteristics-Shack.pdf`, `Ethiopians Speak-Harari_Wolf_Leslau_s.pdf`) have no text layer and were not used (no vision models for text).

## 1. Pronouns

### 1.1 Subject pronouns

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| an | I | 1 sg | high | Breakdown (Ali Naji 2012) — p. 90; text line 4765 |
| enach (also inach) | we | 1 pl | high | Breakdown (Ali Naji 2012) — p. 90; text lines 4767, 4854 |
| akhakh | you (masculine singular) | 2 m sg | high | Breakdown (Ali Naji 2012) — p. 90; text line 4770 |
| akhash | you (feminine singular) | 2 f sg | high | Breakdown (Ali Naji 2012) — p. 90; text line 4771 |
| akhakhach | you (plural) | 2 pl | high | Breakdown (Ali Naji 2012) — p. 90; text line 4772 |
| azo | he | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 90; text line 4776 |
| azze | she | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 90; text line 4777 |
| azeyach | they | 3 pl | high | Breakdown (Ali Naji 2012) — p. 90; text line 4778 |

The 1pl is printed both as `enach` (p. 90) and `inach` (p. 91) in the same chapter. `azo`/`azze` double as demonstratives “that (m./f.)” (dictionary p. 46), and the grammar offers Arabic-origin `huwa` “he” and `hiya` “she” as options (p. 90); the dictionary glosses `hiya` as “this (feminine)” (p. 97), so the two sources disagree on its function and it is not tabulated here as a subject pronoun.

### 1.2 Polite / honorific subject forms

| Form | Gloss | Conf. | Evidence |
|---|---|---|---|
| axāxu | you (polite, speaking to someone) | high | dataset.slim.json (Leslau 1963) — entry 'axāxu', p. 31 |
| azziyu | he (polite form when speaking of someone) | high | dataset.slim.json (Leslau 1963) — entry 'azziyu', p. 47 |

These are the only explicit polite pronouns in the sources: `axāxu` for polite address and `azziyu` for polite reference. See §4.

### 1.3 Possessive suffixes

| Suffix | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| -e | my (possessive suffix) | 1 sg | high | Breakdown (Ali Naji 2012) — p. 94; text line 5046 (kitabe 'my book'); cf. Gleanings p. 155 line 298 |
| -zina | our (possessive suffix) | 1 pl | high | Breakdown (Ali Naji 2012) — p. 94; text lines 5029, 5047 (kitabzina); Gleanings p. 155 line 299 (-zina, -zinia) |
| -kha | your (masculine singular, possessive suffix) | 2 m sg | high | Breakdown (Ali Naji 2012) — p. 94; text line 5049 (kitabkha); Gleanings p. 155 line 293 (-xa) |
| -khash | your (feminine singular, possessive suffix) | 2 f sg | high | Breakdown (Ali Naji 2012) — p. 94; text line 5050 (kitabkhash); Gleanings p. 155 line 296 (-xas) |
| -kho | your (plural, possessive suffix) | 2 pl | high | Breakdown (Ali Naji 2012) — p. 94; text line 5051 (kitabkho); Gleanings p. 155 line 294 (-xo) |
| -zo | his (possessive suffix) | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 94; text line 5053 (garzo); Gleanings p. 155 line 288 (-zo) |
| -ze | her (possessive suffix) | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 94; text line 5041 (garze); Gleanings p. 155 line 291 (-ze) |
| -ziyu | their (possessive suffix) | 3 pl | high | Breakdown (Ali Naji 2012) — p. 94; text line 5040 (gar ziyo); Gleanings p. 155 line 289 (-ziyu) |
| -xma | one's (generalized impersonal possessive suffix) | impersonal | med | Gleanings (Leslau 1965) — p. 155; text lines 300-307 (gelrxd, banddrxdd-be, toyaxad-be) |

The two sources agree on the set: Breakdown p. 94 (`-e, -zina, -kha, -khash, -kho, -zo, -ze, -ziyu`) and Gleanings p. 155 (`-e, -zina/-zinia, -xa, -xas, -xo, -zo, -ze, -ziyu`), differing only in transcription (`kh` = Leslau `x`). Gleanings additionally records the impersonal suffix `-xma` “one’s”, which it says has no parallel in other Ethiopian languages (p. 155).

### 1.4 Reflexive pronouns

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| an uruse | I myself | 1 sg | med | Breakdown (Ali Naji 2012) — p. 99; text line 5325 |
| enach uruszina | we ourselves | 1 pl | med | Breakdown (Ali Naji 2012) — p. 99; text line 5327 |
| akhak uruskha | you yourself (m.) | 2 m sg | med | Breakdown (Ali Naji 2012) — p. 99; text line 5329 |
| akhash uniskhash | you yourself (f.) | 2 f sg | low | Breakdown (Ali Naji 2012) — p. 99; text line 5331 |
| akhakhach uraskho | you yourselves | 2 pl | low | Breakdown (Ali Naji 2012) — p. 99; text line 5332 |
| azo uruszo | he himself | 3 m sg | med | Breakdown (Ali Naji 2012) — p. 99; text line 5334 |
| azze urasze | she herself | 3 f sg | med | Breakdown (Ali Naji 2012) — p. 99; text lines 5336, 5365 |
| azeyach uruszeyy | they themselves | 3 pl | low | Breakdown (Ali Naji 2012) — p. 99; text line 5338 |

The reflexive is a pronoun plus `urus-` with agreement (p. 99). Several 2nd/3rd person forms are OCR-damaged in the source table (`uniskhash`, `uraskho`, `uruszeyy`) and are therefore `low`.

### 1.5 Demonstratives

| Form | Gloss | Gender/Number | Conf. | Evidence |
|---|---|---|---|---|
| yi | this (masculine) | m sg | high | Breakdown (Ali Naji 2012) — p. 96; text lines 5088, 5183 |
| atta (also etta) | this (feminine) | f sg | high | dataset.slim.json (Leslau 1963) — entries 'ətta', 'atta' (p. 35); Breakdown p. 96 text line 5088 |
| hiyach | these | pl | high | Breakdown (Ali Naji 2012) — p. 96; text lines 5089, 5187 |
| ya | that (masculine) | m sg | high | Breakdown (Ali Naji 2012) — p. 96; text lines 5088, 5185 |
| yaach | those | pl | high | Breakdown (Ali Naji 2012) — p. 96; text line 5189 |
| azziyāč | those; they | pl | high | dataset.slim.json (Leslau 1963) — entry 'azziyāč', p. 47 |

## 2. Verb morphology

Harari has two aspects: perfect (no person prefixes) and imperfect (person prefixes) (Breakdown p. 71, quoting Tayech Sime). The sources are richest for the imperfect; perfect forms are mostly attested only in the 3rd person, and those gaps are left empty.

### 2.1 Imperfect (8 persons × 4 verbs)

| Person | `secha` ('drink') | `asenena` ('speak') | `ena` ('take') | `lakam` ('approach') |
|---|---|---|---|---|
| 1 sg | esechakh | asenakh | inasakh | ilakh |
| 1 pl | nisechana | nesinana | ninsana | nilana |
| 2 m sg | tisechakh | tasenakh | tinasakh | tilakh |
| 2 f sg | tisechash | tasinash | tinasash | tilash |
| 2 pl | tisechakhu | tasinakhu | tinasakhu | tilakhu |
| 3 m sg | yesechal | yasinal | yenesal | yilal |
| 3 f sg | tisechat | tasinat | tinasat | tilat |
| 3 pl | yesechalu | yesinalu | yenasalu | yilalu |

Sources: Breakdown pp. 62–63 (secha p. 62 lines 3336–375; asenena p. 62 lines 3380–416; ena p. 63 lines 3438–477; lakam p. 63 lines 3484–3515). The person prefixes are `∅/e-` (1sg), `n-` (1pl), `t-` (2), `y-` (3m), `t-` (3f), `y-...-u` (3pl). `ninsana` (1pl of *ena*) is `low`: it does not match the expected `*ninasana` and is probably an OCR error. `yasinal` and `yesinalu` (3m/3pl of *asenena*) are `medium` because the stem vowel is irregular relative to the rest of the paradigm.

### 2.2 Copula `be` (present)

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| tegn | I am | 1 sg | high | Breakdown (Ali Naji 2012) — p. 61; text lines 3264-3266 |
| tena | we are | 1 pl | high | Breakdown (Ali Naji 2012) — p. 61; text lines 3267-3269 |
| tekh | you are (m.) | 2 m sg | high | Breakdown (Ali Naji 2012) — p. 61; text lines 3276-3277 |
| tesh | you are (f.) | 2 f sg | high | Breakdown (Ali Naji 2012) — p. 61; text lines 3278-3279 |
| tekhu | you are (pl.) | 2 pl | high | Breakdown (Ali Naji 2012) — p. 61; text lines 3280-3282 |
| ta | he is | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3271 |
| te | she is | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3273 |
| teyu | they are | 3 pl | high | Breakdown (Ali Naji 2012) — p. 61; text line 3275 |

### 2.3 Existential/present `hal`

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| halkhu | I am (present) | 1 sg | med | Breakdown (Ali Naji 2012) — p. 61; text line 3283 |
| halena | we are (present) | 1 pl | med | Breakdown (Ali Naji 2012) — p. 61; text line 3285 |
| halkhi | you are (m., present) | 2 m sg | med | Breakdown (Ali Naji 2012) — p. 61; text line 3287 |
| halshi | you are (f., present) | 2 f sg | med | Breakdown (Ali Naji 2012) — p. 61; text line 3289 |
| halkhu | you are (pl., present) | 2 pl | low | Breakdown (Ali Naji 2012) — p. 61; text lines 3283, 3299 (table duplicates the 1sg form; possibly -khum truncated) |
| hal | he is (present) / there is | 3 m sg | low | Breakdown (Ali Naji 2012) — p. 61; text line 3298 |
| halti | she is (present) | 3 f sg | med | Breakdown (Ali Naji 2012) — p. 61; text line 3295 |
| halu | they are (present) | 3 pl | med | Breakdown (Ali Naji 2012) — p. 61; text lines 3291, 3300 |

`hal` also functions as an independent existential particle (“there is”) with `inta` as the “it is” copula (Breakdown pp. 61, 73). The source table prints `halkhu` for both 1sg and 2pl, and bare `hal` for 3m; both are `low` because the 2pl form is probably `halkhum` and the 3m form is probably `hala` but neither is printed. No form is supplied here beyond what is printed.

### 2.4 Past copula `nara` (a complete perfect paradigm)

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| narkhu | I was | 1 sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3303 |
| narna | we were | 1 pl | high | Breakdown (Ali Naji 2012) — p. 61; text line 3305 |
| narkhi | you were (m.) | 2 m sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3307 |
| narshi | you were (f.) | 2 f sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3308 |
| narkhu | you were (pl.) | 2 pl | low | Breakdown (Ali Naji 2012) — p. 61; text line 3309 (duplicates 1sg form; possibly -khum truncated) |
| nara | he was | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3311 |
| narti | she was | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 61; text line 3312 |
| naru | they were | 3 pl | high | Breakdown (Ali Naji 2012) — p. 61; text line 3313 |

This is the only complete 8-cell verbal paradigm in the sources (Breakdown p. 61). It shows the perfect endings `-khu` 1sg, `-na` 1pl, `-khi` 2m, `-shi` 2f, `-khu` 2pl (printed; probably `-khum`), `-∅` 3m, `-ti` 3f, `-u` 3pl. The 2pl cell is `low` because the printed form duplicates 1sg.

### 2.5 Negative copula

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| altegnum | I am not | 1 sg | med | Breakdown (Ali Naji 2012) — p. 33; text line 1929 |
| altenam | we are not | 1 pl | med | Breakdown (Ali Naji 2012) — p. 33; text line 1932 |
| altekhum | you are not (m.) | 2 m sg | med | Breakdown (Ali Naji 2012) — p. 33; text line 1935 |
| alteshum | you are not (f.) | 2 f sg | med | Breakdown (Ali Naji 2012) — p. 33; text line 1937 |
| althkhum | you are not (pl.) | 2 pl | low | Breakdown (Ali Naji 2012) — p. 33; text line 1940 |

The 3rd-person negative forms are garbled in the source table and are omitted.

### 2.6 Perfect (attested 3rd person only)

| Form | Gloss | Person | Conf. | Evidence |
|---|---|---|---|---|
| sabara | he broke | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 72; text line 4000 (jinam murayat sabara 'the mad broke the mirror') |
| bela | he ate | 3 m sg | med | Breakdown (Ali Naji 2012) — p. 72; text line 3998 (abdi bela) |
| wakhabti | she bought | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 59; text line 3180 (aykha khudra wakhabti) |
| mechti | she washed | 3 f sg | med | Breakdown (Ali Naji 2012) — p. 59; text line 3173 (yasmin eraz mechti) |
| beleu | they ate | 3 pl | high | Breakdown (Ali Naji 2012) — p. 59; text line 3181 (aziyach khudru beleu) |
| letu | they went | 3 pl | high | Breakdown (Ali Naji 2012) — p. 72; text line 3996 (weldach letu 'the children went') |

Only 3rd-person perfect forms occur in the readable sources: 3m `sabara`, `bela`; 3f `wakhabti`, `mechti`; 3pl `beleu`, `letu`. 1sg, 1pl, 2sg and 2pl perfect cells are **not attested** in these sources and are left empty.

### 2.7 Jussive and imperative

| Form | Gloss | Category | Person | Conf. | Evidence |
|---|---|---|---|---|---|
| sebar | break! (2m sg) | imperative | 2 m sg | high | Breakdown (Ali Naji 2012) — p. 30; text lines 1750, 1786 (akhak sebiar 'you break') |
| seberi | break! (2f sg) | imperative | 2 f sg | high | Breakdown (Ali Naji 2012) — p. 30; text line 1781 (akhash seberi) |
| yasbar | let him break; may he break | jussive | 3 m sg | high | Breakdown (Ali Naji 2012) — p. 30; text lines 1750, 1788 (azo yasbar) |
| tasbar | let her break; may she break | jussive | 3 f sg | high | Breakdown (Ali Naji 2012) — p. 30; text lines 1750, 1784 (aze tasbar) |
| yesber | let it be broken (jussive) | jussive | 3 m sg | med | Breakdown (Ali Naji 2012) — p. 68; text line 3794 (jussive column of the yesebral table) |
| ayseber | let it not be broken (negative jussive) | jussive-negative | 3 m sg | med | Breakdown (Ali Naji 2012) — p. 68; text line 3792 (negative column) |

Breakdown p. 30 gives the set `sebar` (2m), `seberi` (2f), `tasbar` (3f), `yasbar` (3m); the p. 68 table adds `yesber` (jussive) and `ayseber` (negative jussive). 1sg/1pl/3pl jussive and the 2pl imperative are **not attested** in the sources.

### 2.8 Converb (`-ma`)

| Form | Gloss | Conf. | Evidence |
|---|---|---|---|
| -ma | converb marker ('and then', same subject); suffixed to perfect, imperfect or imperative | high | Breakdown (Ali Naji 2012) quoting Leslau 1970 — p. 44; text lines 2577-2580 |
| yihuru-ma | having gone (converb) | med | Gleanings (Leslau 1965) — p. 159; text lines 714-716 ('go to the river and fetch water') |
| yilu-ma | having said (converb) | med | Gleanings (Leslau 1965) — p. 159; text lines 717-718 |
| yiferdu-ma | having gone down (converb) | low | Gleanings (Leslau 1965) — p. 158; text line 602 ('go down there and') |
| yil-ma | having been (converb; source: 'he feels exhausted') | low | Gleanings (Leslau 1965) — p. 156; text line 444 (luqusw yil-ma) |

Leslau (quoted at Breakdown p. 44) describes the construction as a perfect, imperfect or imperative suffixed with `-ma` and followed by another verb. Attested examples come from Gleanings pp. 156–159. The `-ma` marker itself is `high`; individual forms are `medium`/`low` because the OCR of the surrounding transcription is noisy and the lemma of `yil-ma` is uncertain.

### 2.9 Passive / `t-` stem

| Form | Gloss | Category | Person | Conf. | Evidence |
|---|---|---|---|---|---|
| tisabrat | she is broken (imperfect passive) | passive-imperfect | 3 f sg | med | Breakdown (Ali Naji 2012) — p. 68; text line 3800 (tisabrat column) |
| tesebrumet | she is not broken (negative) | passive-imperfect | 3 f sg | low | Breakdown (Ali Naji 2012) — p. 68; text line 3802 |
| titawaqbazat | it (f.) was known | passive-perfect | 3 f sg | med | Breakdown (Ali Naji 2012) — p. 79; text lines 4327-4328; cf. Gleanings p. 155 line 246 (tittawdqazat) |
| yidaddigazal | it is made | passive-imperfect | 3 m sg | low | Gleanings (Leslau 1965) — p. 155; text lines 242-244 (yidddligazalum) |

## 3. Nouns: gender and plural

### 3.1 Gender

Harari nouns are inflected for gender, number and possession (Breakdown p. 59, citing Leslau). Feminine is overtly marked in many nouns, most clearly by `-it`/`-t`; the grammar itself cites `gidirit (t)` as its gender example (p. 4). Agreement is visible in the pronoun and verb systems: `azzo` “he” vs `azze` “she”, possessive `-zo` “his” vs `-ze` “her”, `yi` “this (m)” vs `atta` “this (f)”, `ta` “he is” vs `te` “she is”, `nara` “he was” vs `narti` “she was”, `yasbar` “let him break” vs `tasbar` “let her break”. There is no attestation in these sources of a general rule that assigns gender to every noun, so none is stated here.

| Form | Gloss | Type | Conf. | Evidence |
|---|---|---|---|---|
| -it / -t | feminine marker on nouns (e.g. gidirit; Harari fem. nouns in -it) | gender-suffix | med | Breakdown (Ali Naji 2012) — p. 4; text lines 391-392 ('gidirit (t) ... gender') |
| adet (also idēt, indet) | woman | gender-lexical | med | dataset.slim.json (Leslau 1963) — entries 'adet', 'idēt', 'indet' |
| mosit | that woman | gender-lexical | med | dataset.slim.json (Leslau 1963) — entry 'mosit' |
| gumnit | person leading a promiscuous life (female) | gender-lexical | med | dataset.slim.json (Leslau 1963) — entry 'gumnit' |
| absumit | grandchild (female) | gender-lexical | med | dataset.slim.json (Leslau 1963) — entry 'absumit' |
| ənəsti (also anasti) | female (of animals) | gender-lexical | med | dataset.slim.json (Leslau 1963) — entries 'ənəsti', 'anasti' |
| askākahti | cackle (fem.) | gender-lexical | low | dataset.slim.json (Leslau 1963) — entry 'askākahti' |

### 3.2 Plural

The productive plural marker is `-āč` (`-ach`), with the post-vocalic allomorph `-yāč` (`-yach`). The grammar notes that `-ach` marks number and that adjectives may repeat the word with `-ach` on the second (Breakdown p. 4 line 391; p. 17 line 1187). The dictionary confirms the morpheme segmentation for pronouns: `ənñāč` = `ənña` + `-āč` “we”, and `axāxāč` “you (pl)”.

| Form | Gloss | Type | Conf. | Evidence |
|---|---|---|---|---|
| -āč (-ach) | plural suffix on nouns and pronouns | plural-suffix | high | Breakdown (Ali Naji 2012) — p. 4; text line 391 ('-ach ... number, afochach'); p. 17 line 1187 |
| -yāč (-yach) | plural allomorph after a vowel | plural-suffix | high | Breakdown (Ali Naji 2012) — p. 96 lines 5089, 5187-5189 (hiyach, yaach); p. 21 line 1432 (Oromoyach, Somaliach) |
| ənñāč | we (ənña + plural -āč) | plural-suffix | high | dataset.slim.json (Leslau 1963) — entry 'ənña' ('ənñāč represents ənña with the plural morpheme -āč') |
| axāxāč (also axaxié) | you (plural) | plural-suffix | high | dataset.slim.json (Leslau 1963) — entry 'axāxāč' |
| afochach | neighborhood associations (pl. of afocha) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 4; text line 391 |
| dukanach | shops (pl. of dukan) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 21; text line 1422 (shaqut dukanach wa baser dukhanach) |
| ugach | roads (pl. of uga) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 27; text line 1650 (bajih quchin ugach hal) |
| kilabach | books (pl. of kitab) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 74; text line 4106 (aba kilabach kataba) |
| indochach | women | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 81; text lines 4378-4380 (indochachbem fizbe ... among the women) |
| eqadach | leaders (pl. of eqadi) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 72; text line 4024 (eqadach mesamat be naru) |
| qubiyach | tombs (pl. of qubur?) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 64; text line 3206 (koot qubiyach 'two tombs') |
| wacharach | donkeys (pl.) | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 81; text line 4375 (wacharach ziyu 'their donkeys') |
| garāč | family (plural of gar 'house') | plural-lexical | high | Gleanings (Leslau 1965) — p. 155; text line 313 |
| darma | boys, young men | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 89; text lines 549-550 (darma mugad) |
| abayo | women | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 60; text line 3197 (abayo sinanam inte 'the women is talkative') |
| weldach | children | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 72; text line 3996 (weldach letu) |
| usuach | people | plural-lexical | med | Breakdown (Ali Naji 2012) — p. 21; text line 1443 (gider usuach 'elderly people') |

Several common nouns use `-ach`: `afochach`, `dukanach`, `ugach`, `kilabach`, `indochach`, `eqadach`, `qubiyach`, `wacharach`. The post-vocalic `-yāč` appears in `hiyach` “these”, `yaach` “those”, `Oromoyach` “Oromos” and `Somaliach` “Somalis”. A few plurals are lexical/collective rather than transparently suffixed (`garāč` “family” from `gar` “house”, `darma` “boys”, `abayo` “women”, `weldach` “children”, `usuach` “people”); these are `medium` because the sources gloss them as plurals but do not give the singular for every one.

## 4. Honorific / deferential register

The sources attest an explicit politeness register in pronouns and address vocabulary, but **no** dedicated honorific verb agreement: no source shows a special verb form for a respected subject, so no such paradigm is claimed here. The 2nd person plural `akhakhach` is not explicitly labelled polite in either source, so it is not included in this section.

| Form | Gloss | Type | Register | Conf. | Evidence |
|---|---|---|---|---|---|
| axāxu | you (polite, speaking to someone) | polite-pronoun | polite/deferential | high | dataset.slim.json (Leslau 1963) — entry 'axāxu', p. 31 |
| azziyu | he (polite form when speaking of someone) | polite-pronoun | polite/deferential | high | dataset.slim.json (Leslau 1963) — entry 'azziyu', p. 47 |
| axaxu baya | use the form of politeness | politeness-lexeme | polite/deferential | med | dataset.slim.json (Gey Sinan Harari dictionary, rmzi/gey-sinan) — entry 'axaxu baya' |
| ināy | respectable lady, matron | address-term | respectful | high | dataset.slim.json (Leslau 1963) — entry 'ināy', p. 37 |
| abba | elder brother; form of address to the father or to an older brother or to a male person older than the speaker | address-term | respectful | high | dataset.slim.json (Leslau 1963) — entry 'abba', p. 25 |
| abbāy | elder sister, mother (form of address abbāyā) | address-term | respectful | high | dataset.slim.json (Leslau 1963) — entry 'abbāy', p. 26 |
| adäb zäla | polite | politeness-lexeme | polite | high | dataset.slim.json (Leslau 1963, index section) — entry 'adäb zäla' |
| haya' zala | polite | politeness-lexeme | polite | high | dataset.slim.json (Leslau 1963, index section) — entry 'haya' zala' |
| hayāʾām | respectful, humble | politeness-lexeme | respectful | high | dataset.slim.json (Leslau 1963) — entry 'hayāʾām', p. 97 |
| gēsa | show respect to a saint | respect-verb | respectful | high | dataset.slim.json (Leslau 1963) — entry 'gēsa', p. 84 |
| āwāč | elderly people, saint, holy shrine | respect-term | respectful | med | dataset.slim.json (Leslau 1963) — entry 'āwāč', p. 45 |

`axāxu` “you (polite)” and `azziyu` “he (polite)” are the core deferential pronouns (Leslau 1963, pp. 31 and 47). `axaxu baya` “use the form of politeness” names the practice. Address terms `abba` (father/elder brother/older man), `abbāy` (elder sister, mother) and `ināy` (respectable lady, matron) encode relative age and status. `adäb zäla` and `haya’ zala` gloss “polite”; `hayā’ām` “respectful, humble”; `gēsa` “show respect to a saint”.

## 5. Known gaps and uncertainties

- **Perfect aspect:** only 3rd-person forms are attested. No 1sg/1pl/2sg/2pl perfect of an ordinary verb appears in the readable sources. The `nara` paradigm is the only complete perfect paradigm, and it is a copula.
- **Imperfect:** 4 complete 8-cell paradigms plus the copulas. Many verb classes are represented by no paradigm at all, and the four paradigms are from one pedagogical grammar (Ali Naji 2012); they have not been independently checked against Leslau.
- **Jussive/imperative:** only 2m/2f imperative and 3m/3f jussive are attested; 1st person and 3pl jussive, and 2pl imperative, are missing.
- **Converb:** the `-ma` construction is attested but only a handful of forms, several OCR-damaged.
- **Gender:** the `-it` feminine marker is supported by the grammar’s own example and by dictionary nouns, but no source states a full gender-assignment rule; lexical gender is only known for the handful of nouns listed.
- **Plural:** `-āč/-yāč` is well supported, but no source gives a complete allomorphy rule, and several plural nouns are listed without their singulars.
- **Honorifics:** only lexical/pronoun evidence. There is no attested honorific verb agreement or full register paradigm; `axaxu baya` is from the Gey Sinan word-list (page field 0), not from Leslau.
- **OCR/transcription:** the Breakdown text is an OCR of a book that mixes Latin transliteration with a private-use Ethiopic font. Latin forms were used; Ethiopic-script-only data was ignored. Where a table printed the same form twice (`halkhu`, `narkhu`), the cell is `low` rather than corrected.
- **Not used:** `Harari-Characteristics-Shack.pdf` and `Ethiopians_Speak-Harari_Wolf_Leslau_s.pdf` are image-only scans; no vision model was used for text, per the task rules.

## 6. Counts

| Section | Category | Attested cells |
|---|---|---|
| pronouns | subject | 8 |
| pronouns | subject-polite | 2 |
| pronouns | possessive-suffix | 9 |
| pronouns | reflexive | 8 |
| pronouns | demonstrative | 6 |
| verbs | imperfect | 32 |
| verbs | copula-present | 8 |
| verbs | existential-present | 8 |
| verbs | copula-past | 8 |
| verbs | copula-negative | 5 |
| verbs | perfect | 6 |
| verbs | imperative | 2 |
| verbs | jussive | 3 |
| verbs | jussive-negative | 1 |
| verbs | passive-imperfect | 3 |
| verbs | passive-perfect | 1 |
| verbs | converb | 5 |
| nouns | gender-suffix | 1 |
| nouns | gender-lexical | 6 |
| nouns | plural-suffix | 4 |
| nouns | plural-lexical | 13 |
| honorifics | polite-pronoun | 2 |
| honorifics | politeness-lexeme | 4 |
| honorifics | address-term | 3 |
| honorifics | respect-verb | 1 |
| honorifics | respect-term | 1 |
| **total** | | **150** |

Confidence totals: high 91, medium 46, low 13.
