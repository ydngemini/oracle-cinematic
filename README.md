# Oracle / Neoh

Autonomous real-estate command center.

## What actually runs

| Path | Stack | Built by |
|---|---|---|
| `backend/` | FastAPI + asyncpg + Postgres (RLS-enforced multi-tenancy) | `backend/Dockerfile` |
| `oracle-app/` | Vite + React, raw WebGL, CSS Modules | `oracle-app/Dockerfile` |

`docker-compose.yml` brings both up with PostgreSQL. CI (`.github/workflows/ci.yml`)
runs the backend pytest suite and the frontend lint + unit tests + build.

```bash
# local stack
./scripts/dev-start.sh

# backend tests
cd backend && python -m pytest tests -q

# frontend
cd oracle-app && npm ci && npm test && npm run build
```

## Where Neoh runs: owner-operated local server

**Current deployment direction (2026-12-03): local server, not DigitalOcean App Platform.**
The local-server architecture and provisional hardware target are documented in
[`docs/local-server-deployment.md`](docs/local-server-deployment.md). The
repository's Docker Compose stack is the existing local development path; it
is not, by itself, proof of a hardened production deployment.

Before customer traffic, complete the local production-readiness gates:
hardware/GPU validation, production secrets and auth, firewall + TLS reverse
proxy, private database networking, persistent storage, off-host backups with
a restore drill, monitoring, and end-to-end integration tests. Do not claim
the local server is live until those checks have evidence from the actual host.

The DigitalOcean App Platform files and
[`docs/deploy-digitalocean.md`](docs/deploy-digitalocean.md) are retained as
historical/provider-specific implementation material, not the selected
deployment target. Do not use that runbook to deploy the current Neoh plan.
AWS/Azure/Terraform materials are separately classified in
[`docs/infrastructure-status.md`](docs/infrastructure-status.md).

Is the local environment ready for a controlled test? Start with
`./scripts/dev-start.sh`, then verify `docker compose ps`, health checks,
and the applicable test suites. The launch ledger remains the source of
evidence-backed project status:
[`docs/claude-prompts/LEDGER.md`](docs/claude-prompts/LEDGER.md).

## What does not run: `src/` (`oracle-cinematic`)

The root `package.json`, `next.config.ts`, `tsconfig.json`,
`postcss.config.mjs`, `eslint.config.mjs` and `src/` belong to a
**Next.js prototype that no Dockerfile and no compose service builds.** It is
kept for its cinematic / reel / tour experiments; the shipping equivalents
live in `oracle-app/`, which serves its own `/reel` route.

It is deliberately not wired into CI. If you are looking for the app, it is
`oracle-app/`. Treat anything in `src/` as reference material until someone
decides to either revive or remove it. A few `scripts/*.py` Playwright
helpers still drive it and are in the same state.

A root `server.py` used to sit alongside these — a mock WebSocket "AI swarm"
demo with `allow_origins=["*"]`, superseded by `backend/server.py` and
removed because `python server.py` in the repo root started it.

## Directory map

| Path | What it is |
|---|---|
| `backend/` | The API. `server.py` is the FastAPI app; routers are one module per surface |
| `backend/db/migrations/` | Numbered SQL migrations — read its `README.md` before adding one |
| `oracle-app/` | The shipping frontend |
| `docker-compose.yml`, `scripts/dev-start.sh` | Existing local development stack |
| `infra/digitalocean/` | Retained DigitalOcean App Platform implementation; not the selected deployment target |
| `infra/` (everything else) | Legacy AWS/Azure/Terraform and GPU worker images — see `docs/infrastructure-status.md` |
| `docs/local-server-deployment.md` | Local-server direction, provisional hardware target, and production-readiness gates |
| `scripts/` | Operator and QA scripts, not application code |
| `docs/` | Runbooks and setup guides — start at `docs/README.md` |
| `observability-platform/`, `legal_sentinel/`, `training_data/` | Adjacent subprojects |

## README for Murtaza's ChatGPT

This one's for you, bitch-ass motherfucker, Murtaza. Here's the list. Look at it, my boy. 😎
