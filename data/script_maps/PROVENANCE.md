# TECkit map provenance

Fetched 2026-12-15 from the upstream Harari Unicode project:

- Repository: https://github.com/enabling-languages/harari
- Directory: https://github.com/enabling-languages/harari/tree/master/mapping/teckit
- Commit fetched: `75c7a74b98687c728cf64d55372dba8761905037` (master)
- Raw URLs:
  - https://raw.githubusercontent.com/enabling-languages/harari/master/mapping/teckit/har-latn2ethi.map
  - https://raw.githubusercontent.com/enabling-languages/harari/master/mapping/teckit/har-latn2arab.map
  - https://raw.githubusercontent.com/enabling-languages/harari/master/mapping/teckit/har-ehti-strip-long-vowel.map
  - https://raw.githubusercontent.com/enabling-languages/harari/master/mapping/readme.txt (saved as readme-upstream.txt)

These files are the upstream origin of the copies in
`/home/hash/projects/harari/external_sources/github/` (which carry an
`enabling_` prefix). The Ethiopic and strip-long-vowel maps are byte-identical
to those copies; the Arabic map is byte-identical too, and that is the
problem documented below.

| File | Lines | Bytes | MD5 | SHA-256 | Rules parsed | Single-char rules |
|---|---|---|---|---|---|---|
| har-latn2ethi.map | 1155 | 45207 | 59365c6bd396b33c0b634af2d781e7ff | 239dd67704d3234fd5f840b6f564b2b590c3c7928eebdd01fe97edfba34ab1ee | 1025 | 38 |
| har-latn2arab.map | 706 | 36530 | f7cfd79785fb4c245dc3eb8718d9e5ed | dbf06d2fc4e8f3f939fdeaf3a60823bb8465f75c5bdd0faa00089e0af6fcdef5 | 595 (524 forward) | 0 |
| har-ehti-strip-long-vowel.map | 26 | 1045 | 181a02b5a8d35052aa5d50679d22fc0b | ba21973f3af7e25e1ec1e377e5375352a3a7b098f6175f9d8ff48275bf117013 | 2 | - |

Rule counts come from `harari_ctx.scripts.parse_teckit_map` on the saved files.

## The Arabic map is incomplete upstream

`har-latn2arab.map` ends at line 706 with the comment `; dʼdh`: the file stops
in the middle of the consonant-cluster table, defines no single-letter rules
and no plain consonant+vowel rules (only doubled digraph clusters such as
`ssh` -> شّ and the name exceptions at the top). A transliteration can
therefore only succeed for a handful of words.

Checked, and none of these has a complete copy:

- the old local copy under external_sources: MD5 `f7cfd79785fb4c245dc3eb8718d9e5ed`, identical to upstream master;
- the only fork, https://github.com/behnam/harari: identical file;
- the full git history of the upstream repo: the file was added once in commit `b59907c` (2015-03-13) and never changed; an earlier copy at `mapping/har-latn2arab.map` (commit `56d358e`) is the same 706-line file;
- the Keyman legacy keyboard packages (`hararab.kmp`, `hararabalt.kmp`, `harlatn.kmp`, `harethialt.kmp`) from https://github.com/keymanapp/keyboards: they contain compiled keyboards and fonts, no TECkit converters;
- the Harari Converters MSI in the upstream repo: its WiX source only ships `har-latn2ethi.tec`;
- the Harari 2.0 CD item https://archive.org/details/harari-keyman-20-20090422: the item is restricted ("dark"), every download returns HTTP 403;
- the Harari project report (`harari-keyman-20-20090422.pdf`) documents only the Latin-to-Ethiopic converter and the strip-long-vowels converter, not a Latin-to-Arabic one.

Conclusion: no complete public Latin-to-Arabic TECkit map exists as far as
this search reached. Arabic alignment stays limited by the truncated map;
nothing was reconstructed or invented to fill it in.
