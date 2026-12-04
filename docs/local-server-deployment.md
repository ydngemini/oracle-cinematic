# Neoh local-server deployment direction

**Decision recorded 2026-12-03:** Neoh's intended primary runtime is owner-operated local 4U server hardware, not DigitalOcean App Platform. This is a target direction, not proof that a production server is assembled, secured, reachable, or serving customers.

## Architecture

- Run Neoh's API, frontend, PostgreSQL, agent/session management, scheduling, queues, and webhook processing on the local server. The existing Docker Compose stack is a development starting point, not a hardened production deployment.
- Current external voice/telephony direction: ElevenLabs for voice services and Plivo for telephony, subject to final configuration and integration verification.
- Qwen is not part of the current architecture. Do not list it as a required inference dependency.
- Keep application data and backups under owner control. Keep database ports private; never expose PostgreSQL directly to the public internet.
- Retain the NVIDIA GPU in the hardware plan as reserved capacity for future local workloads. It is not required for the current external-API voice path.
- Before public/customer launch, require firewall, TLS reverse proxy, secrets management, monitoring, tested backup/restore, and documented remote access.
- External voice, SMS, mapping, identity, and other APIs remain provider integrations where configured.

## Hardware target

The complete Amazon-linked bill of materials, budget allocations, and compatibility gates are in [amazon-parts-list.md](amazon-parts-list.md).

| Component | Current target | Important caveat |
|---|---|---|
| Chassis | Sliger CX4200a 4U | Amazon availability unconfirmed; verify E-ATX, PSU, cooler and GPU fit |
| Motherboard | Gigabyte MZ32-AR0 Rev. 3.x | Gigabyte marks it End of Support |
| CPU | AMD EPYC 7282, 16C/32T, SP3 | Verify exact board revision and BIOS |
| Memory | 128 GB DDR4 ECC RDIMM, 8 × 16 GB | Verify module SKUs against QVL |
| GPU | NVIDIA RTX A4000 16 GB | Retained for future local workloads |
| Storage | 2 TB M.2 NVMe | Board M.2 operates at PCIe Gen3 x4 |
| Networking | Separate 10GbE SFP+ PCIe NIC | Onboard LAN is 1GbE; verify NIC/switch/cabling |
| Power | Target 1000 W 80+ Gold PSU; 1500 VA / 1000 W UPS | Final sizing requires measured peak load |
| Backup | 4 TB external USB drive plus isolated/off-site copy | Successful restore test required |
| Cooling | Socket SP3 cooler and PWM chassis fans | Verify height, thermal rating and airflow |

**Budget ceiling: $3,000.** BOM figures are planning allocations, not verified live Amazon prices. No parts are confirmed purchased.

## Existing local development path

    cp .env.example .env   # only if .env does not already exist
    # Edit .env and set required local database passwords/secrets.
    ./scripts/dev-start.sh
    docker compose ps
    docker compose logs -f

Development endpoints are frontend http://localhost:5173, backend http://localhost:8000, and API docs http://localhost:8000/docs. These are not secure public production endpoints.

Inspect startup-script effects first. Do not use ./scripts/dev-start.sh --reset on a database containing data you need because it removes Compose volumes. Do not publish the database port beyond loopback.

## Production-readiness gates

Do not mark local production live until evidence exists for:

1. Hardware inventory, firmware, GPU driver/runtime if needed, thermal and sustained-load checks.
2. Reproducible deployment from a pinned Git commit, health checks, and restart recovery.
3. Production-grade secrets, tenant/auth configuration, and removal of development defaults.
4. Firewall and reverse-proxy/TLS configuration; no public database or admin ports.
5. Persistent data with encrypted off-host backups and a successful restore drill.
6. Monitoring, log retention, alerting, capacity limits, UPS shutdown behavior, and recovery runbook.
7. Security review and end-to-end tests for ElevenLabs/Plivo integrations and webhooks.
8. Owner acceptance after controlled staging tests.

Until those gates pass, describe the Compose environment as development or staging only. DigitalOcean deployment files/runbooks remain historical and are not the selected target.

## Git workflow

Keep changes on the review branch docs/local-server-deployment. Do not merge, deploy, or change production secrets/variables as part of this documentation update.
