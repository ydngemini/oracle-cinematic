# Neoh local-server deployment direction

**Decision recorded 2026-12-03:** Neoh's intended hosting and primary application runtime is owner-operated local server hardware, not DigitalOcean App Platform. This document records the target direction; it does not claim that the production server is assembled, secured, reachable, or serving customers.

## Architecture

- Run the Neoh API, frontend, and PostgreSQL using the repository's Docker Compose stack.
- Keep application data and backups on storage controlled by the owner. Keep database ports private; do not expose PostgreSQL directly to the public internet.
- Run local model inference on the server's NVIDIA GPU where the selected model/runtime supports it. The current Compose configuration also supports a host-local llama.cpp-compatible endpoint at `http://host.docker.internal:8090`; validate the model server, GPU passthrough, and API compatibility on the actual host.
- Use a firewall, TLS-terminating reverse proxy, secrets management, monitoring, tested backup/restore, and a documented remote-access method before any public or customer-facing launch.
- External voice, SMS, mapping, identity, and other APIs remain provider integrations where configured. "Local server" does not mean those third-party services are automatically replaced.

## Hardware target from planning conversations

The following is a planning target, not an inventory or purchase confirmation:

| Component | Latest direction | Confidence / note |
|---|---|---|
| CPU | AMD Ryzen 9 7900 class | Earlier parts list; confirm final CPU SKU |
| GPU | NVIDIA GeForce RTX 4090, PNY considered | Later Nov. 23 direction; confirm exact card and power/cooling requirements |
| Memory | 64 GB DDR5 | Earlier baseline; assess capacity against concurrent agents and model workloads |
| Networking | 10 GbE / SFP | Later direction; exact NIC, switch, optics, and cabling remain to be selected |
| Storage | 2 TB TLC NVMe system/workspace plus 4 TB external backup target | Earlier baseline; define separate durable backup policy |
| Power | 850 W PSU appeared in earlier baseline; UPS retained | Recalculate PSU for the final RTX 4090 build; do not assume 850 W is sufficient |
| Chassis / cooling | Montech AIR 903 MAX and AMD Wraith Prism appeared in earlier list | Recheck GPU dimensions, thermal load, and CPU cooling before purchase |
| Board | MSI PRO B650-P WiFi appeared in earlier list | Verify slot layout, 10 GbE/SFP support via add-in card, and compatibility |

The November 17 list is historical baseline. The November 23 GPU/networking direction is newer. Neither record proves that parts have been purchased or assembled. Do not silently treat the earlier 850 W PSU or stock cooler as validated for the final GPU configuration.

## Existing local development path

The repository already contains a local Compose stack:

```bash
cp .env.example .env   # only if .env does not already exist
# Edit .env and set the required local database passwords/secrets.
./scripts/dev-start.sh
docker compose ps
docker compose logs -f
```

The documented development endpoints are frontend `http://localhost:5173`, backend `http://localhost:8000`, and API docs `http://localhost:8000/docs`. These are development endpoints, not a secure public production configuration.

Before running the startup script, inspect its effects. In particular, **do not** use `./scripts/dev-start.sh --reset` on a database containing data you need: it removes Compose volumes. Do not publish the database port beyond loopback.

## Production-readiness gates

Do not mark local production as live until each item has evidence from the actual server:

1. Hardware inventory, firmware updates, GPU driver/runtime, thermal and sustained-load checks.
2. Reproducible clean deployment from a pinned Git commit; health checks and restart recovery.
3. Production-grade secrets, non-demo tenant/auth configuration, and removal of development defaults.
4. Firewall and reverse-proxy/TLS configuration; no public database or admin ports.
5. Persistent media/database volumes with encrypted off-host backups and a successful restore drill.
6. Monitoring, log retention, alerting, capacity limits, UPS shutdown behavior, and recovery runbook.
7. Security review and end-to-end tests for voice/SMS webhooks and all external integrations.
8. Owner acceptance after a controlled staging test.

Until those gates pass, describe the local Compose environment as development or staging only. The existing DigitalOcean deployment files and runbook are retained as historical/provider-specific material; they are not the chosen deployment target under this decision.

## Git workflow

Keep this change on a review branch. Do not merge it, trigger a deployment, or change production secrets/variables as part of this documentation update. The branch is `docs/local-server-deployment`.
