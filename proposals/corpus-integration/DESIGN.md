# Integrating the Harari Context Engine lexicon into corpus.harar.dev

Status: **proposal, not applied**. No database writes, no changes to
`/home/hash/projects/harar-corpus`. Every claim about the platform below comes
from reading its source in this session; file paths are cited inline.

Inputs read:

| Source | What it gave |
| --- | --- |
| `harar-corpus/prisma/schema.prisma` | existing models, id types, naming conventions |
| `harar-corpus/src/app/api/**` | endpoint conventions (lookup, contributions, review, suggestions, export) |
| `harar-corpus/src/lib/corpus/**` | zod schemas, rate limiting, points, export helpers |
| `harar-corpus/prisma/migrations/**` | migration style and enum evolution |
| `harar-corpus/docs/provenance.md` | provenance/verification model |
| `harar-corpus/seeds/import.js`, `seeds/lexicon/*` | how bulk material is seeded today |
| `exports/lexicon.jsonl` (19,131 records) | the reference data |
| `docs/lexicon_schema.md`, `docs/exports.md` | field contracts |
| `data/derived/dataset_v2.json`, `results/pos_normalization.json` | POS vocabulary and counts |
| `results/script_conflict_adjudication.json` | **absent in this checkout**; not used |

---

## 1. Decision summary

| Question | Decision | Why |
| --- | --- | --- |
| New tables or reuse `Contribution`? | **New** `Lexeme`, `LexemeSense`, `LexemeForm` (+ link/review/batch tables) | `Contribution` is a community submission with one text and one translation (`schema.prisma:127-163`); a lexeme has many senses and many script forms and is reference data, not a submission. |
| How do contributions relate to lexemes? | `LexemeLink` join table, never a rewrite of the contribution | The platform's rule is "nothing is ever deleted" (`docs/provenance.md`); a link is additive and reviewable. |
| Where do flags live? | `LexemeReviewTask`, a dedicated queue | `ContributionSuggestion` is tied to one contribution and one field (`schema.prisma:208-224`); a POS/script flag is about a lexeme, and a link flag is about two rows. |
| Import path | `import_lexicon.py`, DB-free by default | The platform's own seed import is an explicit operator step (`seeds/import.js`); a reference import should be the same. |
| Points for reviews | Reuse `PointReason.REVIEW_GIVEN`, add `PointEvent.lexemeReviewTaskId` | The ledger is the single source of truth for score (`schema.prisma:188-203`, `points.ts`). |

Real dry-run counts from `exports/lexicon.jsonl`:

```
lexemes               19131
senses                23350
forms_attested        36860
forms_derived         9884
tasks_pos_conflict    145
tasks_script_conflict 1288
```

---

## 2. Data model

### 2.1 Why not `Contribution`

`Contribution` is one row with `harariText`, at most one `translation`, one
`languagePair`, and a `type` enum (`WORD`, `PHRASE`, `SENTENCE`, `PARALLEL`,
`DOCUMENT`) (`schema.prisma:67-73,127-163`). A lexicon record is a different
shape: one headword key with up to 20 senses, up to 5 headword spellings, and
forms in three scripts (measured from `exports/lexicon.jsonl`). Folding that
into `Contribution` would either lose the senses/scripts or make every
contribution a document.

Keeping them separate also preserves the existing review economics: a
`Contribution` still earns points and needs three approvals
(`APPROVALS_REQUIRED = 3`, `src/lib/corpus/points.ts`), while a lexeme is
curated reference data whose flags have their own queue.

### 2.2 Table map

Export field -> table (full column list is in `schema.patch.prisma`):

| Export (`docs/exports.md`) | Table | Notes |
| --- | --- | --- |
| `id` (normalized headword) | `lexemes.id` | Natural key, not a cuid. Stable across imports and the value lookup normalizes to (`harari_ctx/normalize.py`). |
| `headword`, `headword_elected`, `headwords`, `entry_count`, `sources` | `lexemes` | `headwords`/`sources` are Postgres `TEXT[]`. |
| `pos`, `pos_status`, `script_conflict` | `lexemes` (`LexemePosStatus`) | `single/resolved/flagged/none` -> `SINGLE/RESOLVED/FLAGGED/NONE`. |
| `concordance`, `lemma_children` | `lexemes` (`JSONB`) | Kept as JSON because they are display/provenance payloads, not query keys; `lexeme_forms` covers lookup. |
| `senses[]` | `lexeme_senses` | `(lexeme_id, sense_id)` unique; `variants` and `adjudication` are JSONB. |
| `scripts.<script>[]` | `lexeme_forms` | `script` enum, `status` `ATTESTED`/`DERIVED`; derived fields nullable so the two shapes never mix, as required by `docs/exports.md`. |
| file hash, path, record count | `lexeme_import_batches` | Batch id is `lexicon-<sha16>`, so the same file cannot be imported twice by accident. |
| contribution <-> lexeme | `lexeme_links` | `(contribution_id, lexeme_id)` unique; optional sense FK. |
| POS/script/link flags | `lexeme_review_tasks` | `fingerprint` unique; payload is the reviewer evidence. |

