You are given the complete Harari digital dictionary - every entry from every source (Leslau 1963, Glosbe, Harari-Amharic dictionary, Ritma Academy trilingual dictionary, Gey Sinan dictionary, corpus-attested entries), one line per entry:

H: headword (Latin transliteration)  G: Ge'ez script  A: Arabic script  P: part of speech  D: definitions/glosses  S: source

Take a birds-eye view of the WHOLE corpus (you can see all of it at once) and return ONLY compact JSON with this shape:

{
 "cross_script_conflicts": [{"forms": ["latin", "geez", "arabic"], "problem": "what disagrees"}],
 "duplicate_or_split_entries": [{"canonical": "...", "variants": ["..."], "sources": ["..."], "verdict": "duplicate | different sense | homograph"}],
 "morphology": {
   "gender": {"rule": "...", "examples": ["masc -> fem ..."]},
   "plural": {"rules": ["..."], "examples": ["..."]},
   "honorific_register": {"examples": ["form used for elders / respect ..."]},
   "tense_aspect": {"forms": ["perfect / imperfect / jussive ..."], "examples": ["..."]}
 },
 "data_quality": {"geez_coverage": "...", "worst_sources": ["..."], "recommended_fixes": ["..."]}
}

Rules:
- Every claim must be evidenced by entries you actually saw; no invented words.
- Cap every list at 25 items.
- No commentary outside the JSON.
