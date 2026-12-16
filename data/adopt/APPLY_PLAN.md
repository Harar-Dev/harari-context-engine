# Apply plan - night corrections adoption bundle

This plan applies one reviewed bundle to the harari project. Nothing in the
bundle has been applied yet: the bundle was built and simulated against
read-only copies.

```
BUNDLE=/home/hash/.local/share/opencode/worktree/c6f6ae/adopt/data/adopt
HARARI=/home/hash/projects/harari
ENGINE=$HARARI/dictionary-engine
```

The harari project has two git repositories: the outer `$HARARI` and the
nested `$ENGINE`. Roll both back separately.

## Expected result

From `$BUNDLE/results/adoption_bundle.json` (`python3 $BUNDLE/simulate.py`):

| correction class | before | after | note |
| --- | --- | --- | --- |
| page 55 entries | 27 | 26 | index lists 20; 5 review; 8 old-only dropped |
| page 65 entries | 16 | 20 | index lists 19; 2 review; 1 old-only dropped |
| page 107 entries | 28 | 20 | index lists 17; 3 review; 11 old-only dropped |
| page index-matched headwords (55/65/107) | 15/14/14 | 16/15/15 | distinct normalized headwords |
| dataset headword forms | 19,264 | 19,272 lookup forms | 12 aliases, 17 expanded forms, 8 new |
| printed-index coverage | 2,917 / 3,141 (0.928685) | 2,920 / 3,141 (0.929640) | +3 forms: `guh`, `sabaha`, `taqlaqala` |
| unique parallel-pair keys | 59,431 | 59,145 | 286 dropped, all found |
| reviewed pairs | 302 | 16 | 286 drop, 16 keep |
| source positions removed | - | 572 | 4 seed files |

The page counts are unions of the two reads, so they stay above the printed
index on purpose. The index is used to keep or flag, never to delete an entry
that both reads attest. `review` entries have no printed-index support and are
listed in each page file under `entries[].adoption.status`.

## 0. Preconditions and base commit

The outer repo already has local changes (33 modified, 29 untracked at the
time of writing). Do not mix them with this adoption.

```sh
cd $HARARI
git status --short
git stash push -u -m "pre-adopt WIP"
git checkout -b adopt/night-corrections
git rev-parse HEAD > /tmp/harari-base.txt
cd $ENGINE
git status --short          # must be clean
git rev-parse HEAD > /tmp/engine-base.txt
```

Expected: after the stash, both `git status --short` outputs are empty; two
base SHAs are recorded.

## 1. Replace pages 55, 65 and 107

`$BUNDLE/pages/page_NNN.json` is a reconciled page. Only its `entries` are
applied; `dropped`, `summary`, `index_rows` and the per-entry review fields are
bundle metadata and are stripped before writing.

The current page files are byte-identical in both locations, so both are
written:

```sh
PYTHONPATH=$BUNDLE python3 - <<'PY'
import json
from pathlib import Path
B = Path('/home/hash/.local/share/opencode/worktree/c6f6ae/adopt/data/adopt/pages')
H = Path('/home/hash/projects/harari')
for n in (55, 65, 107):
    doc = json.loads((B / f'page_{n:03d}.json').read_text(encoding='utf-8'))
    for entry in doc['entries']:
        for key in ('origin', 'adoption', 'reconciliation'):
            entry.pop(key, None)
    for key in ('summary', 'dropped', 'index_rows', 'reconciled_from'):
        doc.pop(key, None)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + '\n'
    for target in (H / 'extracted' / 'dictionary' / f'page_{n:03d}.json',
                   H / 'dictionary-engine' / 'data' / 'raw' / 'pages' / f'page_{n:03d}.json'):
        target.write_text(text, encoding='utf-8')
    print(n, len(doc['entries']))
PY
```

Expected output: `55 26`, `65 20`, `107 20`.

Verify entry counts and index matches:

```sh
PYTHONPATH=$BUNDLE python3 - <<'PY'
import json
from pathlib import Path
import adoptlib as lib
index = lib.load_index()
for n in (55, 65, 107):
    doc = json.loads(Path(f'/home/hash/projects/harari/extracted/dictionary/page_{n:03d}.json').read_text())
    rows = index[n]
    matched = {lib.normalize(e['headword']) for e in doc['entries']
               if lib.matching_index_rows(e.get('headword'), rows)}
    print(n, 'entries', len(doc['entries']), 'index', len(rows), 'matched', len(matched))
PY
```

