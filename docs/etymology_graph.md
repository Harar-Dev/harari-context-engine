# Etymology and cross-reference graph

Leslau's dictionary mixes two kinds of statement: pointers between Harari
headwords (`see`, `cf.`, `above`) and etymological claims about other languages
(`< Ar. bila`, `~ G. ʾabra`). The graph stage keeps those apart, resolves every
pointer against the headword inventory, and attaches the source locator to
every edge so a claim can be audited.

Artifacts:

- `harari_ctx/graph.py` - the implementation (stdlib only)
- `results/etymology_graph.json` - the graph plus analysis
- `tests/test_graph.py` - inline fixtures

Reproduce:

```bash
python -m harari_ctx.graph
```

## Inputs

| input | role |
|---|---|
| `dataset.slim.json` (read-only, outside this repo) | 31,756 merged entries: `cross_references`, `derived_forms`, `etymology`, `source` |
| `extracted/dictionary/*.json` (read-only) | page extractions with the same structures plus raw reference strings |
| `results/cognate_links.jsonl` | cross-language links built by `harari_ctx.cognates` |
| `harari_ctx/normalize.py` | diacritic-aware matching |

The two dictionary sources overlap. Edges are merged by
`(source, target, type)` and their provenance records are kept, so a citation
seen on a page and in the merged dataset appears once with two locators.

## Nodes

| kind | id | meaning |
|---|---|---|
| `lexeme` | `har:<normalized headword>` | one Harari headword. Entries sharing a normalized spelling collapse into one node; `entries` counts the attestations. |
| `external` | `ext:<language>:<normalized form>` | a form in another language, from a loan source or a cognate citation. |
| `dangling` | `dangling:<raw string>` | a reference target that did not match any headword. The raw OCR string is preserved. |

A miss is never dropped. `Cerulli 249`, `säri 'mountain'` and other prose or
OCR fragments become dangling nodes, and the edges pointing at them are counted
as dangling edges.

Resolution uses `harari_ctx.normalize.normalize`, which strips diacritics,
drops a set of transliteration marks, turns parentheses into spaces and
casefolds. The inventory is built in a first pass over all entries, so a
reference to a headword that appears later in the file still resolves.

## Edge types

| type | source | target |
|---|---|---|
| `cross_reference` | a headword | the referenced headword, or a dangling node. The original reference type (`see`, `see_also`, `cf`, `above`, `below`, `compare`, `reference`, `raw`) is in provenance. |
| `derived_form` | a headword | the derived form, resolved as a headword when possible. |
| `cognate` | a headword | an external form from `etymology.cognates`. |
| `loanword` | a headword | the loan source: an internal lexeme when the source word is itself a headword, otherwise an external language-tagged node. |
| `translation_equivalent` | a headword | an external form from `cognate_links.jsonl` whose relation is `translation_equivalent`. |

`cognate_links.jsonl` also contains `cognate` and `loanword` relations; those
keep their own type. A translation equivalent is not an etymological cognate,
so it is not folded into `cognate` just because it arrived in the same file.
`rejected` links are not edges: they are an explicit negative decision made by
the linking stage.

Each provenance record contains the input file, entry id or line number, page
(when available), and the field-specific details (`reference_type`,
`raw_target`, `origin`, `language`, `word`, `confidence`, ...).

## Analysis

`stats` in the JSON report contains:

- node and edge counts by kind/type, plus the dangling-edge count;
- connected components over the undirected graph, including isolated nodes,
  with the largest components and a size histogram;
- cycles among lexeme-to-lexeme edges, enumerated once per cycle, capped at 50
  (`truncated` says whether the list is complete). Multi-node cycles are listed
  before self-loops; `self_loops` counts all of them;
- the 20 highest-degree nodes;
- external language distribution, by node and by edge;
- the most-referenced dangling raw strings.

## Limitations

- **Reference strings are noisy OCR.** `see min, inta` or `Cerulli 249` are not
  headwords. They stay visible as dangling nodes rather than being guessed into
  a match.
- **Normalization can over-match.** Stripping diacritics merges spellings that
  the dictionary distinguishes (for example emphatic/plain consonants written
  with underdots), and an ASCII apostrophe is not folded with `ʼ`/`ʾ`. Gemination
  is preserved by the normalizer, but two words that differ only by a diacritic
  become one node. The graph is a matching aid, not a phonological claim.
- **Etymology notes are free text.** Only structured `loanword_source` and
  `cognates` fields become edges. Prose such as "cf. also -wa" is not parsed;
  the cross-reference fields are the machine-readable pointers.
- **Language labels are Leslau's abbreviations.** Common ones (`Ar.`, `G.`,
  `Amh.`, `Tna.`, `Ga.`) are canonicalized. Short or ambiguous labels (`W.`,
  `S.`, `Z.`, `Te.`) are kept as their own tags instead of being guessed into a
  language. `Te.`/Tigre is deliberately not folded into Tigrinya.
- **The external side of `cognate_links.jsonl` stays external** even when its
  spelling coincides with a Harari headword: the record says it is a form in
  another language. The internal/external test for loan sources applies to
  `etymology.loanword_source`.
- **Page extractions duplicate the merged dataset.** Merged edges hide the
  duplication, but `entries` on a lexeme counts both sources.
