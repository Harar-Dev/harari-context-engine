# Material inventory - what we hold vs the external catalog

Checked 2026-12-16 against `/home/hash/projects/harari/external_sources` by filename
(matching is heuristic - a "have" means a file with that title/author is present,
not that its text was extracted). The catalog came from an external research
agent; many of its items have no open license, so bulk text stays private.

## We already hold these

| Catalog item | Local holding | Text extracted? | Value for us |
|---|---|---|---|
| Spoken Harari in Conversation (Ali Naji) | `hararibooks/files/spoken-harari-in-conversation-uzv.pdf` | text layer mined | high - English sentence alignment |
| Harari idioms (ሀረሪ ወሬግ ሲናናች) | `scans/hararibooks_harari-idioms-aau/` | scanned pages | high - Harari-Amharic pairs |
| Break Down of Harari Grammar (Ali Naji) | `eh/BreakdownHarariGrammerEH.pdf` + text | yes | high - paradigms |
| Kitāb al-Farāʾiḍ | `scans/hararibooks_keetab-al-fraeed-8zf/` | scanned pages | medium - Ajami text |
| Harari Makhmakha proverbs | `scans/hararibooks_harari-makhmakha-proverbs-td6/` | scanned pages | medium - proverbs |
| Harar Gēy Faqar | `scans/hararigeyfaqareh/` | scanned pages | medium |
| Ethiopians Speak: Part I, Harari (Leslau 1965) | `scans/Ethiopians_Speak-Harari_Wolf_Leslau_s/` | scanned pages | high - Latin + English |
| Wagner, Harari-Texte in arabischer Schrift | `corpus/wagner_harari_texte.txt` (+ detail) | yes | high - Ajami + German |

## We lack these (candidates to acquire)

| Catalog item | Why it would help | Blockers |
|---|---|---|
| ሒብሪ ዋ ጊርጋቦ ቲሪዮዉ ቲሪ - riddles (Fidel + Latin) | dual-script short texts: script mapping + reading practice | no link in the pasted catalog |
| Harari Harfi Kitâb primer (Latin/Fidel/Ajami) | multiscript triples | no link; (c) Australian Saay Harari Association |
| School books grades 1-4 (Harari education bureau) | substantial monolingual Harari prose for later continued pretraining | copyright; previews only |
| Cerulli 1936, Studi etiopici I | fables/legends with Italian translation - classic parallel text | rights unresolved |
| Garad & Wagner 1998, Harari-Studien | German translations, scholarly | publisher copyright |
| Masnoy wedding poem (Banti) | verse + English blocks | scholarly PDF only |
| Song of the Four Caliphs (Banti) | historical stanza pairs | scholarly PDF only |
| Aye Fatuma Liji (gov. publication) | song + English two columns | no open reuse license |
| Harari Wikipedia incubator | CC BY-SA text | tiny (two pages) - not a corpus |
| Burton 1856 appendix | historical | omitted from the Gutenberg edition |

## What matters most

1. **Parallel text** (Harari + translation): Cerulli, Garad-Wagner and the school books add the most; we already hold the two best confirmed bilinguals (Spoken Harari, Ethiopians Speak).
2. **Monolingual Harari prose**: the school books and riddles, for later continued pretraining - not for MT.
3. **Script triples**: Harfi Kitâb and the riddle collection (Fidel + Latin) feed the Latin<->Ge'ez work.

## Action notes

- The pasted catalog lost its URLs; acquisition needs the original document (or a search by exact title).
- Anything acquired stays in the private harari project; only derived analysis goes into the public context engine repo.
- Held-but-scanned books are already queued in the scanned-books language check; their verdicts decide what can be restored.
