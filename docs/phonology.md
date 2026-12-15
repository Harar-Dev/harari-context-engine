# Harari phonology

The consonant and vowel inventory of Harari as it is attested in this
repository, with the evidence for each phoneme, plus a best-effort
Latin-to-IPA converter. The machine-readable version is
`results/phonology.json`; the converter is `harari_ctx.phonology.to_ipa`.

## Where this comes from

- `dataset.slim.json` - 31,756 entries of Leslau's *Etymological Dictionary of
  Harari* (1963). 30,688 entries carry a Ge'ez field and 8,863 an Arabic field,
  so the same word is often written in three scripts.
- `harari_ctx/translit.py` - the canonical transliteration, its variant groups
  and the contrasts it deliberately keeps.
- The grammar texts in `external_sources/text`: Leslau's *Gleanings in Harari
  Grammar*, Ali Naji's *Break Down of Harari Grammar*, and Rose's paper on
  long-distance vowel-consonant agreement.

The Ge'ez field is an abugida, so its fidel rows are a phonemic statement: a
language that writes both ሀ and ሐ, or both ሰ and ሸ, is distinguishing those
sounds. For every entry with a Latin headword and a Ge'ez field (30,670
entries) the two were aligned; the alignment independently reproduces the
mapping in `translit.py` (for example b -> በ, t -> ተ, q -> ቀ, x -> ኸ, ḥ -> ሐ).
Arabic letters were aligned the same way. Every example below is a real
dataset entry with its gloss; the converter check in
`python -m harari_ctx.phonology` confirms all of them are in the dictionary.

The dataset uses 33 distinct Ethiopic consonant rows (plus the section mark
`፠`). The inventory covers all 33.

## Consonants

34 consonant phonemes: 25 high confidence, 3 medium, 6 low. The IPA column is the conventional value; where the sources do not settle it the row is marked low or medium and the reason is in the notes.

