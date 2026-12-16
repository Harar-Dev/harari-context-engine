# Re-extraction of the 18 suspicious dictionary pages

Proposal only: nothing under the harari project was modified. Crop outputs
live in `data/prep/repage/`, merged pages in `data/prep/repage/merged/`,
and the machine-readable result in `results/repage_report.json`.

## Method

- 69 vision jobs (4 half-column crops for 17 pages, full page for 143)
  were run with `subq_vision.py --workers 3 --retries 5`. Two crops
  (page 26 and page 55, right top) returned nothing on the first pass and
  succeeded on a retry, so no job is missing from this evaluation.
- Page 65 had already been trialled on its own; the full run reproduced
  that trial (18 entries against 16 before and 19 in the index).
- Each crop answer was merged into `{"page": N, "entries": [...]}` in
  reading order. A crop may mark the tail of an entry as `[continuation]`;
  that text is attached to the preceding entry and is never counted as a
  headword. A headword repeated exactly at a crop seam is deduplicated only
  when the raw texts overlap, so real homonyms (din, dōni) survive.
- Every entry carries `source.crop` (and `source.merged_crops` when two
  crops saw it), so each merged entry traces back to a crop output.
- Pages were compared with the current extraction and the printed index
  (row count, distinct headwords, index coverage). Index matching splits
  comma-packed fields, expands optional parenthetical affixes, and strips
  diacritics, because the two extractions spell the same word differently.
- Score = matched index rows - |entries - index rows| - 0.5 per lumped or
  truncated headword (capped at 3). A page is improved/worse only when the
  score moves by more than 1.5; otherwise it is same.

## Results

| page | old | new | index | old idx | new idx | verdict | notes |
|---:|---:|---:|---:|---:|---:|---|---|
| 26 | 25 | 16 | 17 | 15 | 7 | worse | score 7.0->3.0 (index 15->7, count 25->16 vs 17); 8 truncated headwords |
| 48 | 26 | 24 | 26 | 14 | 12 | worse | score 14.0->9.5 (index 14->12, count 26->24 vs 26); 1 lumped headword |
| 55 | 27 | 21 | 20 | 16 | 16 | improved | score 9.0->15.0 (index 16->16, count 27->21 vs 20) |
| 65 | 16 | 18 | 19 | 16 | 16 | improved | score 13.0->15.0 (index 16->16, count 16->18 vs 19) |
| 74 | 28 | 23 | 29 | 27 | 20 | worse | score 26.0->14.0 (index 27->20, count 28->23 vs 29) |
| 98 | 17 | 15 | 19 | 17 | 9 | worse | score 15.0->2.0 (index 17->9, count 17->15 vs 19); 8 truncated headwords; 3 lumped headwords |
| 107 | 28 | 18 | 17 | 15 | 15 | improved | score 4.0->14.0 (index 15->15, count 28->18 vs 17) |
| 108 | 22 | 20 | 24 | 20 | 19 | worse | score 18.0->14.0 (index 20->19, count 22->20 vs 24); 2 lumped headwords |
| 110 | 19 | 16 | 20 | 17 | 17 | worse | score 16.0->12.0 (index 17->17, count 19->16 vs 20); 2 lumped headwords |
| 118 | 24 | 24 | 26 | 21 | 21 | same | score 19.0->18.0 (index 21->21, count 24->24 vs 26); 2 lumped headwords |
| 120 | 25 | 23 | 25 | 21 | 19 | worse | score 21.0->16.5 (index 21->19, count 25->23 vs 25); 1 lumped headword |
| 142 | 21 | 21 | 23 | 20 | 20 | same | score 18.0->18.0 (index 20->20, count 21->21 vs 23) |
| 143 | 29 | 28 | 28 | 19 | 17 | worse | score 18.0->16.0 (index 19->17, count 29->28 vs 28); 2 lumped headwords |
| 146 | 30 | 29 | 32 | 25 | 16 | worse | score 23.0->10.0 (index 25->16, count 30->29 vs 32); 12 truncated headwords; 1 lumped headword |
| 148 | 23 | 20 | 23 | 21 | 13 | worse | score 21.0->7.0 (index 21->13, count 23->20 vs 23); 7 truncated headwords |
| 162 | 15 | 21 | 19 | 15 | 10 | worse | score 11.0->5.0 (index 15->10, count 15->21 vs 19); 5 truncated headwords; 2 lumped headwords |
| 168 | 23 | 20 | 26 | 23 | 21 | worse | score 20.0->14.0 (index 23->21, count 23->20 vs 26); 2 lumped headwords |
| 174 | 22 | 21 | 25 | 23 | 16 | worse | score 20.0->9.0 (index 23->16, count 22->21 vs 25); 5 truncated headwords; 2 lumped headwords |

Totals: 420 old entries, 378 new entries,
418 printed-index rows across the 18 pages.
Index rows matched: 345 before, 284 after.
Headwords with no counterpart in the old extraction: 95;
old headwords missing from the new one: 139.

## Per-page findings

- **page 26 (worse)**: score 7.0->3.0 (index 15->7, count 25->16 vs 17); 8 truncated headwords.
  Merge: page_026_right_top: continuation pseudo-entry attached.
  Truncated headwords: č̣ača | da | da | du | da | d | da | dē.
- **page 48 (worse)**: score 14.0->9.5 (index 14->12, count 26->24 vs 26); 1 lumped headword.
  Merge: page_048_left_bottom: continuation pseudo-entry attached.
  Lumped headwords: bädäwi, bädwi.