Expected:

```
55 entries 26 index 20 matched 16
65 entries 20 index 19 matched 15
107 entries 20 index 17 matched 15
```

Verify the two copies are identical:

```sh
for n in 055 065 107; do
  cmp $HARARI/extracted/dictionary/page_$n.json \
      $ENGINE/data/raw/pages/page_$n.json && echo "$n identical"
done
```

## 2. Add the 12 headword aliases

`$BUNDLE/aliases.json` has 12 records `{entry_id, alias, evidence}`. All 12
target ids exist in the current dataset. Aliases go into a new
`by_alias_normalized` index instead of overwriting `by_headword_normalized`,
because 6 expanded alias forms are already the headword of a different entry:

| alias form | existing headword owner | alias target |
| --- | --- | --- |
| `daraqa` | `har:daraqa-c85645` | `har:addaraqa` |
| `macca` | `har:ta-macca` | `har:meca` |
| `malata` | `har:ta-malata` | `har:amalata` |
| `aqatara` | `har:aqatara` | `har:qatara` |
| `qatara` | `har:qatara-865408` | `har:qatara` |
| `saraara` | `har:as-saraara` | `har:sarara` |

Run after the dataset rebuild in step 4 (the build rewrites the processed
files). Patch both `dataset.json` and `dataset.slim.json`:

```sh
cd $ENGINE
PYTHONPATH=$BUNDLE python3 - <<'PY'
import json
from pathlib import Path
import adoptlib as lib
B = Path('/home/hash/.local/share/opencode/worktree/c6f6ae/adopt/data/adopt')
aliases = json.loads((B / 'aliases.json').read_text(encoding='utf-8'))
for name in ('dataset.json', 'dataset.slim.json'):
    path = Path('data/processed') / name
    ds = json.loads(path.read_text(encoding='utf-8'))
    by_id = {e['id']: e for e in ds['entries']}
    by_hw = ds['indexes'].setdefault('by_headword_normalized', {})
    by_alias = ds['indexes'].setdefault('by_alias_normalized', {})
    added = collisions = 0
    for rec in aliases:
        entry = by_id[rec['entry_id']]
        entry.setdefault('aliases', [])
        if rec['alias'] not in entry['aliases']:
            entry['aliases'].append(rec['alias'])
            added += 1
        for form in sorted(lib.headword_forms(rec['alias'])):
            if by_hw.get(form) and by_hw[form] != rec['entry_id']:
                collisions += 1
            targets = by_alias.setdefault(form, [])
            if rec['entry_id'] not in targets:
                targets.append(rec['entry_id'])
    path.write_text(json.dumps(ds, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(name, 'alias records added', added, 'by_alias keys', len(by_alias),
          'collisions seen', collisions)
PY
```

Expected: `alias records added 12`, `by_alias keys 17`, `collisions seen 6`.

Verify:

```sh
cd $ENGINE
python3 scripts/validate.py
PYTHONPATH=$BUNDLE python3 - <<'PY'
import json
from pathlib import Path
import adoptlib as lib
ds = json.loads(Path('data/processed/dataset.slim.json').read_text())
by_id = {e['id']: e for e in ds['entries']}
aliases = json.loads(Path('/home/hash/.local/share/opencode/worktree/c6f6ae/adopt/data/adopt/aliases.json').read_text())
print('entries with aliases', sum(1 for e in ds['entries'] if e.get('aliases')))
print('alias targets resolvable', sum(1 for a in aliases if a['entry_id'] in by_id), '/', len(aliases))
print('by_alias keys', len(ds['indexes'].get('by_alias_normalized', {})))
PY
```

Expected: validation passes; `entries with aliases 12`; `alias targets
resolvable 12 / 12`; `by_alias keys 17`.

## 3. Drop the 286 parallel pairs

`$BUNDLE/pair_drops.jsonl` has 286 deduped keys `{type, harariText,
sourceRef}`. Delete the exact reviewed positions, not every row sharing a key:
`results/pairs_review.json` records 572 positions (each pair can appear in
more than one seed file), and the script below checks the row at each position
before deleting it.

