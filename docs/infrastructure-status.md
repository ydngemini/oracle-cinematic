# Infrastructure status: local server is the selected deployment direction

**Decision recorded 2026-12-03:** Neoh's intended deployment target is owner-operated local server hardware, not DigitalOcean App Platform. See [`local-server-deployment.md`](local-server-deployment.md) for the target architecture and the gates that must pass before it can be called production. The existing Compose stack is a local development path, not proof of production readiness.

| Class | Meaning |
|---|---|
| **ACTIVE LOCAL RUNTIME** | Code used by the existing local development stack |
| **SELECTED TARGET, NOT YET PRODUCTION-VERIFIED** | Local-server deployment direction awaiting evidence from the actual host |
| **OPTIONAL PROVIDER SUPPORT** | Working code for a provider Neoh can use when configured |
| **LEGACY / NOT SELECTED** | Retained implementation or runbook that is not the current deployment target |
| **ARCHIVED** | One-off helpers whose job is done |

## ACTIVE LOCAL RUNTIME

| Path | What it is |
|---|---|
| `scripts/dev-start.sh` | Local development startup and migration workflow |
| `backend/Dockerfile`, `oracle-app/Dockerfile`, `oracle-app/nginx.conf`, `docker-compose.yml` | Backend/frontend images and local Compose stack |
| `backend/db/migrations/` | Database schema migrations |

## SELECTED TARGET, NOT YET PRODUCTION-VERIFIED

| Path / decision | What it is |
|---|---|
| [`docs/local-server-deployment.md`](local-server-deployment.md) | Owner-operated local server architecture, provisional hardware target, and production-readiness gates |
| Local GPU inference | Targeted for the local NVIDIA GPU; actual driver/runtime/model compatibility must be verified on host |
| Local data and backups | Owner-controlled persistence and tested off-host backup/restore are required before production |

## LEGACY / NOT SELECTED

| Path | What it is |
|---|---|
| `infra/digitalocean/app.yaml`, `infra/digitalocean/` | DigitalOcean App Platform deployment implementation retained for reference; not the selected target |
| `docs/deploy-digitalocean.md`, `docs/staging-setup.md` | Historical DigitalOcean deployment/staging runbooks; do not use for the current local-server direction |
| `.github/workflows/ci.yml` | CI tests remain relevant; inspect workflow jobs before treating any deployment job as active |
| `scripts/render-app-spec.py`, `scripts/build-release-manifest.sh`, `scripts/migration-precheck.sh`, `scripts/spec-drift.py`, `scripts/rollback.sh` | Provider/release automation; do not invoke for local-server deployment without a separate reviewed migration |
| `infra/DEPLOY.md` | AWS ECS deploy runbook |
| `infra/scripts/*` | AWS deploy scripts. They refuse to run without `NEOH_LEGACY_AWS=1` |
| `infra/terraform/*.tf`, `terraform.tfvars.example` | AWS IaC (Aurora, ECS, ALB, WAF, Route 53) |
| `infra/iam/rds-connect-policy.json` | AWS RDS IAM policy |
| `infra/HARDENING.md` | AWS-era hardening map. Its SQL controls may still apply; review individually |
| `infra/reconstruction/` | AWS Batch GPU worker |
| `infra/reconstruction-runpod/` | RunPod Serverless worker |
| `infra/azure/` | Azure Container Apps deployment materials |
| `docs/production-blockers.md` | AWS-era blocker list |
| `docs/aws-domain-support-case.md` | AWS Route 53 domain support case |
| `observability-platform/` | Separate observability dashboard subproject; not the Neoh runtime |
| `scripts/bedrock_uplink.py`, `forge_model.py`, `oracle_query.py`, `s3_uplink.py` | AWS Bedrock / S3 training experiments |
| `scripts/qa_local_crm.py` | QA script for the retired five-tab UI |

## OPTIONAL PROVIDER SUPPORT

| Path / setting | What it is |
|---|---|
| `ORACLE_DB_AUTH=aws-iam|azure-entra` (`backend/db/connection.py`) | Optional cloud-IAM database auth |
| `ORACLE_STORAGE_BACKEND=azure-blob|azure-files` | Optional alternate object storage |
| `ORACLE_AI_CHAT_PROVIDER=bedrock|azure-foundry|local` | Alternate AI providers; local inference is the selected direction where supported |
| Telnyx (`TELNYX_*`) | Hosted SMS integration, if configured |
| Plivo (`PLIVO_*`) | Alternate voice carrier, if configured |
| Google OAuth (`GOOGLE_CLIENT_*`) | Calendar / Google sign-in, if configured |
| RunPod pods (`RUNPOD_API_KEY`, `RECON_POD_*`) | Optional external GPU 3D reconstruction; not the primary local inference target |
| DashScope / Qwen realtime (`DASHSCOPE_*`) | Realtime voice model integration; review [`subprocessor-inventory.md`](subprocessor-inventory.md) before enabling |

## Safety and status rules

- Do not expose PostgreSQL or internal admin ports to the public internet.
- Do not copy development credentials or demo tenant settings into a public deployment.
- Do not run the Compose `--reset` path against data that must be retained.
- Do not claim the local server is production-ready until the gates in [`local-server-deployment.md`](local-server-deployment.md) have passed with evidence from the actual host.
- Update the launch ledger only with commands actually run, their environment, date, and results. Documentation changes alone do not advance a launch status.

