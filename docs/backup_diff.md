# Backup diff: `backup_before_missing`

## What the backups are

`/home/hash/projects/harari/backup_before_missing/` holds 89 page JSONs
(`page_025.json` ... `page_175.json`) in the same `{"entries": [...]}` shape as
`extracted/dictionary/`.  They are not mentioned in `HANDOFF` or `NIGHT_LOG`,
and in the harari repo they are a mix of modified tracked files and untracked
files (`git status` shows 31 modified backups and 27 untracked ones).

Their size already says which direction they point: every backup has the same
or fewer entries than its current page (for example page 26: 23 backup vs 25
current; page 119: 11 vs 28; page 171: 25 vs 33).  Comparing the working-tree
backups with `HEAD` shows that some of them were rewritten after they were
first saved (page 26 was 20 entries at `HEAD`, 23 now), so they are not
guaranteed pristine "before" snapshots.  The entry-level diff below does not
depend on that history.

## What the diff shows

Run with `python3 -m harari_ctx.backup_diff`; the artifact is
`results/backup_diff.json`.  Entries are matched as a multiset on
`(normalize(headword), normalize(sense text))`, so duplicates and homonyms are
handled one occurrence at a time.

| measure | count |
| --- | --- |
| backup pages | 89 |
| entries in backups | 1953 |
| entries in current pages | 2108 |
| `in_both` | 1953 |
| `in_backup_only` | 0 |
| `in_current_only` | 155 |

For the 1953 backup entries, their stand in `dataset.slim.json` is:

| dataset status for backup entries | count |
| --- | --- |
| exact entry (same or another page) | 1776 |
| headword present, sense text differs | 165 |
| headword absent | 12 |

Across all 2108 records (backup plus current-only), the raw dataset lookup is
1830 on the same page, 60 on another page, 201 with the headword only and 17
absent.  The class split in the summary is `in_both_and_dataset` 1776,
`in_both_headword_in_dataset` 165, `in_both_not_in_dataset` 12, plus
`in_current_only_and_dataset` 114, `in_current_only_headword_in_dataset` 36
and `in_current_only_not_in_dataset` 5.

### Entries only in backups

There are none.  Every backup entry still exists in its current page, so the
backups are strict subsets of the current extractions.  The premise that the
page 26 backup has more entries than the page does not hold against the
current files: it has 23 against 25.

### Entries only in the current page

155 occurrences were added after the backup was taken.  The largest gaps are
page 119 (17), page 171 (8), page 67 (5), page 73 (5) and page 79 (4).  This is
consistent with the backups being older snapshots taken before entries were
recovered, not newer files that hid entries.

### Backup entries whose headword is absent from the dataset

These 12 are in both the backup and the current page, but the exact
normalized headword never appears in the dataset:

- page 67: `(ad)däräqa` ("force")
- page 75: `(ta)gəba` ("sit"), `gəbära` ("give an amount of money or cloth to the bride at the conclusion of the engagement")
- page 85: `ġuḥ` ("deep red';")
- page 101: `kāngi` ("an s-shaped hook of iron")
- page 111: `mäčča` ("wash clothes", "sell (in slang)")
- page 115: `(a)mälaṭa` ("escape")
- page 132: `(tä)qlāqäla` ("be mixed together, be intermingled")
- page 139: `(a)qāṭära` ("line up in a circle")
- page 144: `sābaḥa` ("be fat (animal), be fertile’;")
- page 150: `säraära` ("mount (male on female)")
- page 170: `wəy` ("hot")

Several are parenthesized variants (`(ad)däräqa`, `(ta)gəba`), so the word may
exist in the dataset under the unprefixed spelling; this report only claims
that the exact normalized headword is absent.  The other 165 entries with
`headword_in_dataset` do have their word in the dataset, but with different
sense text.

## Recommendation

No recovery is warranted from these backups.  There is no backup-only entry,
so there is nothing the backups can restore that the current pages do not
already have.  They can be kept as an audit trail or discarded; they should
not be treated as a source of lost entries.

The dataset gaps are a separate question and are not caused by the backups:
12 backup/current entries have no matching headword in the dataset and 165
more have a different sense text.  If those matter, reconcile them against
`dataset.slim.json` directly (the parenthesized variants first), not by
replaying the backups.
