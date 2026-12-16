# translate.harar.dev

Harari translation web app and JSON API. The service is a tailored fork of
[LibreTranslate](https://github.com/LibreTranslate/LibreTranslate): we keep its
API shape and self-hosted posture, replace its Argos Translate backend with the
Harari Context Engine, and replace its Vue/Materialize screen with a Harar
design-language UI.

The upstream tree is vendored untouched in `upstream/` so the fork stays
diffable. All of our code lives beside it in `harar_web/`.

## Layout

```
apps/translate/
  upstream/              LibreTranslate at a recorded commit (AGPL-3.0)
  harar_web/
    backend.py           language codes -> harari_ctx.translate directions
    feedback.py          correct / suggest / decline -> suggestion ledger
    service.py           HTTP-agnostic request handlers
    server.py            thin Flask adapter
    web/                 Harar UI (HTML, CSS, vanilla JS)
  tests/                 stdlib unittest, fake backend, no network
  requirements.txt
  NOTICE.md
```

## Run locally

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r apps/translate/requirements.txt

# The engine reads the key from the environment; never commit it.
export SUBQ_API_KEY=...
export HARAR_FEEDBACK_PATH=results/translate_suggestions.jsonl   # optional
python3 -m apps.translate.harar_web.server
```

Then open <http://127.0.0.1:8080>. `PORT` and `HOST` are read from the
environment.

For a production-style process:

```sh
waitress-serve --call --port=8080 apps.translate.harar_web.server:create_app
```

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Harar UI |
| `GET` | `/languages` | supported languages, directions and scripts |
| `GET` | `/health` | liveness probe |
| `POST` | `/translate` | translate text (JSON or form) |
| `POST` | `/feedback` | `correct`, `suggest` or `decline` |
| `POST` | `/suggest` | LibreTranslate-compatible alias for `suggest` |

`/translate` accepts `q` (string or list), `source` (`en`, `am`, `har` or
`auto`), `target` (`en` or `har`) and an optional `script` (`geez`, `latin`,
`arabic`) for Harari output.

```sh
curl -s http://127.0.0.1:8080/translate \
  -H 'Content-Type: application/json' \
  -d '{"q":"cold water","source":"en","target":"har","script":"geez"}'
```

The response keeps the fork's `translatedText`, `alternatives` and
`detectedLanguage` keys, and adds a `harar` object with the confidence level,
chosen script, matched lexicon terms, round-trip score and the evidence behind
the confidence.

Feedback is append-only JSONL. A correction never overwrites what the engine
actually produced:

```sh
curl -s http://127.0.0.1:8080/feedback \
  -H 'Content-Type: application/json' \
  -d '{"action":"correct","input":"cold water","direction":"en-har","suggestion":"ውሃ ቀዝሕ","engine":{"translatedText":"ውሃ"}}'
```

## Tests

No network, no API key, no model. The engine call is faked.

```sh
# from the repository root
python3 -m unittest discover -s apps/translate/tests -t .
```

Route tests are skipped automatically when Flask is not installed.

## License

The vendored upstream and this directory's web app are AGPL-3.0; see
`NOTICE.md` and `upstream/LICENSE`. The rest of the Harari Context Engine
repository keeps its own MIT license.