Id conventions follow the platform: `Contribution` and friends use
`String @id @default(cuid())` (`schema.prisma:128,169,191,209,228`) while the
`users` table is uuid. Lexeme ids are the export's stable key instead; all
surrogate ids are cuid. Tables and columns are snake_case via `@@map`/`@map`,
matching every existing model.

### 2.3 There is already a lexicon seed in the corpus repo

`harar-corpus/seeds/lexicon/lexicon.jsonl` has **23,293** clusters built from
31,387 input entries (`seeds/lexicon/report.json`), while this repo's export has
**19,131** unified lexemes from 31,756 entries (`docs/lexicon_schema.md`). A
`grep` over `src/`, `prisma/` and `docs/` found no code referencing that seed
lexicon, so it is currently a file, not a model.

This proposal imports the 19,131-record export, not the 23,293-cluster seed.
Reconciling them is an open question (section 7): they were built by different
stages, and importing both would create two competing reference layers.

### 2.4 Schema diff

`schema.patch.prisma` is a unified diff against
`harar-corpus/prisma/schema.prisma`. It adds:

- 6 enums: `LexemePosStatus`, `LexemeScript`, `LexemeFormStatus`,
  `LexemeLinkStatus`, `LexemeReviewKind`, `LexemeReviewStatus`
- 6 models: `LexemeImportBatch`, `Lexeme`, `LexemeSense`, `LexemeForm`,
  `LexemeLink`, `LexemeReviewTask`
- back-relations on `User`, `Contribution`, `PointEvent`
- `PointEvent.lexemeReviewTaskId` (nullable FK) so review points stay auditable

The patched schema was validated with the platform's own Prisma 6.19.3
(`prisma validate`): valid.

---

## 3. Review queue

### 3.1 What goes in it

| Kind | Source | Count in this export | Priority |
| --- | --- | --- | --- |
| `SCRIPT_CONFLICT` | `script_conflict: true` | 1,288 | 20 |
| `POS_CONFLICT` | `pos_status == "flagged"` | 145 | 10 |
| `LOW_CONFIDENCE_LINK` | linking endpoint, `confidence <= 0.8` | grows with use | 30 |

`pos_status: "none"` is **not** queued: 3,743 lexemes have no POS tag at all
(mapped to `NONE`), which is missing data, not disagreement. Only `flagged`
means the sources disagreed and no majority existed (`dataset_v2.json.rules.pos`,
`docs/exports.md`).

Note the export's `script_conflict` flag (1,288) is the upstream boolean, while
`dataset_v2.json.stats.script_conflicts` reports 2,397 conflicted forms. The
task payload therefore carries every form per script, not just a boolean.

### 3.2 What a reviewer sees

Every task has `reason` plus `payload`:

- **`POS_CONFLICT`**: headword, current `pos` (often null), all sense glosses,
  source labels. The reviewer picks one POS or leaves it unresolved. The export
  does not carry `pos_candidates`; `dataset_v2.json` does. Enriching the payload
  from that file is a possible follow-up (open question 4).
- **`SCRIPT_CONFLICT`**: for each script, every form with `status`, attestation
  `count` and `elected`, plus the lexeme's sources. The reviewer elects one form
  per script or records that several are genuinely distinct words.
- **`LOW_CONFIDENCE_LINK`**: the contribution (`harariText`, `translation`,
  `sourceRef`, author) next to the candidate lexeme (headword, script forms,
  senses) and the matcher's `confidence`/`method`. Actions: confirm, reject, or
  re-link to a different lexeme.

### 3.3 Workflow and points

`OPEN -> IN_REVIEW -> RESOLVED | REJECTED`, with `resolution` JSON and
`resolvedByUserId`/`resolvedAt`. Resolving applies the decision in one
transaction:

- POS: update `lexemes.pos` / `pos_status = RESOLVED`
- script: set `lexeme_forms.elected`
- link: update `lexeme_links.status` to `CONFIRMED` / `REJECTED`

The reviewer earns the existing `REVIEW_GIVEN` (5 points,
`src/lib/corpus/points.ts`) recorded as a `PointEvent` with
`reason = REVIEW_GIVEN` and the new `lexemeReviewTaskId`, mirroring how the
contribution review route writes its event inside the transaction
(`src/app/api/contributions/[id]/review/route.ts:178`).

Concurrency follows the same pattern as the existing review endpoints: an
advisory lock on the task id before reading its status
(`contributions/[id]/review/route.ts:79`,
`suggestions/[id]/review/route.ts:43`).

---

