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

**Current preferred direction: one powerful mini PC plus a separate external GPU dock.** Do not build a second GPU server or rack. Detailed sourcing is in [amazon-parts-list.md](amazon-parts-list.md).

| Component | Current selection | Observed Amazon price |
|---|---|---:|
| Host | MINISFORUM M1 Pro, Core Ultra 9 285H, 64GB DDR5, 1TB SSD, OCuLink | $1,479.00 |
| External GPU dock | MINISFORUM DEG2, OCuLink PCIe 4.0 x4, PCIe x16 physical slot | $247.00 |
| GPU | ASUS Dual RTX 5060 Ti 16GB GDDR7, 229 × 120 × 50 mm, 2.5-slot, one 8-pin power | $839.99 |
| Dock PSU | Corsair RM850e 850W ATX 3.1 | $109.99 |
| UPS | CyberPower CP1000PFCLCD, 1000VA/600W pure sine wave | $180.99 |
| Backup | Seagate 2TB portable USB HDD | $129.99 |
| **Observed total** | Before tax | **$2,986.96** |

The observed Amazon offer total is $2,986.96 before tax, leaving $13.04 against the $3,000 ceiling. It is not a tax-inclusive cart quote. The GPU listing showed a later delivery estimate than the other components. Reconfirm all offers and delivery in the live cart.

**Compatibility gate:** ASUS specifies one 8-pin GPU power connector and recommends a 550W system PSU. The selected 850W Corsair supply is retained for upgrade headroom. MINISFORUM's official DEG2 setup guide describes the open-frame dock as accommodating full-length desktop graphics cards, including cards over 330 mm long and three-to-four slots thick. The ASUS card is 229 × 120 × 50 mm and 2.5-slot, so **fit is expected and supported by the manufacturer's stated compatibility class**. The manufacturer does not publish a precise maximum-size chart; leave room for the GPU power-cable bend and secure the card with the supplied support bracket. See [MINISFORUM's DEG2 guide](https://store.minisforum.com/blogs/blog/oculink-vs-usb4-egpu).

The 1000VA/600W UPS should be treated as protection for the mini PC and network equipment / orderly shutdown, not guaranteed battery backup for the eGPU at full load. Measure actual draw and runtime; keep the GPU dock off UPS battery-backed outlets if the combined load exceeds the UPS rating. The host's OCuLink connection is not hot-swappable: shut down before connecting or disconnecting. Ethernet is for network connectivity, not the GPU link.

The M1 Pro specification identifies two M.2 2280 slots, while the Amazon listing says OCuLink uses one M.2 PCIe 4.0 slot. Verify exact factory SSD placement and OCuLink adapter arrangement before adding storage. The host runs Neoh's API, frontend, PostgreSQL, agents/sessions, scheduling, queues and webhook processing. ElevenLabs and Plivo remain external integrations. Qwen is not part of the current architecture. The GPU is reserved for future local workloads and is not required for the current external-API voice path.

The prior EPYC 4U rack-server design is historical research only. No parts are confirmed purchased. Do not merge, deploy, or alter production secrets/variables as part of this documentation work.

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
