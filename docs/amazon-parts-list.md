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