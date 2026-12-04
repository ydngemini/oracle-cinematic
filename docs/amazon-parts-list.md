# Neoh 4U server: Amazon parts availability and substitute register

**Status checked:** 2026-12-04. This is a sourcing review, not a purchase confirmation. Amazon's product pages block automated live checkout/stock verification in this research environment. Search-indexed Amazon pages provide evidence for a small number of items, but a search result is not a guarantee of current delivery to your address. Open each link and confirm seller, condition, price, shipping, and delivery date before ordering.

**Architecture:** ElevenLabs voice services + Plivo telephony + local 4U server for Neoh orchestration, agent/session management, databases, queues, scheduling, and webhooks. Qwen is not in the current architecture. Keep a GPU in the hardware plan for future local workloads.

## Availability audit and Amazon-only shopping links

| # | Component | Preferred part | Amazon link | Availability evidence | Suitable Amazon-search substitute |
|---:|---|---|---|---|---|
| 1 | 4U chassis | Sliger CX4200a | [Search Amazon](https://www.amazon.com/s?k=Sliger+CX4200a+4U+chassis) | **Not confirmed.** No indexed Amazon offer verified. | [Rosewill RSV-R4000U 4U E-ATX chassis search](https://www.amazon.com/s?k=Rosewill+RSV-R4000U+4U+EATX+server+case). Verify board dimensions, GPU length, PSU and cooler clearance before buying. |
| 2 | Motherboard | Gigabyte MZ32-AR0 Rev. 3.x | [Search Amazon](https://www.amazon.com/s?k=Gigabyte+MZ32-AR0+rev+3.x+motherboard) | **Not confirmed.** Legacy board; Gigabyte marks it End of Support. | [Supermicro H12SSL-i SP3 motherboard search](https://www.amazon.com/s?k=Supermicro+H12SSL-i+SP3+motherboard). Candidate substitute for EPYC 7002/7003; confirm exact CPU support, BIOS, QVL and total price. It is ATX, not E-ATX, and has a different DIMM layout. |
| 3 | CPU | AMD EPYC 7282, 16C/32T, SP3 | [Search Amazon](https://www.amazon.com/s?k=AMD+EPYC+7282+SP3+processor) | **Not confirmed.** No indexed Amazon offer verified. | [EPYC 7002 SP3 processor search](https://www.amazon.com/s?k=AMD+EPYC+7002+SP3+processor). Only substitute a specific CPU after checking motherboard support list and BIOS. |
| 4 | RAM | 128 GB, 8 × 16 GB DDR4-3200 ECC Registered RDIMM | [Search Amazon](https://www.amazon.com/s?k=16GB+DDR4+3200+ECC+Registered+RDIMM+server+memory) | **Not confirmed.** Search-index results found compatible RDIMMs at non-Amazon retailers, not a verified Amazon offer. | [Samsung 16GB DDR4-3200 ECC RDIMM search](https://www.amazon.com/s?k=Samsung+M393A2K40DB3-CWE+16GB+DDR4+3200+RDIMM). Buy eight matching modules only after QVL verification. Do not substitute UDIMM or LRDIMM. |
| 5 | GPU | NVIDIA RTX A4000 16 GB | [Search Amazon](https://www.amazon.com/s?k=NVIDIA+RTX+A4000+16GB+workstation+GPU) | **Not confirmed.** No indexed Amazon offer verified. | [NVIDIA RTX A4000 16GB search](https://www.amazon.com/s?k=PNY+NVIDIA+RTX+A4000+16GB). If unavailable, a different GPU is a design change: recheck dimensions, power, driver support and budget before substituting. |
| 6 | CPU cooler | Noctua NH-U9 TR4-SP3 | [Search Amazon](https://www.amazon.com/s?k=Noctua+NH-U9+TR4-SP3) | **Not confirmed.** | [Socket SP3 CPU cooler search](https://www.amazon.com/s?k=Socket+SP3+EPYC+server+CPU+cooler+4U). Must explicitly support SP3 and fit 4U height. |
| 7 | PSU | 1000 W 80+ Gold ATX, quality brand | [Search Amazon](https://www.amazon.com/s?k=Corsair+RM1000x+1000W+80%2B+Gold+ATX+power+supply) | **Not confirmed.** | [Seasonic Focus/Vertex 1000W Gold search](https://www.amazon.com/s?k=Seasonic+1000W+80%2B+Gold+ATX+power+supply). Verify chassis depth, GPU power connector and measured load. |
| 8 | Primary SSD | Samsung 990 PRO 2 TB NVMe M.2 2280 | [Amazon product page](https://www.amazon.com/dp/B0B9C4DKKG) | **Indexed Amazon product page found**, with 2 TB capacity and purchase options in the indexed page. Live price/delivery still needs checkout confirmation. | [WD Black SN850X 2TB search](https://www.amazon.com/s?k=WD+Black+SN850X+2TB+NVMe). Gen4 drive operates at board's Gen3 M.2 speed. |
| 9 | Network card | Mellanox/NVIDIA ConnectX-4 Lx 10GbE SFP+ PCIe | [Search Amazon](https://www.amazon.com/s?k=Mellanox+ConnectX-4+Lx+10GbE+SFP%2B+PCIe+NIC) | **Not confirmed.** | [Intel X520-DA2 10GbE SFP+ search](https://www.amazon.com/s?k=Intel+X520-DA2+10GbE+SFP%2B+PCIe+NIC). Candidate only; verify genuine card, Linux driver, bracket, PCIe slot and optics/DAC compatibility. |
| 10 | UPS | CyberPower CP1500PFCLCD, 1500 VA / 1000 W | [Search Amazon](https://www.amazon.com/s?k=CyberPower+CP1500PFCLCD) | **Not confirmed as a live offer.** Amazon search link is available, but no live checkout check. | [APC Back-UPS Pro 1500VA search](https://www.amazon.com/s?k=APC+Back-UPS+Pro+1500VA). Verify pure-sine output, watt rating, plug type and measured runtime. |
| 11 | Backup drive | 4 TB external USB drive | [WD Elements 5TB Amazon product page](https://www.amazon.com/dp/B07X41PWTY) | **Indexed Amazon product page found** for WD Elements 5 TB, a suitable capacity substitute. Live price/delivery still needs checkout confirmation. | [Seagate 5TB portable drive search](https://www.amazon.com/s?k=Seagate+5TB+portable+external+hard+drive). Maintain a second isolated/off-site backup copy. |
| 12 | Chassis fans | 120 mm PWM fans, quantity based on case layout | [Search Amazon](https://www.amazon.com/s?k=Noctua+120mm+PWM+case+fan) | **Not confirmed.** | [Arctic P12 PWM 120mm fan search](https://www.amazon.com/s?k=ARCTIC+P12+PWM+120mm+fan). Confirm case fan mounts and airflow direction. |
| 13 | SFP+ cable | DAC cable matched to NIC and switch | [Search Amazon](https://www.amazon.com/s?k=10GbE+SFP%2B+DAC+cable) | **Not confirmed.** | [10Gtek SFP+ DAC search](https://www.amazon.com/s?k=10Gtek+SFP%2B+DAC+cable). Match cable length and compatibility to both NIC and switch. |
| 14 | Small accessories | Thermal paste, cable ties, screws, rails/cable management | [Search Amazon](https://www.amazon.com/s?k=server+rackmount+build+accessories) | **Not confirmed as a complete bundle.** | Buy only after chassis and rack depth are finalized. |

## What the availability check actually establishes

- Amazon-indexed product pages were found for the Samsung 990 PRO 2 TB SSD and WD Elements 5 TB portable drive. The WD 5 TB model is a capacity substitute for the originally planned 4 TB backup drive.
- For the chassis, motherboard, CPU, RAM, GPU, cooler, PSU, NIC, UPS, fans and cables, this check did **not** establish a currently purchasable Amazon offer. Amazon blocks automated access to its pages here, so I cannot honestly mark those items in stock or promise delivery.
- The Rosewill RSV-R4000U chassis and Supermicro H12SSL-i motherboard are candidate substitutes to investigate, not confirmed Amazon inventory. The H12SSL-i is an SP3 board candidate, but its Amazon price and availability are unverified and it may exceed the original motherboard allocation substantially.
- No purchase has been made and no cart has been checked out.

## Compatibility gates before any order

1. Confirm the exact board model, revision and BIOS support for the selected EPYC CPU.
2. Confirm the memory QVL and buy eight matching ECC Registered RDIMMs. RDIMM, LRDIMM and UDIMM are not interchangeable.
3. Confirm the chassis supports the motherboard form factor, PSU dimensions, CPU cooler height, GPU dimensions and required airflow.
4. Confirm GPU power connectors and calculate worst-case system draw before selecting PSU and UPS.
5. Confirm NIC chipset/driver, SFP+ module or DAC, and switch compatibility as one package.
6. Confirm the board's M.2 link speed. The planned MZ32-AR0 configuration uses PCIe Gen3 M.2, so a Gen4 SSD will negotiate down.
7. Confirm each Amazon listing's seller, new/used condition, warranty, return policy, shipping cost, tax and delivery estimate at checkout.

## Budget warning

The previous $3,000 line-item budget is a **planning allocation only**, not a verified build quote. The motherboard substitute may be far above the old $500 allocation, and server ECC RDIMMs, used EPYC CPUs and workstation GPUs can vary sharply in price. Do not claim this exact configuration is available for $3,000 until the complete Amazon cart is priced and compatibility-checked. If the substitute platform exceeds the cap, pause and redesign the platform rather than silently swapping incompatible parts.

## Technical references

- [Gigabyte MZ32-AR0 Rev. 3.x specifications](https://www.gigabyte.com/us/Enterprise/Server-Motherboard/MZ32-AR0-rev-3x)
- [Supermicro H12SSL-i product page](https://www.supermicro.com/en/products/motherboard/H12SSL-i)
- [Sliger CX4200a specifications](https://www.sliger.com/products/cx4200a/)
- [AMD EPYC 7282 specifications](https://www.amd.com/en/products/cpu/amd-epyc-7282)
