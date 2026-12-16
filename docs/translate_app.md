# translate.harar.dev

A self-hosted, Google-Translate-like app for Harari, forked from an existing
open-source project and tailored rather than written from scratch. This
document records the survey, the fork point, what we changed and why, and what
a human still has to provide to deploy it.

## 1. Survey

Every candidate was cloned with `git clone --depth 1` into `.tmp/` and inspected
(README, LICENSE, language files, test layout, commit date). Stars and claims
were not trusted; the facts below come from the checkouts.

| Candidate | License | Last commit (checked out) | Stack | Can our engine replace its MT backend? | Feedback loop |
| --- | --- | --- | --- | --- | --- |
| [LibreTranslate](https://github.com/LibreTranslate/LibreTranslate) | AGPL-3.0 | 2026-12-14 `9ea7a99` | Python / Flask, Vue 2 + Materialize UI, Argos Translate engine | Yes. The HTTP layer is the boundary; the Argos translator object is the only engine-specific piece. | Yes. `/suggest` already writes to a SQLite suggestions DB. |
| [lingva-translate](https://github.com/thedaviddelta/lingva-translate) | AGPL-3.0 | 2023-01-13 `0190ea5` | Next.js / TypeScript / Chakra UI | No real backend. It scrapes Google Translate through a GraphQL endpoint. | No |
| [Argos Translate](https://github.com/argosopentech/argos-translate) | MIT | 2026-11-28 `5d65831` | Python MT library (CTranslate2 / OpenNMT), optional GUI | It *is* an MT backend, not an app; adopting it would mean not using our engine. | No |
| [Mozhi](https://codeberg.org/aryak/mozhi) | AGPL-3.0 | 2026-12-15 `568fc37` | Go front end proxying many public engines | Yes in principle, but there is no local engine or model lifecycle. | No |
| [translate-app](https://github.com/dryor/translate-app) | MIT | 2024-09-28 `c22b880` | Next.js / TypeScript / shadcn UI, OpenAI SDK | Only by replacing the OpenAI call; no self-hosted MT or API server. | No |

### Scores (1 = poor, 5 = strong)

| Candidate | License | Activity | Language stack fit | Backend replaceable | Feedback | Total |
| --- | --- | --- | --- | --- | --- | --- |
| LibreTranslate | 3 | 5 | 5 | 4 | 5 | **22** |
| Argos Translate | 5 | 5 | 5 | 2 | 1 | 18 |
| Mozhi | 3 | 5 | 3 | 4 | 1 | 16 |
| translate-app | 5 | 2 | 3 | 2 | 1 | 13 |
| lingva-translate | 3 | 1 | 2 | 1 | 1 | 8 |

License scores reflect reuse friction, not quality: AGPL is open source but
imposes network-service source obligations, so it scores below MIT.

### Chosen: LibreTranslate

It is the only candidate that is already a complete self-hosted translation
service: an HTTP API, a browser UI, a documented `/suggest` feedback path and a
Python server we can run beside the engine. Its Argos engine is exactly the
piece we replace, and its UI is a single template we replace with the Harar
design language. The AGPL obligation is acceptable because this repository is
public and remains the corresponding source; the vendored `LICENSE` and
`TRADEMARK.md` are kept.

Argos Translate is a good library but not an app. Lingva and Mozhi are
front ends for someone else's engine. translate-app is a permissive UI with no
self-hosted MT backend or feedback ledger.

## 2. Fork point

```
repo:    https://github.com/LibreTranslate/LibreTranslate
commit:  9ea7a9939fc60d329465ca49f7870123f0cc57d0
date:    2026-12-14
license: AGPL-3.0
```

Vendored into `apps/translate/upstream/` with:

```sh
git clone --depth 1 https://github.com/LibreTranslate/LibreTranslate.git
git -C LibreTranslate rev-parse HEAD   # 9ea7a9939fc60d329465ca49f7870123f0cc57d0
```

The `.git` directory was removed after copying. `upstream/LICENSE`,
`upstream/README.md` and `upstream/TRADEMARK.md` are untouched. No file inside
`upstream/` was edited, so `diff -r` against the recorded commit stays empty.

## 3. What we changed and why

Our code is outside `upstream/`, in `apps/translate/harar_web/`:

- `backend.py` - maps `en/am/har` codes to the engine's `en-har`, `am-har`,
  `har-en` directions, resolves output script, and reshapes the engine result.
  It calls `harari_ctx.translate.translate()`, so prompting, strict JSON
  validation, alternatives and evidence-derived confidence stay in one place.
- `feedback.py` - validates `correct` / `suggest` / `decline` and appends each
  one to the suggestion ledger through `record_suggestion()`. A decline may
  have no replacement text; a correction without one is rejected.
- `service.py` - HTTP-agnostic handlers for translate, feedback, the
  LibreTranslate-compatible `/suggest` alias, and language discovery.
- `server.py` - a thin Flask adapter. Flask is imported lazily so the stdlib
  tests still run without web dependencies.
- `web/` - the Harar UI: dark-first warm palette (`#050505` ground, `#1A1A1A`
  surface, copper `#B87333` accent), Syne headlines, DM Sans body, Abyssinica
  SIL for Ge'ez, Noto Naskh Arabic with `dir="rtl"` for Arabic, script pills,
  confidence badge, alternatives, evidence, recent history and a mobile-first
  single column. No emoji, no pure black or white.

The upstream Argos runtime is not used: the Harari engine is the MT backend.
The upstream API contract is kept (`translatedText`, `alternatives`,
`detectedLanguage`, `/translate`, `/suggest`), and a `harar` object adds the
engine-specific evidence.

The `SUBQ_API_KEY` is read from the environment by `harari_ctx.client`; no key
is embedded in this fork.

Upstream's own tests target the Argos runtime and downloaded en/es model
packages, which this fork intentionally removes, so they do not apply here.
Our suite covers the fork glue instead.

## 4. Tests

```sh
# fork tests (fake backend, no network, no API key)
python3 -m unittest discover -s apps/translate/tests -t .

# the rest of the engine
python3 -m unittest discover -s tests
```

Latest local run: 39 fork tests OK (8 route tests skipped when Flask is not
installed; all 39 pass with Flask present) and 837 engine tests OK.

## 5. Deploy plan for translate.harar.dev

Application:

```sh
pip install -r apps/translate/requirements.txt
export SUBQ_API_KEY=...                      # secret store, never the repo
export HARAR_FEEDBACK_PATH=/var/lib/harar/translate_suggestions.jsonl
waitress-serve --call --port=8080 apps.translate.harar_web.server:create_app
```

Then route the public hostname to the local listener:

```
translate.harar.dev  ->  http://127.0.0.1:8080
```

Operational notes:

- Health check: `GET /health` returns `{"status":"ok"}`.
- Keep the ledger on a persistent volume and back it up; it is append-only
  evidence for review and future training.
- The process needs outbound access to the SubQ API and nothing else.
- Roll back by redeploying the previous commit; the ledger format is additive.

### What a human must provide

1. **Runner registration token** for the CI runner that will deploy this
   service. It is single-use and expires; pass it as a secret, never as a file
   in the repository.
2. **The tunnel route for the subdomain**: the tunnel ID and credentials, plus
   an ingress rule mapping `translate.harar.dev` to `http://127.0.0.1:8080`
   (or an equivalent DNS + reverse-proxy setup with TLS).
3. **`SUBQ_API_KEY`** in the deployment secret store.
4. **A writable persistent path** for the feedback ledger, if the default
   `results/translate_suggestions.jsonl` is not on durable storage.

Until those exist the app runs locally but is not publicly deployed.
