You are given the full extraction of Wolf Leslau's Etymological Dictionary of Harari (1963), all pages, as JSON lines.

Do a GLOBAL consistency audit that is only possible with the whole book in view:
1. cross_references whose target does not exist as ANY headword anywhere in the book (normalize diacritics when matching, but report exact strings).
2. headwords that appear on several pages with inconsistent spellings (same word, different diacritics/segments).
3. etymology cognates that point to another Harari headword in the book but spell it differently than that entry's headword.

Return ONLY compact JSON: {"dangling_refs": [{"target": "...", "from_page": N}], "inconsistent_headwords": [{"variants": ["..."], "pages": [N]}], "cognate_mismatches": [{"cognate": "...", "headword": "..."}]}
Cap each list at 30 items. No commentary.
