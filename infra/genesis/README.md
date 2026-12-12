# NEOH Genesis / Nexus — first local infrastructure slice

Base: a56571873b88d5d19e9c2ae94d8c7145fdf877d1 (2026-12-11).
This is an isolated development tool, not a production deployment or a new
customer application. No credentials, customer data, provider calls or server
mutations are required. Do not publish local snapshots to GitHub.

## Source baseline

At the base SHA:
- [README.md](../../README.md) lines 21–32: DigitalOcean App Platform through CI
  is the sole release path; staging release precedes production promotion.
- [app.yaml](../digitalocean/app.yaml) lines 72, 318, 362: API, web, worker.
  Lines 193 and 448 configure cloud object storage.
- [reconstruction_worker.py](../../backend/reconstruction_worker.py) lines
  115, 201, 221, 1251: durable claim, provider identity, heartbeat and processing.
- [reconstruction_providers.py](../../backend/reconstruction_providers.py)
  lines 278–315, 383–411, 511–529, 1966–1984, 2727–2770:
  provider contract, local CUDA implementation, existing remote HTTP adapter,
  RunPod pod provider and configured registry. The local provider executes on
  its own worker host; selecting it on DigitalOcean would not reach Genesis.
- [neoh-space.md](../../docs/neoh-space.md) lines 23–42, 98–101, 125–130:
  durable job stages, orphan recovery and one worker; use those semantics,
  not a competing scheduler. RunPod pods are the documented production
  reconstruction provider, not proof of its current live status.

## Open the console

Open nexus/index.html directly in a modern browser. By default it shows no
telemetry. Load Simulation explicitly, or export/import a snapshot from a
Genesis Linux host. Multiple snapshots can be imported to compare nodes;
reimport a node to replace its previous observation.

    python3 infra/genesis/telemetry.py --node GN-01 --storage /srv/neoh-vault --interface enp3s0 > /tmp/gn01.json

Use the actual mounted storage path and network interface. Optional --ups
accepts a local NUT UPS name. Run as a normal user. CPU and network are sampled
over an interval; GPU board power is not wall power. Missing hardware,
permissions, mount or tools are reported as unavailable. Snapshots are
historical and unsigned, not authenticated health evidence. The dashboard
does not upload snapshots or call any external API. The energy calculator
is a planning estimate. The recovery UI is a dry run, with no control API.

Run focused tests from the repository root:

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=infra/genesis python3 -m unittest discover -s infra/genesis/tests -v

## Hybrid architecture decision (proposed, no cutover)

DigitalOcean remains authoritative for the web/API, customer authentication,
PostgreSQL/RLS, Valkey, job state, object storage, voice callbacks, billing,
and operational monitoring. GN-01 starts as a private, replaceable GPU worker
for synthetic or explicitly authorized reconstruction benchmarks only. No
production database copy, public GPU port, unrestricted SSH or Docker socket.
Prefer outbound authenticated private access. Do not send capture data to
GN-01 until the operator approves the data-flow and retention policy.

Reuse existing durable reconstruction jobs and provider contract. Next
slice: inspect the current PodProvider artifact/quality contracts and
implement a staging-only Genesis adapter/worker with lease + fencing token,
bounded runtime, least-privilege job-scoped object URLs, approved tenant
authorization, durable idempotency and validated artifact publication.
Use the existing pipeline including camera/quality evidence; never substitute
synthetic geometry. Keep provider credentials on the control plane. No
automatic paid overflow until quote, budget, permission and duplicate-work
controls are independently proven. Reuse existing operational telemetry,
FastAPI and React/Vite/CSS Modules for any future integrated operator UI,
rather than adding an unrelated frontend stack or message broker.

## Bring-up and acceptance sequence

1. Hardware: validate the proposed Ryzen 7 / RTX 5060 Ti 16 GB / 64 GB RAM /
   mirrored storage / UPS build and exact bill of materials. Confirm CUDA
   image compatibility with Blackwell (do not assume an older Ampere/Ada
   image runs). Stress-test RAM, GPU, disks and cooling; verify UPS graceful
   shutdown and power-loss restart. Do not install or configure on an
   unrelated machine.
2. Private connectivity: separate staging identity and narrowly scoped
   credentials, TLS and network policy. Record credential rotation and
   access revocation. No inbound port forwarding to the home network.
3. Benchmark authorized non-customer or synthetic capture sets at small,
   medium and large sizes; record pipeline/image digest, peak VRAM,
   time, energy, output artifact and quality verdict. Compare identical
   inputs against existing provider; 30 minutes per job is a hypothesis.
4. Verify staged queue claim/renewal/fencing, interrupted job recovery,
   cancellation, duplicate result rejection, input expiry, data deletion,
   and cross-tenant/cross-agent denial using real application roles.
5. Rehearse GPU failure, UPS outage, network partition and control-plane
   failure. Confirm voice and API remain independent of GN-01. Leave jobs
   queued when no safe eligible worker exists. A lost active call is not
   promised recoverable. Cloud spend requires explicit approval.
6. Operator review: readiness and cost per successful reconstruction;
   stage a canary only with approval. Roll back by disabling Genesis
   routing and draining/fencing jobs; retain existing provider path.
   Production promotion is separate and requires owner approval.

No claim of production readiness, live GPU capacity, real queue depth,
wall-power measurement or automated failover execution is made by this slice.
