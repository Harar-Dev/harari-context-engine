# Deploy translate.harar.dev

Ordered go-live checklist. Everything here is a placeholder: no token, tunnel
ID or key is ever committed. Run commands from the repository root unless a
step says otherwise.

The deploy repo must contain the app at `apps/translate/` **plus** `harari_ctx/`
and the runtime artifacts the engine reads: `exports/lexicon.jsonl`,
`results/parallel_corpus.jsonl`, `results/grammar_reference.json`. The
Dockerfile builds with the repository root as context for exactly that reason.

## 0. What a human must provide

| Item | Where it comes from |
| --- | --- |
| Runner registration token | GitHub repo -> Settings -> Actions -> Runners -> New self-hosted runner (expires after ~1 hour) |
| `SUBQ_API_KEY` | Existing SubQ key, stored as a repo secret (never in the repo) |
| Cloudflare API token | AX already holds one with tunnel + DNS edit on harar.dev |
| Account, zone and tunnel IDs | Cloudflare dashboard / `GET` calls below |

## 1. Create the repo and push

```sh
# In the new repo's working copy, with this app's files at apps/translate/
git add -A
git commit -m "translate app: deployable"
git remote add origin git@github.com:<ORG>/<REPO>.git
git push -u origin main
```

## 2. Register the self-hosted runner on ashreef

The runner token is the one thing this checklist cannot automate.

```sh
# On ashreef. Use a dedicated directory per repo; one runner == one repo.
mkdir -p ~/actions-runner-translate && cd ~/actions-runner-translate

# Download the current runner release for Linux x64 from
# https://github.com/actions/runner/releases and extract it here, then:
./config.sh \
  --url https://github.com/<ORG>/<REPO> \
  --token <RUNNER_REGISTRATION_TOKEN> \
  --name ashreef-translate \
  --work _work

# Install as a service so it survives reboots (user that owns the directory).
sudo ./svc.sh install "$USER"
sudo ./svc.sh start
```

Confirm it shows as Idle under Settings -> Actions -> Runners.

## 3. Set the deploy secret

```sh
gh secret set SUBQ_API_KEY --repo <ORG>/<REPO>
# paste the key when prompted
```

The workflow passes it to compose as `SUBQ_API_KEY`; compose refuses to start
without it (`${SUBQ_API_KEY:?...}`).

## 4. Copy the workflow template into place

```sh
mkdir -p .github/workflows
cp apps/translate/.github/workflows/deploy.yml.example .github/workflows/deploy.yml
git add .github/workflows/deploy.yml
git commit -m "ci: deploy translate"
git push
```

## 5. Cloudflare: tunnel ingress + DNS

Set placeholders in your shell first (do not paste real values into files):

```sh
export CF_API_TOKEN=<cloudflare-api-token>
export CF_ACCOUNT_ID=<account-id>
export CF_ZONE_ID=<harar.dev-zone-id>
export TUNNEL_ID=<ashreefharar-tunnel-id>
```

### 5a. Read the current tunnel config

```sh
curl -sS \
  "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  | jq '.result.config' > tunnel-config.json
```

### 5b. Add the ingress rule without dropping existing routes

`PUT configurations` replaces the whole config, so merge instead of sending a
fresh list. The catch-all (`http_status:404`) must stay last.

```sh
jq '.ingress = ([{
      "hostname": "translate.harar.dev",
      "service": "http://translate-app:8080"
    }] + (.ingress | map(select(.hostname != "translate.harar.dev"))))' \
  tunnel-config.json > tunnel-config.new.json

jq '{config: .}' tunnel-config.new.json > tunnel-payload.json

curl -sS -X PUT \
  "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  -H "Content-Type: application/json" \
  --data @tunnel-payload.json | jq '.success'
```

The tunnel reaches the container by name because both are on `harar_net`.

### 5c. Create the DNS CNAME

```sh
# Check for an existing record first so a re-run does not duplicate it.
curl -sS \
  "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records?type=CNAME&name=translate.harar.dev" \
  -H "Authorization: Bearer $CF_API_TOKEN" | jq '.result'

# If empty, create it:
curl -sS -X POST \
  "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  -H "Content-Type: application/json" \
  --data "{\"type\":\"CNAME\",\"name\":\"translate\",\"content\":\"$TUNNEL_ID.cfargotunnel.com\",\"proxied\":true,\"ttl\":1}" \
  | jq '.success'
```

If a record already exists, `PUT` to
`/zones/$CF_ZONE_ID/dns_records/<RECORD_ID>` with the same body instead.

## 6. Deploy

```sh
gh workflow run deploy.yml --repo <ORG>/<REPO>
gh run watch --repo <ORG>/<REPO>
```

The workflow checks out, rsyncs to `/home/github-runner/apps/translate`,
builds the image on ashreef, runs `docker compose up -d`, and probes `/health`
from inside `harar_net`.

## 7. Verify

```sh
# Container is up locally on ashreef.
docker ps --filter name=translate-app
docker logs translate-app --tail=50

# Public path through Cloudflare.
curl -fsS https://translate.harar.dev/health          # {"status":"ok"}
curl -fsS https://translate.harar.dev/languages | jq '.scripts'
open https://translate.harar.dev/                     # Harar UI

# End-to-end translation (needs SUBQ_API_KEY in the container).
curl -sS https://translate.harar.dev/translate \
  -H 'Content-Type: application/json' \
  -d '{"q":"cold water","source":"en","target":"har","script":"geez"}' | jq .
```

If DNS was just created, allow a minute for propagation. A Cloudflare 502 or
1033 means the tunnel has no healthy origin: check `docker ps` and the ingress
rule.

## 8. Rollback

Immediate stop (site returns 502, data kept):

```sh
cd /home/github-runner/apps/translate/apps/translate
docker compose down
```

Revert to a previous version: check out the last good commit in the deploy
repo and re-run the deploy workflow. Old images are pruned, so rebuilding from
the old commit is the reliable path, not `docker image` archaeology.

Remove the public route (do both if taking the hostname down for good):

```sh
# DNS record (id from step 5c)
curl -sS -X DELETE \
  "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records/<RECORD_ID>" \
  -H "Authorization: Bearer $CF_API_TOKEN" | jq '.success'

# Ingress rule: drop the translate entry and PUT the rest back.
jq 'del(.ingress[] | select(.hostname == "translate.harar.dev"))' \
  tunnel-config.new.json > tunnel-config.rollback.json
jq '{config: .}' tunnel-config.rollback.json > tunnel-payload.json
curl -sS -X PUT \
  "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  -H "Content-Type: application/json" \
  --data @tunnel-payload.json | jq '.success'
```

The feedback ledger lives in the named volume
`translate_translate-feedback` and survives rollbacks. Back it up before
anything destructive:

```sh
docker run --rm \
  -v translate_translate-feedback:/data \
  -v "$PWD":/backup alpine \
  tar czf /backup/translate-feedback-$(date +%F).tgz -C /data .
```

## Notes

- The container listens on 8080 and compose publishes `8080:8080` for local
  debugging. If host port 8080 is taken, change the host side (or use
  `expose`) - the tunnel only needs `translate-app:8080` on `harar_net`.
- No registry: the image is built on ashreef and tagged `translate-app:latest`.
- The app starts without `SUBQ_API_KEY`, but `/translate` then returns 502.
  Compose prevents that by requiring the variable.
