# Why this needs long context

The dictionary is a graph disguised as a book.

- An entry's etymology names other entries, often hundreds of pages away.
- The same root reappears under different headwords with different diacritics.
- Cognates cite Arabic/Ge'ez/Amharic forms that must be aligned against the
  Harari headword inventory to stay consistent.

Every question we ask of it is *global*: "does this target exist anywhere?",
"are these the same word?", "is this cognate pointing at that headword?".
A per-page model with retrieval can answer local questions ("what does this
page say?") but not global ones, because no single chunk contains the answer.

Putting the whole book in one request turns those global questions into
lookups over a context that actually contains the whole graph.

Measured on the real book: 152 page extractions, 2,655,357 characters,
834,647 prompt tokens in a single `subq-savant-1.4` request, 203.6 seconds.