Current line counts: `parallels.jsonl` 28,612; `parallels_trilingual.jsonl`
18,561; `parallels_stemmer.jsonl` 3,412; `parallels_glosbe.jsonl` 2,017.

```sh
cd $HARARI
python3 - <<'PY'
import json
from collections import defaultdict
from pathlib import Path
seeds = Path('external_sources/seeds')
review = json.loads(Path('/home/hash/.local/share/opencode/worktree/c6f6ae/adopt/results/pairs_review.json').read_text())
positions = defaultdict(set)
expected = {}
for pair in review['pairs']:
    if pair.get('verdict') != 'drop':
        continue
    rec = pair['record']
    key = (rec.get('type'), rec.get('harariText'), rec.get('sourceRef'))
    for pos in pair.get('positions', []):
        positions[pos['file']].add(pos['line'])
        expected[(pos['file'], pos['line'])] = key
for name, lines in sorted(positions.items()):
    path = seeds / name
    rows = path.read_text(encoding='utf-8').splitlines()
    for line_no in sorted(lines, reverse=True):
        row = json.loads(rows[line_no - 1])
        got = (row.get('type'), row.get('harariText'), row.get('sourceRef'))
        assert got == expected[(name, line_no)], (name, line_no, got, expected[(name, line_no)])
        del rows[line_no - 1]
    path.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    print(name, 'removed', len(lines), 'left', len(rows))
PY
```

Expected:

```
parallels.jsonl removed 286 left 28326
parallels_glosbe.jsonl removed 2 left 2015
parallels_stemmer.jsonl removed 30 left 3382
parallels_trilingual.jsonl removed 254 left 18307
```

Verify the positions are gone and the 16 keep pairs are untouched:

```sh
wc -l $HARARI/external_sources/seeds/parallels{,_trilingual,_stemmer,_glosbe}.jsonl
```

Expected total 52,030 lines (was 52,602).

Do not rerun `make_parallels.py` without teaching it the drop list, or the
dropped rows come back from the source corpora. Rebuild the consumers of the
seeds instead:

```sh
cd $HARARI
python3 external_sources/split_parallels.py
python3 external_sources/build_attested.py
```

## 4. Rebuild and validate the dictionary dataset

```sh
cd $ENGINE
python3 scripts/build.py
python3 scripts/validate.py
```

Expected: the build succeeds and validation passes. The merged dataset entry
count is not fixed by this bundle (the engine merges duplicates), so judge the
page step by the page counts in step 1 and by spot-checking the adopted
headwords:

```sh
cd $ENGINE
python3 - <<'PY'
import json
ds = json.load(open('data/processed/dataset.slim.json'))
forms = {e.get('headword_normalized') for e in ds['entries']}
for hw in ('dini', 'doni', 'ligi', 'birrat', 'busul hurdi'):
    print(hw, hw in forms)
PY
```

Then re-run the alias patch from step 2 (the rebuild overwrote its output).

## Rollback

Outer repository:

```sh
cd $HARARI
git checkout -- extracted/dictionary external_sources/seeds
git checkout -- .
git switch main
git stash pop            # restores the pre-adopt WIP
```

Nested engine repository:

```sh
cd $ENGINE
git reset --hard $(cat /tmp/engine-base.txt)
```

If the branch was already committed, use `git reset --hard $(cat /tmp/harari-base.txt)`
instead of the checkout lines. The stash is only touched by the last two
commands, so the WIP is never lost.

## Review queue carried by the bundle

These are intentionally kept and flagged, not silently resolved:

- 10 entries with no printed-index support: page 55 (5), page 65 (2), page 107
  (3). They are `review` in `entries[].adoption.status`.
- 8 near-duplicate groups (17 entries) where old and new spell one lexeme
  differently; `entries[].adoption.possible_duplicate_of` lists the partner
  indexes. The union rule keeps both.
- 6 alias forms that collide with another entry's headword (table in step 2).
  They are added to `by_alias_normalized`, never to `by_headword_normalized`.
- 20 old-only entries without index support were not adopted; they are listed
  under `dropped` in each page file with their senses, so nothing is lost
  silently.