| IPA | Latin | Fidel | Arabic | Conf. | Example words |
|---|---|---|---|---|---|
| ʔ | ʼ | አ ኡ ኢ ኣ ኤ እ ኦ | ا أ | high | zär'fi ''envelope for letter''; zära'a ''sow''; yässa'a 'then' |
| b | b | በ ቡ ቢ ባ ቤ ብ ቦ | ب | high | zubra 'the sixth period of the kirmi-s…'; zubānān 'the fourth period of the zīrāt-…'; ziräbitta ''the fifth day from today'' |
| p | p | ፐ ፑ ፒ ፓ ፔ ፕ ፖ | ب | medium | property 'bridegroom'; pōlis 'police'; pilis 'police' |
| v | v | ቨ ቩ ቪ ቫ ቬ ቭ ቮ | ف | medium | wāvēg 'something that gives'; wāvāsa 'confiscate'; voda 'attack; make an incursion' |
| f | f | ፈ ፉ ፊ ፋ ፌ ፍ ፎ | ف | high | zūrgāf 'of the forehead used by girls'; zəruf 'bold'; zärgāf ''ornament of the forehead used…' |
| m | m | መ ሙ ሚ ማ ሜ ም ሞ | م | high | zugma 'first-born'; zōm 'even (adv.)'; ziḥmirīra 'shivering or shaking because of…' |
| w | w | ወ ዉ ዊ ዋ ዌ ው ዎ | و | high | zāwiya ''a boarding room in the mosque…'; zälwäqti 'outside of usual'; yäwm 'day' |
| t | t | ተ ቱ ቲ ታ ቴ ት ቶ | ت | high | zunzurti ''span' (measure of length)'; zita ''who is''; zirāt ''the season of the year extendi…' |
| tʼ | ṭ ț | ጠ ጡ ጢ ጣ ጤ ጥ ጦ | ط ك | high | yikūṭ 'like this, such a thing'; xōläṭa 'be acid, be sour, have the tast…'; xēṭäba 'preach' |
| d | d | ደ ዱ ዲ ዳ ዴ ድ ዶ | د | high | zuhdi 'piety'; zilbad 'strange country (lit. which is…'; zēgāda 'distend' |
| dʼ | ḍ | ዻ |  | low | näḍäba 'raised seat, elevated terrace'; millaḍ 'security'; māwārḍi 'rose' |
| s | s | ሰ ሱ ሲ ሳ ሴ ስ ሶ | س | high | ziqurqusta ''the sixth day from today''; ydndsmam 'at least; even a little'; yässa'a 'then' |
| ʃ | š sh | ሸ ሹ ሺ ሻ ሼ ሽ ሾ | ش | high | shaqa 'laugh'; rashada 'be mature; serious'; nushi 'advice' |
| sʼ | ṣ | ጸ ጹ ጺ ጾ ጿ | ص | high | ṣubḥi '(after'; ṣubāḥ 'afternoon — asri'; ṣo'za 'ṣōza :: 'early morning' (after…' |
| ɬ | ś |  |  | low | xäśāra 'lose in business, be bankrupt'; wùśil 'kind of bush (serving as remedy…'; wàśmāṭ 'thin flexible stick used for wh…' |
| z | z | ዘ ዙ ዚ ዛ ዜ ዝ ዞ | ز | high | zūrgāf 'of the forehead used by girls'; zunzurti ''span' (measure of length)'; zulli 'dull of appearance (either beca…' |
| ʒ | ž | ዠ ዢ ዥ | ج | low | yibazhi 'most'; yibäzhi 'most'; mizhab 'religious sect' |
| n | n | ነ ኑ ኒ ና ኔ ን ኖ | ن | high | zunzurti ''span' (measure of length)'; zubānān 'the fourth period of the zīrāt-…'; zingo ''zinc'' |
| ɲ | ñ | ኘ ኙ ኚ ኛ ኜ ኝ ኞ | ي | high | ziñātē 'time approaching'; ziñāt '(n.)'; zarārāñña ''hesitate in choosing'' |
| ŋ | ŋ |  |  | low | kāŋi 'an s-shaped hook of iron'; gāŋqa 'tendon'; fiŋgān 'jar of clay' |
| l | l | ለ ሉ ሊ ላ ሌ ል ሎ | ل | high | zulli 'dull of appearance (either beca…'; zilbad 'strange country (lit. which is…'; zēläma ''do an injustice'' |
| r | r | ረ ሩ ሪ ራ ሬ ር ሮ | ر | high | zūrgāf 'of the forehead used by girls'; zunzurti ''span' (measure of length)'; zubra 'the sixth period of the kirmi-s…' |
| tʃ | č c ch | ቸ ቹ ቺ ቻ ቼ ች ቾ | ش ت | high | chara 'scratch leaving marks'; awacha 'rinse sorghum grain with water…'; zālbāč ''such as' (plural form)' |
| tʃʼ | č̣ | ጨ ጩ ጪ ጫ ጬ ጭ ጮ | ك | high | qōč̣a 'cut'; nāč̣a 'off meat'; dubbedč̣o 'mixed with pepper and salt and…' |
| dʒ | ǧ j | ጀ ጁ ጂ ጃ ጄ ጅ ጆ | ج | high | zānjābil 'ginger'; tirawija 'run'; tajalafa 'lay hold of something fast' |
| j | y | የ ዩ ዪ ያ ዬ ይ ዮ | ي | high | ziyāra ''visit' (n.)'; zäyt 'olive oil'; zāyt ''olive oil'' |
| k | k | ከ ኩ ኪ ካ ኬ ክ ኮ | ك | high | zikri 'a religious book in praise of t…'; zikra 'guinea-fowl'; zakka 'tithe' |
| q | q | ቀ ቁ ቂ ቃ ቄ ቅ ቆ | ك | medium | zuḥuq 'thin flat bread made from wheat…'; ziqurqusta ''the sixth day from today''; ziq ''upper part of the dress called…' |
| g | g | ገ ጉ ጊ ጋ ጌ ግ ጎ | ج | high | zūrgāf 'of the forehead used by girls'; zugma 'first-born'; zingo ''zinc'' |
| ɡʷ | gʷ gw | ጐ |  | low | ዲልጐት 'ድካም'; መጐፋ 'Push'; መጐፈል 'መክሳት' |
| x | x ḫ kh ẋ χ | ኸ ኹ ኺ ኻ ኼ ኽ ኾ ኀ … | خ | high | sukhar 'sugar'; ukhu-zo-be 'for nothing; in vain; just so'; ḥarīr dukhān 'for ladies' clothes' |
| ħ | ḥ | ሐ ሑ ሒ ሓ ሔ ሕ ሖ | ح | high | zuḥuq 'thin flat bread made from wheat…'; ziḥmirīra 'shivering or shaking because of…'; ziḥma 'fever' |
| h | h | ሀ ሁ ሂ ሄ ህ ሆ | ه | high | zuhdi 'piety'; zēhaba 'drag on the ground'; zāllhabi 'unusual' |
| ʕ | ʿ | ዐ ዒ ዓ ዕ | ع | low | tisʿin 'ninety'; šarʿi 'Moslem law'; niʿmāt 'bounty, blessing' |

Reading the table:

- **Arabic neutralizes several contrasts.** The Arabic field writes ك for both
  k and q (and for x in some entries), ج for both g and ǧ, ب for both b and p,
  and ف for both f and v. It never uses ق, ض, ظ or غ. Arabic is therefore
  corroboration, not an independent inventory.
- **x has two fidel rows.** The normal spelling is ኸ (1,262 occurrences); the
  classical ḫ row ኀ occurs 3 times and is treated as the same phoneme, which is
  what `translit.py` decided from the script evidence.
- **ጠ is sometimes /x/.** Entries such as `xāna` are written ጠነ in the Ge'ez
  field but should be ኸነ. This is an OCR confusion between ኸ and ጠ, not a
  phoneme; it is why the Arabic column of ṭ shows ك as well as ط.
- **h and ḥ are kept apart** because the script distinguishes ሀ and ሐ in every
  aligned occurrence. Many cross-source pairs that differ only h/ḥ have the
  same gloss, so part of the distinction may be orthographic in Arabic
  loanwords; the inventory follows the script.
- **p and v are loan phonemes** with their own fidel rows (ፐ 60, ቨ 86).

## Vowels

Five vowel qualities with long counterparts, plus central ə:

| IPA | Latin | Long | Fidel order | Examples |
|---|---|---|---|---|
| a | a | aː | 1, 4 | aʿa'ib 'splendid; extraordinary'; gimla 'wholesale'; nasif 'clean; tidy; neat' |
| e | e | eː | 5 | abarera 'be free and independent (youn…'; dirre 'plain'; mireha 'women of the same husband in…' |
| i | i | iː | 3 | aʿa'ib 'splendid; extraordinary'; ḥabāri 'blossom'; qasim 'surveyor of land' |
| o | o | oː | 7 | abbayoye 'my wife'; gesso 'kind of plant used in prepara…'; qof 'nude; naked; empty' |
| u | u | uː | 2 | abasuqa 'soak'; hafusa 'take something with hands or…'; qätätu 's of wood' |
| ə | ə ä | - | 6 | əbiʾ 'tear (n.)'; čəxāl 'peg'; qənṭər 'male organ' |

The Ethiopic vowel orders are used as follows in the dataset:

| order | value | evidence |
|---|---|---|
| 1 | a (default) | aligned with Latin a 8,983 times against ä 15 times |
| 2 | u | |
| 3 | i | |
| 4 | a | ማ = mā, ራ = ra; less frequent than order 1 |
| 5 | e | |
| 6 | ə or no vowel | also writes consonant clusters and the first half of a geminate |
| 7 | o | |

1st order is *not* the pan-Ethiopic /ä/: Harari uses it for its default /a/.
Length is a separate mark: a macron or circumflex in Latin, the combining
Ethiopic length mark U+135E in fidel (3,136 occurrences). `ä` is kept distinct
from `a` by the transliteration scheme, but in the dataset it is overwhelmingly
6th order (1,765 occurrences), so it behaves like ə; the converter renders both
as ə. That is a best guess - ä could also be [a] or [ɛ] (see the uncertainties).

## Gemination

Gemination is marked in Latin by doubling the consonant letter, and in fidel by
writing the doubled syllable: the first consonant takes the 6th (vowelless)
order (`dabal` ደበል against `dabbal` ደብበል). The Arabic field does not mark it.

It is phonemic. 79 canonical headword pairs differ only by one
doubled consonant and have different glosses; the script check in
`harari_ctx.translit` found that 46 of 46 same-source pairs also have different
Ge'ez fields. Examples:

| single | gloss | geminate | gloss |
|---|---|---|---|
| ala | cane (of durra/sorghum) when still fresh; st… | alla | God |
| amin | peace; well-being; well; good; in good healt… | ammin | Amen! |
| asir | explanation and translation of Moslem religi… | assir | ten |
| awal | kind of game played by girls | awwal | former; formerly |
| bala | where is he? | balla | blind |
| gabar | inner lining of cloth | gabbar | vassal |

The converter marks a geminate with `ː` on the consonant: `dabbal` -> `dabːal`.

## Vowel length

Length is marked by a macron in Latin and by U+135E in fidel, and is
phonemic in the sources that mark it. It is *not* merged with the short vowel,
because that would merge words. Examples with clearly different meanings:

| short | gloss | long | gloss |
|---|---|---|---|
| säğğaʼ | bold | säğğāʼ | courageous |
| xaša | want (v.) | xašā | desire, like |
| č̣af | summit | č̣āf | branch |
| abo | small spear | abō | exclamation of embarrassment or of boredom |
| amin | peace; well-being; well; good; in good healt… | āmin | honest |

The count is soft: 242 canonical pairs differ only in length and
have non-identical gloss strings, but many are the same lexeme reworded by two
sources, and many entries simply omit the macron. The minimal pairs above were
checked by hand for different meanings. Doubled vowel letters (`aa`, `ee`) are
not length: they usually span a morpheme boundary, so the converter writes them
as two vowels (`aa` -> `a.a`).

## What the sources do not settle

- **q**: fidel ቀ is a different row from ከ, but Arabic writes both with ك. The
  IPA could be /q/ or /kʼ/. Kept as /q/ with medium confidence.
- **ś** (`ɬ`): the ሠ row never occurs in the dataset, so there is no script
  evidence at all. It is the Semiticist lateral sibilant and is kept apart from
  s, but its Harari value is unconfirmed.
- **ž** (`ʒ`): only 7 fidel occurrences (ዠ), spelled `zh` in Latin. It may be a
  variant of ǧ rather than a separate phoneme.
- **ŋ**: no fidel and only 6 Latin occurrences. Probably an allophone of n
  before velars, not a phoneme.
- **gʷ**: 9 occurrences of ጐ, all in Ge'ez-script headwords. The labialization is
  real in the script but has no Latin or Arabic confirmation.
- **ḍ**: 4 occurrences of ዻ, all in Ge'ez-script headwords; no Latin or Arabic
  field to confirm the value, so the IPA `dʼ` is a guess.
- **ʿ**: only 62 fidel ዐ and 6 Arabic ع, and sources often omit or respell it.
- **p, v**: loan phonemes; Arabic has no p and writes both with ب/ف.
- **ä**: kept apart from a by `translit.py`, but its phonetic value (ə, a or ɛ)
  is not settled.
- **Allophony that could not be confirmed from the data**: palatalization of
  coronal consonants before front vowels (described by Rose), n -> ŋ before
  velars, and whether the epenthetic vowel is [i] (Rose) or [ə] (as the 6th
  order suggests). The inventory lists phonemes only, not their allophones.
- **Labialization is not recoverable after transliteration**: `translit.py` maps
  ʷ to w, so `to_ipa` cannot tell gʷ from g + w and does not try.

### Latin graphemes the converter cannot resolve

These occur in headwords but have no agreed value in the sources. `to_ipa`
keeps them visible as `⟨x⟩` instead of dropping them:


`ġ` (106), `é` (83), `ğ` (64), `ü` (31), `ň` (29), `ö` (25), `ï` (19), `ḍ` (17), `ç` (14), `å` (14), `ḳ` (12), `ħ` (11), `ą` (8), `à` (7), `ŋ` (6), `ë` (5), `ı` (4), `ẓ` (3), `ă` (3), `ṇ` (3), `ṛ` (3), `ḷ` (2), `ń` (2), `ḡ` (2), `ạ` (1), `ḵ` (1), `ṅ` (1), `ť` (1), `á` (1), `ɔ` (1), `ǟ` (1), `è` (1), `ù` (1), `ę` (1)


## The Latin-to-IPA converter

`harari_ctx.phonology.to_ipa(s)` canonicalizes the spelling with
`translit.to_canonical` and then rewrites grapheme by grapheme:

| input | IPA | why |
|---|---|---|
| `bāya` | `baːja` | macron -> ː, y -> j |
| `ḥarar` | `ħarar` | ḥ is pharyngeal, not h |
| `dabbal` | `dabːal` | doubled consonant -> geminate |
| `ṭ` / `č̣` / `ṣ` | `tʼ` / `tʃʼ` / `sʼ` | ejectives |
| `sikha` | `sixa` | kh is the velar fricative |
| `aa` | `a.a` | doubled vowel letters are not length |
| `é` | `⟨é⟩` | unresolved, but still visible |

`ipa_segments(s)` returns the same segmentation as a list of
`{grapheme, ipa, resolved}` records, so a caller can see exactly what was
resolved and what was not.

