# Live dictionary drift

What `dictionary.harar.dev` serves today compared with the local
`dataset.slim.json`, measured by `harari_ctx.live_drift` on 2026-12-15.
The module is read-only: it fetches the live payload, diffs it by id against
the local file, and writes `results/live_dictionary_drift.json`. Nothing was
deployed or changed in the harari project.

## What the live site serves

- The site is a single-page app: `https://dictionary.harar.dev/` returns the
  same HTML shell for every route, and the app loads the dictionary from
  `https://dictionary.harar.dev/data/processed/dataset.slim.json`.
- The endpoint is declared in the page's JSON-LD (`DataDownload.contentUrl`)
  and fetched by the JS bundle (`/assets/index-D4n1eJSI.js`). Both were
  checked; the HTML declaration is used.
- Per-entry pages (`/entry/<id>/`) are server-rendered only in their
  `<title>`/meta (`altä')ēmāra — disobey | Harari Dictionary`); the body is the
  app shell. The JSON payload is therefore the complete live dictionary.
- The sitemap lists 31,983 URLs: 31,756 entry pages, 226 letter pages and the
  home page.

## The diff

| | live | local |
|---|---|---|
| entries | 31,756 | 31,756 |
| ids | 31,756 | 31,756 |
| shared ids | 31,756 | |
| identical by id | 31,756 | |
| only live | 0 | |
| only local | 0 | |
| same id, headword changed | 0 | |
| same id, definition changed | 0 | |

No drift: every id exists on both sides with the same headword and the same
first-sense definition. `same_id_any_difference` is 0.

The files are not byte-identical (different sha256, same 13,775,097 bytes). The
difference is JSON object key ordering inside `indexes` (for example
`by_cognate_language` starts with `Ethiopic` live and `Semitic` locally).
Parsed content is equal, so this is serialization order, not data.

The handoff's other figure, 31,628 entries, is not reproducible from any
current artifact: the live payload, the local slim dataset and the full
`dataset.json` all have 31,756 entries, and 31,756 unique ids. It is most
likely a stale count from an earlier build.

## What should be redeployed

Nothing for entry content: the live payload already matches the local dataset
entry for entry. If byte-identical reproducibility matters, rebuild and deploy
from the same serializer so the `indexes` key order matches; otherwise the
current deployment is correct.