## 4. API surface

Conventions copied from the platform:

- Public reads use `checkRateLimit(clientIp(...))`, `force-dynamic`, and
  `X-RateLimit-*` headers (`src/app/api/lookup/route.ts:9-24,80-82`).
- Query strings are validated by a zod schema in `src/lib/corpus/*` and return
  `400 {error, details}` on failure (`src/lib/corpus/lookup.ts`,
  `src/app/api/lookup/route.ts:36-43`).
- Writes call `auth()` first and return `401 {error:"Unauthorized"}`
  (`src/app/api/contributions/route.ts:67-70`).
- Review writes return domain errors as `{error}` with 403/404/409
  (`contributions/[id]/review/route.ts`).
- Lists return `{count, limit, results}` (lookup) or `{count, total, results}`
  (suggestions, `src/app/api/suggestions/route.ts`).

### 4.1 `GET /api/lexemes`

Lookup over the reference layer. Rate limit 600/hour, same as `/api/lookup`.

```
GET /api/lexemes?q=ko'ot&mode=exact|prefix&script=latin|geez|arabic&limit=20
```

`q` is normalized in TypeScript exactly like `harari_ctx.normalize` (NFD,
strip combining marks, drop the `_EXTRA` modifier letters, parentheses to
spaces, collapse whitespace, casefold; `harari_ctx/normalize.py`). Exact mode
matches `lexemes.id`, any `headwords[]`, or any `lexeme_forms.form`. Prefix mode
matches the start of those values. `script` narrows form matches.

```json
{
  "query": "ko'ot",
  "normalized": "ko'ot",
  "mode": "exact",
  "script": null,
  "count": 1,
  "limit": 20,
  "results": [{
    "id": "ko'ot",
    "headword": "ko'ot",
    "pos": "noun",
    "posStatus": "single",
    "scriptConflict": false,
    "senses": [{"senseId": "s1", "gloss": "..."}],
    "scripts": {"latin": [{"form": "ko'ot", "status": "ATTESTED", "elected": true}],
                 "geez": [], "arabic": []}
  }]
}
```

### 4.2 `GET /api/lexemes/[id]`

Full record: lexeme fields, every sense, every form, concordance, lemma
children, open task count, and linked contribution count. `404 {error:"Not
found"}` when absent, matching the suggestion/review 404 style.

### 4.3 Contribution links

```
GET  /api/contributions/[id]/lexeme-links     (auth: own submission or reviewer)
POST /api/contributions/[id]/lexeme-links     (auth)
```

Body:

```json
{"lexemeId": "ko'ot", "sense": "s1", "confidence": 0.93, "method": "normalized"}
```

Rules:

- the contribution must exist; the lexeme and (if given) the sense must exist
- one link per `(contributionId, lexemeId)`; re-posting updates confidence/method
- `status = SUGGESTED` by default; a reviewer confirms it
- if `confidence <= 0.8`, also create a `LOW_CONFIDENCE_LINK` task with
  fingerprint `sha256("LOW_CONFIDENCE_LINK:" + linkId)`

This is additive: it never edits `harariText` or `translation`, consistent with
the suggestion model (`src/app/api/suggestions/[id]/review/route.ts`).

### 4.4 Review queue

```
GET  /api/lexeme-reviews?status=OPEN&kind=SCRIPT_CONFLICT&limit=50   (auth)
POST /api/lexeme-reviews/[id]/review                                  (auth)
```

List response: `{count, total, results: [{id, kind, status, priority, reason,
payload, lexeme: {id, headword}, createdAt}]}`.

Review body:

```json
{"action": "RESOLVE|REJECT", "note": "...", "resolution": {"pos": "noun"}}
```

`resolution` is validated per kind (`pos` must be in the platform's canonical
POS list; `formId` must belong to the lexeme; link actions are
`CONFIRMED`/`REJECTED`). Same-transaction advisory lock, update, and point event
as section 3.3.

---

## 5. Import and operations

`import_lexicon.py` is stdlib-only, like the rest of this repo
(`requirements.txt`: "No third-party dependencies").

- Default: read, shape, print counts and samples, connect to nothing.
- `--out FILE`: write one shaped JSON object per lexeme (rows grouped), useful
  for inspection or a later loader.
- `--dsn DSN`: names the target. It still does not connect unless `--apply` is
  also passed. The live path lazily imports psycopg 3 and writes one
  transaction with upserts; review tasks use `ON CONFLICT (fingerprint) DO
  NOTHING`, so a resolved task is never reopened.
- `--batch-id`: override; by default `lexicon-<sha256[:16]>`.

Idempotency: lexeme/ sense/ form upserts plus the task fingerprint make a
re-run converge. The one honest limitation is that v1 does **not** prune child
rows that disappeared from a newer export; a changed export should be imported
into a fresh batch and the old one retired deliberately (open question 6).

