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

**Current preferred direction (2026-12-04): one powerful mini PC plus a separate external GPU dock.** Do not build a second GPU server or rack. The complete Amazon sourcing and compatibility audit is in [amazon-parts-list.md](amazon-parts-list.md).

| Component | Current candidate | Status / caveat |
|---|---|---|
| Host | MINISFORUM M1 Pro, Core Ultra 9 285H, 64GB DDR5, 1TB SSD | Amazon offer snapshot $1,479; native OCuLink PCIe 4.0 x4 and 2.5GbE |
| External GPU dock | MINISFORUM DEG2 | Amazon offer snapshot $247; OCuLink/USB4 V2 dock; GPU clearance must be confirmed |
| GPU | ASUS Dual RTX 5060 Ti 16GB GDDR7 | Amazon offer snapshot $839.99; confirm dock clearance and exact power connector |
| Dock PSU | CORSAIR RM850e 850W ATX 3.1 | Amazon offer snapshot $109.99; separate PSU powers the dock/GPU |
| Network | Host's onboard 2.5GbE | Ethernet is for LAN/WAN connectivity, not the external GPU link |
| GPU link | OCuLink PCIe 4.0 x4 | Preferred host-to-dock connection; not hot-swappable; power down before connecting/disconnecting |
| Backup / UPS | To be selected | Not included in the current $2,675.98 pre-tax observed subtotal |

**Observed core hardware subtotal: $2,675.98 before tax**, leaving $324.02 against the $3,000 cap before UPS, backup drive, cables/accessories, tax and shipping. This is an Amazon offer snapshot, not a guaranteed cart total. No items are confirmed purchased.

The mini PC's OCuLink port uses one of its two M.2 slots according to the listing; verify the factory SSD slot and remaining expansion before ordering. The GPU sits in the external dock and connects to the host over OCuLink x4, not full internal PCIe x16 bandwidth. Confirm exact dock GPU dimensions and PSU connector compatibility before purchase.

The local host runs Neoh's API, frontend, PostgreSQL, agent/session management, scheduling, queues and webhook processing. ElevenLabs and Plivo remain external integrations. Qwen is not part of the current architecture. The GPU is reserved for future local workloads; it is not required for the current external-API voice path.

The prior EPYC 4U rack-server design is retained as historical research only and is no longer the preferred build. The $3,000 ceiling remains hard. Do not merge, deploy, purchase, or alter production secrets/variables as part of this hardware documentation work.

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
