# Neoh 4U server: Amazon sourcing, compatibility and price audit

**Research date:** 2026-12-04. This is a sourcing audit, not a purchase confirmation. Amazon product pages can block direct inventory verification; only listings with an independently indexed Amazon product page or recent Amazon price record are marked as evidence. A search link alone does not prove stock or delivery to the user's address.

**Architecture:** ElevenLabs voice services + Plivo telephony + local 4U server for Neoh orchestration, agents/sessions, databases, queues, scheduling and webhooks. Qwen is not in the current architecture. Retain a GPU in the hardware plan for future local workloads.

## Current candidate configuration

| # | Component | Target / candidate | Amazon link | Sourcing status |
|---:|---|---|---|---|
| 1 | 4U chassis | Rosewill RSV-R4000U | [Amazon search](https://www.amazon.com/s?k=Rosewill+RSV-R4000U+4U+server+case) | Amazon price tracker reported $161.49 on Dec 1, 2026; verify current Amazon seller and delivery. Rosewill specs: 270 mm max GPU length; 117 mm cooler height with GPU holder / 152 mm without. |
| 2 | Motherboard | Supermicro H12SSL-i (ATX, SP3) | [Amazon search](https://www.amazon.com/s?k=Supermicro+H12SSL-i+MBD-H12SSL-i) | Amazon price tracker reported $1,214.43 on Nov 3, 2026; tracker labels availability unknown. Candidate technically supports EPYC 7002/7003 and 8-channel ECC RDIMM; exact Amazon stock remains unconfirmed. |
| 3 | CPU | AMD EPYC 7282, 16C/32T, SP3, 120W | [Amazon search](https://www.amazon.com/s?k=AMD+EPYC+7282+SP3+processor) | No live Amazon offer verified. Confirm used/new condition and H12SSL-i BIOS support before purchase. |
| 4 | RAM | 128 GB, 8 × 16 GB DDR4-3200 ECC Registered RDIMM | [Amazon search](https://www.amazon.com/s?k=16GB+DDR4+3200+ECC+Registered+RDIMM+server+memory) | No live Amazon offer verified. Must be 8 matching RDIMMs; validate exact SKU against Supermicro tested memory list. |
| 5 | GPU | NVIDIA RTX A4000 16 GB, single slot, 140W, approx. 241 mm long | [Amazon search](https://www.amazon.com/s?k=NVIDIA+RTX+A4000+16GB+workstation+GPU) | No live Amazon offer verified. NVIDIA specs indicate 241 mm length and 112 mm height; fits Rosewill's 270 mm length envelope, subject to exact card dimensions. |
| 6 | CPU cooler | Noctua NH-U9 TR4-SP3, 125 mm tall | [Amazon search](https://www.amazon.com/s?k=Noctua+NH-U9+TR4-SP3) | Noctua marks this model discontinued. Amazon offer not confirmed. It is SP3-compatible but 125 mm tall; Rosewill case requires removing the GPU holder to clear this cooler. |
| 7 | PSU | Quality 1000W 80+ Gold ATX PSU | [Amazon search](https://www.amazon.com/s?k=Seasonic+Corsair+1000W+80%2B+Gold+ATX+power+supply) | Amazon price tracker showed $187.72 in stock on Amazon in a recent index check; verify live offer, seller, PSU depth, connectors and GPU power cable. |
| 8 | Primary SSD | Samsung 990 PRO 2TB NVMe M.2 2280 | [Amazon product page](https://www.amazon.com/dp/B0BHJJ9Y77) | Amazon product page indexed; 2TB variant shown. Price and delivery to destination must be confirmed at checkout. |
| 9 | Network card | ConnectX-4 Lx 10GbE SFP+ PCIe | [Amazon search](https://www.amazon.com/s?k=Mellanox+ConnectX-4+Lx+10GbE+SFP%2B+PCIe+NIC) | No live Amazon offer verified. Confirm genuine card, bracket, Linux driver and switch/DAC compatibility. |
| 10 | UPS | CyberPower CP1500PFCLCD, 1500VA/1000W | [Amazon search](https://www.amazon.com/s?k=CyberPower+CP1500PFCLCD) | Price tracker reported $239.95 at Amazon on Dec 3, 2026; verify live checkout and seller. |
| 11 | Backup | WD Elements Portable 5TB USB drive | [Amazon product page](https://www.amazon.com/dp/B07X41PWTY) | Amazon page indexed; 5TB model shown. Price and delivery must be confirmed at checkout. |
| 12 | Chassis fans | Existing Rosewill fan set first; add only after thermal test | [Amazon search](https://www.amazon.com/s?k=ARCTIC+P12+PWM+120mm+fan) | Rosewill product specification lists two front 120mm and two rear 80mm fans included; check exact listing bundle. |
| 13 | SFP+ cable | DAC matched to selected NIC and switch | [Amazon search](https://www.amazon.com/s?k=10GbE+SFP%2B+DAC+cable) | Not verified; buy only after NIC and switch are selected. |
| 14 | Small parts | Thermal paste, cable ties, screws, rack rails as needed | [Amazon search](https://www.amazon.com/s?k=server+rackmount+accessories) | Not verified; determine after case inspection. |

## Critical compatibility findings

- **Motherboard form factor:** Supermicro H12SSL-i is ATX, 12 × 9.6 inches, with Socket SP3, EPYC 7002/7003 support, 8 DDR4-3200 ECC Registered DIMM slots and an 8-channel memory bus. Rosewill RSV-R4000U supports ATX and E-ATX, so ATX mounting is the relevant fit. Verify standoff locations and I/O shield arrangement.
- **Case GPU clearance:** Rosewill lists a maximum GPU length of 270 mm. NVIDIA lists RTX A4000 at 9.5 inches (about 241 mm) long, single slot, 140 W. This appears to fit length-wise; confirm the exact card's dimensions and power connector.
- **Case cooler clearance:** Rosewill lists 117 mm maximum CPU cooler height with its GPU holder installed and 152 mm without the holder. Noctua NH-U9 TR4-SP3 is 125 mm tall and discontinued. Therefore it does **not** fit with the holder installed; it may fit only if the holder is removed, and that configuration needs physical confirmation. Do not order the cooler until this is resolved.
- **CPU:** AMD specifies EPYC 7282 as 16 cores/32 threads, 120W, Socket SP3, eight memory channels, DDR4 up to 3200 MT/s. Confirm the exact H12SSL-i BIOS revision supports the selected CPU before ordering.
- **Memory:** use eight identical ECC Registered RDIMMs. Do not substitute UDIMMs or mix RDIMM/LRDIMM. Check the Supermicro tested memory list for exact module part number, rank and density.
- **Storage:** Samsung 990 PRO is PCIe Gen4. The H12SSL-i has PCIe Gen4 x4 M.2, so this board can use the drive at Gen4 speed if the slot/thermal configuration is correct.
- **Networking:** H12SSL-i has dual 1GbE RJ45, not 10GbE SFP+. The separate PCIe SFP+ NIC, switch and DAC/transceiver must be selected as a compatible set.
- **Power/UPS:** the CP1500PFCLCD is rated 1000W output, but its runtime depends on measured load. Size the PSU and UPS after measuring CPU/GPU/storage/network peak draw.
- **Legacy platform:** the former Gigabyte MZ32-AR0 is marked End of Support by Gigabyte. The H12SSL-i is the current alternative candidate, not a confirmed Amazon purchase.

## Price evidence and $3,000 budget

Recent indexed Amazon price evidence (not a guaranteed live cart quote):
- Rosewill RSV-R4000U: $161.49, price tracker checked Dec 1, 2026.
- Supermicro H12SSL-i: $1,214.43, last seen at Amazon Nov 3, 2026; availability marked unknown.
- Seasonic FOCUS GX-1000: $187.72, price tracker reports in stock at Amazon in a recent check; verify exact model/seller at checkout.
- CyberPower CP1500PFCLCD: $239.95, price tracker checked Dec 3, 2026.
- ARCTIC P12 5-pack: $23.99 at Amazon, checked Dec 3, 2026; this is the 3-pin non-PWM version, so verify header/control needs before buying.
- Samsung 990 PRO 2TB and WD Elements 5TB: Amazon product pages indexed, but the returned page excerpts did not expose reliable current prices.
- No reliable Amazon price/stock was established for EPYC CPU, ECC RDIMMs, RTX A4000, compatible SP3 cooler, 10GbE NIC or DAC.

The H12SSL-i motherboard alone is currently indexed at about $1,214.43, far above the former $500 allocation. With the chassis, PSU, UPS and fan price evidence above, the known tracked components already total about $1,827.58 before CPU, memory, GPU, cooler, storage, NIC, backup and cables. This makes the previous $3,000 estimate highly doubtful. The $3,000 build is not validated.

**Therefore a complete live Amazon cart total cannot yet be honestly calculated.** The former $3,000 line-item budget was a planning allocation, not a verified quote. Do not purchase against it. Motherboard, ECC RDIMM and used workstation GPU prices may materially change the total. The $3,000 cap remains a hard constraint; if compatible parts exceed it, redesign the platform rather than silently substituting incompatible components.

## Source references

- [Supermicro H12SSL-i official specifications](https://www.supermicro.com/en/products/motherboard/H12SSL-i)
- [AMD EPYC 7282 official specifications](https://www.amd.com/en/support/downloads/drivers.html/processors/epyc/epyc-7002-series/amd-epyc-7282.html)
- [NVIDIA RTX A4000 official specifications](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/)
- [Rosewill RSV-R4000U specifications](https://www.rosewill.com/rosewill-rsv-r4000u-black/p/9SIA072GJ92813?seoLink=server-components&seoName=Server+Chassis)
- [Noctua NH-U9 TR4-SP3 specifications](https://www.noctua.at/en/products/nh-u9-tr4-sp3/specifications)

**Purchase status:** no items purchased. Amazon listing, seller, condition, price, tax, shipping and delivery date must be confirmed in the live cart before ordering.

---

# Architecture revision: mini PC + external GPU (2026-12-04)

**This is the preferred replacement for the EPYC 4U rack-server build above.** The user explicitly selected a powerful mini PC with a separate externally connected GPU, not a second GPU server/rack. The older 4U configuration is retained below as historical research only; do not order it as the current design.

## Current Amazon offer snapshot

| Component | Selected candidate | Amazon listing | Observed offer |
|---|---|---|---:|
| Mini PC / host | MINISFORUM M1 Pro, Intel Core Ultra 9 285H, 64GB DDR5, 1TB SSD, native OCuLink PCIe 4.0 x4, 2.5GbE, Wi-Fi 7 | [Amazon B0HK6QTTKH](https://www.amazon.com/dp/B0HK6QTTKH) | $1,479.00; 9 left; seller MINISFORUM US; ships from Amazon |
| External GPU dock | MINISFORUM DEG2, OCuLink + USB4 V2/TB5-compatible dock, supports standard ATX/SFX PSU | [Amazon B0GDY4HZBH](https://www.amazon.com/dp/B0GDY4HZBH) | $247.00; in stock; seller MINISFORUM US; ships from Amazon |
| GPU | ASUS Dual GeForce RTX 5060 Ti 16GB GDDR7 | [Amazon B0F7WB6LSH](https://www.amazon.com/dp/B0F7WB6LSH) | $839.99; featured offer ships from Amazon.com |
| Dock power supply | CORSAIR RM850e (2025), 850W, ATX 3.1, 80 Plus Gold | [Amazon B0DPR86ZC8](https://www.amazon.com/dp/B0DPR86ZC8) | $109.99; in stock; sold and shipped by Amazon.com |

**Observed hardware subtotal: $2,675.98 before tax.** This leaves $324.02 under the $3,000 ceiling before tax, shipping, UPS, and any missing cables/accessories. Treat this as a dated offer snapshot, not a guaranteed checkout total. The mini PC and dock delivery estimate returned as Dec 10, 2026 to the checked destination; verify address and delivery again in the cart.

## Connection and operating notes

- Use **OCuLink**, not Ethernet, for the external GPU connection. Ethernet connects the Neoh server to the LAN/internet; it does not provide a standard external PCIe GPU link.
- The M1 Pro listing states OCuLink is PCIe 4.0 x4, up to 64Gbps. The DEG2 supports OCuLink and USB4 V2/TB5-compatible modes. Prefer OCuLink for the direct GPU link on this host.
- The mini PC listing says its OCuLink port occupies one of its two M.2 2280 PCIe 4.0 SSD slots. That leaves one M.2 slot available for internal expansion; confirm the factory 1TB SSD placement and port-sharing details in the manual before adding storage.
- OCuLink is not hot-swappable. Shut down the host and GPU dock before connecting or disconnecting the OCuLink cable; do not treat it like a live USB plug.
- The GPU is a desktop PCIe x16 card physically installed in the DEG2 dock. The host link is x4, so performance will not equal a full-bandwidth internal x16 desktop slot. Actual impact depends on workload and must be benchmarked.
- The GPU listing specifies a 2.5-slot card, approximately 9 inches long and 4.7 inches wide. The dock's precise maximum card dimensions were not exposed in the returned product details. Confirm clearance and power connector access against the DEG2 manual before purchase.
- The 850W ATX PSU is a separate requirement for the dock; the mini PC's own power adapter does not power the desktop GPU. Confirm the selected PSU's PCIe power cable matches the exact GPU connector. Do not use improvised adapters.
- The RTX 5060 Ti 16GB is a sensible first external GPU under this budget. The 5070 Ti 16GB Amazon offers returned at roughly $1,499-$1,969, which would push this configuration well beyond the $3,000 ceiling.
- The mini PC has 2.5GbE onboard. If Neoh needs 10GbE later, add a compatible external network adapter/switch path only after confirming the required interface and real workload; do not buy a second server solely for GPU hosting.
- This design keeps the existing Neoh architecture: local host runs application orchestration, agents/sessions, database, queues, scheduling and webhooks; ElevenLabs and Plivo remain external integrations. Qwen is not in the current architecture. The GPU is reserved for future local workloads and is not required for the current voice API path.

## Remaining purchase gates

1. Confirm the DEG2's exact GPU length/width/slot clearance and its included OCuLink cable/interface details from the official manual.
2. Confirm the ASUS GPU's exact external power connector and required PSU cable.
3. Confirm the mini PC's factory SSD occupies which M.2 slot and that the OCuLink port does not disable the remaining storage/network feature needed.
4. Confirm live cart total, seller, condition, delivery, tax and return policy for all four items.
5. Decide whether a UPS and external backup drive fit the remaining budget. Do not silently claim either is included in the $2,675.98 subtotal.
6. After assembly, validate BIOS/firmware, OCuLink link stability, GPU driver, temperatures, sustained load, host restarts and backup/restore.

**Purchase status:** no items purchased. This revision supersedes the prior 4U parts table as the active preferred direction, but it is not approval to purchase or a claim that compatibility testing has been completed.


## Follow-up compatibility and protection audit (2026-12-04)

### Confirmed manufacturer specifications

- ASUS official specifications for DUAL-RTX5060TI-O16G: 229 × 120 × 50 mm, 2.5-slot, one 8-pin PCIe power connector, 16GB GDDR7, and 550W recommended system PSU. The selected Corsair 850W supply therefore has substantial headroom; it is retained for future GPU upgrades, not because this GPU requires 850W. [ASUS specifications](https://www.asus.com/us/motherboards-components/graphics-cards/dual/dual-rtx5060ti-o16g/techspec/)
- MINISFORUM DEG2 has a PCIe x16 physical slot, OCuLink PCIe 4.0 x4 interface, ATX 24-pin plus 8-pin power inputs, and includes an OCuLink cable in the package. Its external dimensions are 258.9 × 174.17 × 42.75 mm. [DEG2 official specifications](https://store.minisforum.com/en-os/products/minisforum-deg2-oculink-egpu-dock)
- MINISFORUM's official DEG2 setup guide describes its open-frame design as accommodating full-length desktop graphics cards, including GPUs over 330 mm long and three-to-four slots thick. The selected ASUS card is 229 × 120 × 50 mm and 2.5-slot, so it is within the card class MINISFORUM says the dock supports. **Fit assessment: YES, the ASUS Dual RTX 5060 Ti is expected to fit the DEG2.** The manufacturer does not publish an exact maximum card-size table; allow clearance for the power connector and cable bend, and secure the card using the supplied support bracket. [MINISFORUM DEG2 setup guide](https://store.minisforum.com/blogs/blog/oculink-vs-usb4-egpu) and [DEG2 GPU setup guide](https://store.minisforum.com/blogs/blog/deg2-egpu-setup).
- MINISFORUM M1 Pro official specifications identify the Core Ultra 9 285H, DDR5 support up to 128GB, two M.2 2280 slots in the current product specification, 2.5GbE and native OCuLink. The Amazon product listing says OCuLink occupies one M.2 2280 PCIe 4.0 slot. Confirm the exact SKU's factory SSD and OCuLink adapter arrangement so the 1TB SSD remains installed and remaining storage expansion is understood. [M1 Pro official specifications](https://store.minisforum.com/products/minisforum-m1-pro-285h-mini-pc)

### Updated Amazon offer snapshot and full budget

All offers below were refreshed from Amazon listings, with ZIP 19963 set for offer checks:

| Component | Amazon item | Price | Amazon offer state |
|---|---|---:|---|
| Mini PC | [MINISFORUM M1 Pro, Core Ultra 9 285H, 64GB/1TB, ASIN B0HK6QTTKH](https://www.amazon.com/dp/B0HK6QTTKH) | $1,479.00 | In stock; 9 left; sold by MINISFORUM US, shipped by Amazon |
| eGPU dock | [MINISFORUM DEG2, ASIN B0GDY4HZBH](https://www.amazon.com/dp/B0GDY4HZBH) | $247.00 | In stock; sold by MINISFORUM US, shipped by Amazon |
| GPU | [ASUS Dual RTX 5060 Ti 16GB, ASIN B0F7WB6LSH](https://www.amazon.com/dp/B0F7WB6LSH) | $839.99 | In stock; sold and shipped by Amazon.com; delivery shown Jan 18–19, 2027 |
| Dock PSU | [Corsair RM850e 850W, ASIN B0DPR86ZC8](https://www.amazon.com/dp/B0DPR86ZC8) | $109.99 | In stock; sold and shipped by Amazon.com |
| UPS | [CyberPower CP1000PFCLCD, 1000VA/600W pure sine wave, ASIN B00429N192](https://www.amazon.com/dp/B00429N192) | $180.99 | In stock; sold and shipped by Amazon.com |
| Backup drive | [Seagate 2TB Portable HDD, ASIN B07CRG94G3](https://www.amazon.com/dp/B07CRG94G3) | $129.99 | In stock; sold and shipped by Amazon.com |
| **Observed total** | | **$2,986.96** | Before tax; delivery estimates and offers can change |

The observed subtotal leaves **$13.04** below the $3,000 ceiling before tax. This is a very tight budget and should not be represented as tax-inclusive. The GPU's Amazon delivery estimate is later than the other parts and should be reconfirmed in cart. The UPS is rated 600W; treat it as protection for the mini PC and network gear / orderly shutdown, not guaranteed battery backup for the eGPU at full load. Do not connect the GPU dock to UPS battery outlets unless measured total load and runtime are within the UPS rating.

### Operating details

Use the included OCuLink cable between the M1 Pro and DEG2. OCuLink is not hot-swappable: fully shut down the host and dock before connecting or disconnecting it. Ethernet remains the network connection. The host link is PCIe 4.0 x4, while the dock provides a physical PCIe x16 slot; expect bandwidth below an internal desktop x16 connection and benchmark actual Neoh workloads after assembly.

**Purchase gate:** The GPU fit is supported by MINISFORUM's official open-frame compatibility guidance, and the ASUS power connector is confirmed. The remaining operational check is UPS load/runtime: the 600W UPS should protect the mini PC/network gear for orderly shutdown, not be assumed to support the eGPU at full load. The $2,986.96 observed total excludes tax and leaves almost no contingency.

### Review-room note (joke)

ChatGPT is still giving this parts list the side-eye. Double-check the selections, compatibility, and final checkout total before buying. Bitch ass motherfucker.