- **page 55 (improved)**: score 9.0->15.0 (index 16->16, count 27->21 vs 20).
  Merge: page_055_left_bottom: continuation pseudo-entry attached.
- **page 65 (improved)**: score 13.0->15.0 (index 16->16, count 16->18 vs 19).
  Merge: page_065_right_top: continuation pseudo-entry attached; page_065_right_top: continuation pseudo-entry attached.
- **page 74 (worse)**: score 26.0->14.0 (index 27->20, count 28->23 vs 29).
  Merge: page_074_left_top: continuation pseudo-entry attached.
- **page 98 (worse)**: score 15.0->2.0 (index 17->9, count 17->15 vs 19); 8 truncated headwords; 3 lumped headwords.
  Merge: page_098_right_top: continuation pseudo-entry attached.
  Lumped headwords: kaʾaba, kāba, kēba | koʾot, kōt | kāba, kēba.
  Truncated headwords: abälla | äbändärän | abir | ibri | ubbayya | ič bāya | äddi | ūd.
- **page 107 (improved)**: score 4.0->14.0 (index 15->15, count 28->18 vs 17).
- **page 108 (worse)**: score 18.0->14.0 (index 20->19, count 22->20 vs 24); 2 lumped headwords.
  Lumped headwords: lāxa, lēxa, laʾaxa | lēli, läyli.
- **page 110 (worse)**: score 16.0->12.0 (index 17->17, count 19->16 vs 20); 2 lumped headwords.
  Lumped headwords: lāzəm, lāzim | mäʾaltu, mältu.
- **page 118 (same)**: score 19.0->18.0 (index 21->21, count 24->24 vs 26); 2 lumped headwords.
  Lumped headwords: märäbräba, märbäräba | murād, murāda.
- **page 120 (worse)**: score 21.0->16.5 (index 21->19, count 25->23 vs 25); 1 lumped headword.
  Lumped headwords: mäsēna, mäsina.
- **page 142 (same)**: score 18.0->18.0 (index 20->20, count 21->21 vs 23).
  Merge: page_142_left_bottom: continuation pseudo-entry attached.
- **page 143 (worse)**: score 18.0->16.0 (index 19->17, count 29->28 vs 28); 2 lumped headwords.
  Lumped headwords: rätta, räʾta | rätāsa, rätäsa.
- **page 146 (worse)**: score 23.0->10.0 (index 25->16, count 30->29 vs 32); 12 truncated headwords; 1 lumped headword.
  Lumped headwords: ahhār, sāhir.
  Truncated headwords: agara | ägäri | ägäri | ügiya | īga | aĝĝā | iĝāĝa | āhib | āḥna | ēḥaqa | ahhāra | ēḥaṭa.
- **page 148 (worse)**: score 21.0->7.0 (index 21->13, count 23->20 vs 23); 7 truncated headwords.
  Merge: page_148_left_top: continuation pseudo-entry attached; page_148_right_top: continuation pseudo-entry attached.
  Truncated headwords: mbūsa | māk | māna | minto | mär | mäta | mäwi.
- **page 162 (worse)**: score 11.0->5.0 (index 15->10, count 15->21 vs 19); 5 truncated headwords; 2 lumped headwords.
  Merge: page_162_right_top: continuation pseudo-entry attached.
  Lumped headwords: ṭāma, ṭēma | ṭāna, ṭēna.
  Truncated headwords: māda | mur | māsa | mṭum | n.
- **page 168 (worse)**: score 20.0->14.0 (index 23->21, count 23->20 vs 26); 2 lumped headwords.
  Lumped headwords: waläldo, waländo | walän, walänin.
- **page 174 (worse)**: score 20.0->9.0 (index 23->16, count 22->21 vs 25); 5 truncated headwords; 2 lumped headwords.
  Merge: page_174_left_bottom: continuation pseudo-entry attached; page_174_right_top: continuation pseudo-entry attached.
  Lumped headwords: zalta, zältā-m | -zom, -zozom.
  Truncated headwords: ämbil | ämän | änna | ina | ənāb.

## Recommendation

- Adopt: 55, 65, 107.
- Leave alone: 26, 48, 74, 98, 108, 110, 118, 120, 142, 143, 146, 148, 162, 168, 174.
- Rerun or discard: none.

Adoption means replacing a page extraction with the merged crop version.
Most pages should not be adopted. On 13 pages the crops lose real headwords
at the top/bottom seam (truncated headwords such as `nbib` for `ṭimbib`, or
`da` for `ada`) or pack several headwords into one entry (`kāba, kēba`), so a
count closer to the index is not necessarily a cleaner page. Across the 18
pages index-matched rows fall from 345 to 284 and
139 old headwords have no counterpart, against 95 newly seen.

The three pages worth adopting are:
- page 55: 27 -> 21 entries against 20 index rows, coverage held at 16.
- page 65: 16 -> 18 entries against 19 index rows, recovering the second
  `din` and `dōni`, which the printed index lists as homonyms.
- page 107: 28 -> 18 entries against 17 index rows, dropping repeated
  `läglāg bāya-` runs while keeping the same 15 index matches.

Pages 118 and 142 are neutral (same score); the rest are worse. If more
coverage is wanted, the productive fix is to make the crop boundary carry
context (overlapping crops) rather than adopting these outputs.

