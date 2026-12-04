# Neoh 4U server: Amazon-linked parts list

**Status:** planning BOM only. No component is confirmed purchased, in stock, or validated as a complete assembly. Every shopping link below points to Amazon.com, usually an Amazon search page. Search results are not guarantees of stock, seller quality, or exact SKU availability.

**Current architecture:** ElevenLabs provides voice services; Plivo provides telephony; the local 4U server runs Neoh's application orchestration, agent/session management, database, queues, scheduling, and webhooks. Qwen is not in the current architecture. Keep the GPU in the budget as reserved capacity for future local workloads.

## Parts list

| # | Part | Target specification | Amazon link | Budget allocation |
|---:|---|---|---|---:|
| 1 | 4U chassis | Sliger CX4200a; E-ATX/SSI-EEB, ATX PSU, 8 PCIe slots, up to 450 mm GPU length / 158 mm GPU height | [Amazon search](https://www.amazon.com/s?k=Sliger+CX4200a+4U+chassis) | $289 |
| 2 | Motherboard | Gigabyte MZ32-AR0 Rev. 3.x; SP3; EPYC 7002/7003; E-ATX; 16 DDR4 RDIMM/LRDIMM slots; 8-channel | [Amazon search](https://www.amazon.com/s?k=Gigabyte+MZ32-AR0+rev+3.x+motherboard) | $500 |
| 3 | CPU | AMD EPYC 7282, 16 cores / 32 threads, Socket SP3 | [Amazon search](https://www.amazon.com/s?k=AMD+EPYC+7282+SP3+processor) | $150 |
| 4 | RAM | 128 GB total, 8 × 16 GB DDR4-3200 ECC Registered RDIMM; matched modules; verify exact SKU against motherboard QVL | [Amazon search](https://www.amazon.com/s?k=16GB+DDR4+3200+ECC+Registered+RDIMM+server+memory) | $450 |
| 5 | GPU | NVIDIA RTX A4000 16 GB workstation GPU; retained for future local workloads | [Amazon search](https://www.amazon.com/s?k=NVIDIA+RTX+A4000+16GB+workstation+GPU) | $750 |
| 6 | CPU cooler | Noctua NH-U9 TR4-SP3 or another confirmed Socket SP3 cooler; verify thermal rating and clearance | [Amazon search](https://www.amazon.com/s?k=Noctua+NH-U9+TR4-SP3) | $90 |
| 7 | PSU | Quality 1000 W 80+ Gold ATX power supply; verify dimensions and GPU cabling | [Amazon search](https://www.amazon.com/s?k=Corsair+Seasonic+1000W+80%2B+Gold+ATX+power+supply) | $180 |
| 8 | Primary SSD | 2 TB M.2 2280 NVMe; Gen4 drive will run at the board's Gen3 M.2 link speed | [Samsung 990 PRO 2TB](https://www.amazon.com/dp/B0B9C4DKKG) | $120 |
| 9 | Network card | PCIe 10GbE SFP+ NIC; ConnectX-4 Lx or equivalent; verify Linux driver and PCIe slot compatibility | [Amazon search](https://www.amazon.com/s?k=Mellanox+ConnectX-4+Lx+10GbE+SFP%2B+PCIe+NIC) | $60 |
| 10 | UPS | CyberPower CP1500PFCLCD, 1500 VA / 1000 W; verify runtime against measured load | [Amazon search](https://www.amazon.com/s?k=CyberPower+CP1500PFCLCD) | $150 |
| 11 | Backup drive | 4 TB external USB hard drive; maintain an additional isolated/off-site backup copy | [Amazon search](https://www.amazon.com/s?k=4TB+external+USB+hard+drive) | $100 |
| 12 | Chassis fans | 120 mm PWM fans; quantity and airflow direction finalized after chassis inspection | [Amazon search](https://www.amazon.com/s?k=120mm+PWM+case+fans) | Included below |
| 13 | SFP+ cable | DAC cable or optics matched to the NIC and switch; select only after switch/topology is known | [Amazon search](https://www.amazon.com/s?k=10GbE+SFP%2B+DAC+cable) | Included below |
| 14 | Miscellaneous | Thermal paste if needed, cabling, screws, rails and cable management | [Amazon search](https://www.amazon.com/s?k=server+rackmount+build+accessories) | $61 |

**Planning allocation total: $3,000.** These are carried-forward budget targets, not live Amazon prices or a verified checkout total. Tax, shipping, stock, and seller pricing can change.

## Compatibility and buying gates

- **Motherboard lifecycle:** Gigabyte's official product page marks the MZ32-AR0 End of Support. Treat this as a legacy-platform purchase. Confirm board revision, BIOS availability, seller return policy, and repair/replacement options before buying.
- **CPU/BIOS:** verify EPYC 7282 support for the exact board revision and installed BIOS.
- **Memory:** use ECC Registered RDIMMs, not unbuffered UDIMMs. Populate eight channels symmetrically and check each module part number against the QVL. Never mix RDIMM and LRDIMM.
- **Chassis:** verify 305 × 330 mm E-ATX board fit, PSU depth, cooler height, GPU dimensions, slot position, and airflow. Amazon availability for the exact CX4200a has not been confirmed.
- **GPU:** check exact card dimensions, power connector, condition, seller, and warranty. Used/refurbished is not equivalent to new with manufacturer warranty.
- **Cooling:** cooler must explicitly support Socket SP3 and the CPU's thermal envelope.
- **Power:** 1000 W is a planning target, not a completed power calculation. Validate peak draw, connectors, PSU depth, and UPS runtime.
- **Networking:** motherboard onboard LAN is 1GbE. 10GbE SFP+ requires the separate NIC plus a compatible switch and DAC/optics.
- **Storage:** board M.2 slots are PCIe Gen3 x4, so a Gen4 SSD will negotiate down.
- **Amazon-only rule:** if Amazon has no suitable exact listing, mark that part blocked. Do not silently substitute an incompatible part or buy from another retailer.

## Technical references (not shopping links)

- [Gigabyte MZ32-AR0 Rev. 3.x specifications](https://www.gigabyte.com/us/Enterprise/Server-Motherboard/MZ32-AR0-rev-3x)
- [Gigabyte MZ32-AR0 manual](https://download.gigabyte.com/FileList/Manual/server_manual_MZ32-AR0_e_v10.pdf)
- [Sliger CX4200a specifications](https://www.sliger.com/products/cx4200a/)
- [AMD EPYC 7282 specifications](https://www.amd.com/en/products/cpu/amd-epyc-7282)

**Purchase status:** nothing here is marked purchased. Before ordering, verify exact SKUs, Amazon sellers, current prices, and compatibility; keep the final checkout total at or below $3,000. If the legacy motherboard or chassis cannot be sourced safely on Amazon, stop and revise the platform rather than forcing the list.