---

## 6. Migration order and rollback

### Order

1. **Snapshot** the corpus database (`pg_dump -Fc`) and tag the deploy.
2. **Apply the migration** `migration.sql` (additive only: new enums/tables and
   one nullable column + index on `point_events`). It can run before the new
   code because nothing existing changes shape.
3. **Import dry run** in the app container:
   `python3 import_lexicon.py --input exports/lexicon.jsonl --samples 0`.
4. **Import for real** (opt-in): `--dsn "$DATABASE_URL" --apply`.
5. **Deploy read endpoints** `/api/lexemes*` behind the existing API.
6. **Enable linking + review queue**, then backfill links for existing
   approved contributions if desired.

The migration follows the repo's timestamped-directory style
(`prisma/migrations/20261210100000_provenance_verification/`). Unlike the
`FILTERED` enum migration (`20261209230000_filtered_status`), no existing enum
is altered, so the whole migration is one transaction.

### Rollback

- **Before any links or points**: drop the six tables and the `point_events`
  column (SQL is at the bottom of `migration.sql`). The reference data is
  re-importable from `exports/lexicon.jsonl`.
- **After links or points exist**: do not drop. `lexeme_links.lexeme_id` is
  `ON DELETE RESTRICT` precisely so a careless teardown fails instead of
  deleting community work. Export the link/review tables first, then delete in
  dependency order (`point_events.lexeme_review_task_id` is `SET NULL`, so the
  ledger survives).
- **Code rollback** is safe on its own: the old app ignores the new tables.

---

## 7. Open questions for Ash

1. **Which lexicon is canonical?** The corpus repo already carries
   `seeds/lexicon/lexicon.jsonl` (23,293 clusters). Replace it with this 19,131
   unified export, or keep both with different roles?
2. **Should reviews of lexeme flags earn points?** This design reuses
   `REVIEW_GIVEN` and adds `PointEvent.lexemeReviewTaskId`. If the ledger must
   stay untouched, reviewers get no points and the column is dropped.
3. **Who may review?** Existing contribution review has a tier gate
   (`src/lib/corpus/tiers.ts`, `VOTE_MIN_TIER`). Script conflicts may need a
   linguist role rather than a points tier.
4. **Enrich POS payloads from `dataset_v2.json`?** The export drops
   `pos_candidates`; the reviewer currently sees only "no majority".
5. **Public or authenticated lookup?** `/api/lexemes` is proposed public with
   the same 600/hour limit as `/api/lookup`; the link and review endpoints are
   authenticated.
6. **Child-row pruning on re-import.** v1 is upsert-only. Do we need a
   `--prune` or a "retire batch" operation before the next export?
7. **Contribution -> lexeme matching policy.** Exact/normalized matching is
   deterministic; fuzzy matching (prefix, edit distance) needs a threshold and
   a review budget. The proposed default queues everything `<= 0.8`.
8. **`script_conflict_adjudication.json` was not present** in this checkout, so
   no adjudicated script decision is imported. If it lands, script tasks could
   start pre-annotated.

---

## 8. Traceability appendix

| Decision | Evidence |
| --- | --- |
| New tables instead of stretching `Contribution` | `schema.prisma:67-73,127-163`; `docs/provenance.md` |
| Lexeme id is the normalized headword | `docs/exports.md` ("`id` the v1 normalized key"); `harari_ctx/normalize.py:16` |
| Attested and derived forms share a table | `docs/exports.md` ("the two shapes never mix"); `data/derived/dataset_v2.json.rules.script` |
| Only `flagged` POS enters the queue | `dataset_v2.json.rules.pos`; `results/pos_normalization.json` taxonomy |
| Link is additive, never an edit | `src/app/api/suggestions/[id]/review/route.ts`; `docs/provenance.md` |
| Advisory lock on review writes | `contributions/[id]/review/route.ts:79`; `suggestions/[id]/review/route.ts:43` |
| Rate limit 600/hour + headers for lookup | `src/app/api/lookup/route.ts:11,24,80-82`; `src/lib/corpus/rate-limit.ts` |
| zod query schema in `src/lib/corpus` | `src/lib/corpus/lookup.ts`; `src/lib/corpus/suggestions.ts` |
| `401` before any write | `src/app/api/contributions/route.ts:67-70` |
| `REVIEW_GIVEN` points | `src/lib/corpus/points.ts`; `contributions/[id]/review/route.ts:178` |
| cuid ids, snake_case tables | `schema.prisma:128,162,191,202` |
| Migration directory style | `prisma/migrations/20261210100000_provenance_verification/` |
| Import is an explicit operator step | `seeds/import.js` header and `--dry-run` |
| Existing lexicon seed is different | `seeds/lexicon/report.json` (23,293 clusters); `docs/lexicon_schema.md` (19,131 lexemes) |
