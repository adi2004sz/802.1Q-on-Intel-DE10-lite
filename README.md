# 802.1Q on Intel DE10-Lite

A 4-port IEEE 802.1Q VLAN switch written from scratch in SystemVerilog, structured like the switching ASIC inside a managed Ethernet switch and prototyped on a Terasic DE10-Lite (Intel MAX 10).

> **Status:** milestone 3 of 8. The 4-port switch forwards frames inside their VLAN in simulation. Until MAC learning is added, every frame is flooded to all ports of its VLAN.

## Why "virtual" ports

The DE10-Lite has no Ethernet PHY. The four ports are byte streams inside the FPGA that carry complete Ethernet frames, from destination MAC to FCS. Frames come from one of three places:

| Source | Used for |
|---|---|
| cocotb + Scapy | Simulation, compared against a Python reference model |
| Traffic generators in the FPGA | Full-rate tests on the board |
| PC over the USB-Blaster cable | Sending and capturing individual frames |

No daughter cards or extra boards are needed.

## Features

- 802.1Q tag parsing, insertion and removal (TPID `0x8100`, PCP, DEI, VID)
- Access, trunk and hybrid ports, with a PVID per port
- Ingress filtering and acceptable frame types
- MAC learning and aging, independent per VLAN
- Flooding for unknown unicast, multicast and broadcast
- 4 priority queues per port with strict priority scheduling
- FCS check on ingress, regeneration on egress
- Per-port counters, including a counter for each drop reason

**Not covered:** physical layer, spanning tree, Q-in-Q (`0x88A8`), MVRP, TSN features. This project implements a subset of 802.1Q and makes no conformance claim.

## Architecture

```mermaid
flowchart LR
    RX["RX x4<br/>parse, check FCS, strip tag"] --> BUF["Shared packet buffer"]
    RX --> FWD["Forwarding engine<br/>VLAN + MAC lookup"]
    FWD --> Q["Queues<br/>4 per port"]
    Q --> TX["TX x4<br/>insert tag, add FCS"]
    BUF --> TX
    PC["PC over JTAG"] <--> CSR["Registers and counters"]
    CSR <--> FWD
```

The hardware forwards every frame on its own (data plane). The PC only configures tables and reads counters (control plane).

Details, interfaces and register map: [docs/architecture.md](docs/architecture.md)

## Repository layout

```
rtl/
  common/     shared package, CRC32, FIFO, RAM wrappers
  ingress/    parser, FCS check, tag removal
  switch/     packet buffer, VLAN table, MAC table, queues
  egress/     scheduler, tag insertion, FCS generation
  control/    registers and counters
  test/       traffic generator and checker
  top/        DE10-Lite top level, JTAG bridge (Intel-specific code only here)
tb/           cocotb tests and Python reference model
host/         PC scripts for configuration and frame injection
quartus/      project, pin assignments, timing constraints
asic/         LibreLane configuration and reports
docs/         design documents
```

## Running the tests

Needs Python 3, `make`, `perl` and a C++ compiler, on Linux or WSL. Verilator is installed by pip.

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r tb/requirements.txt
make test
```

## Tools

| Tool | Needed for | Needed from |
|---|---|---|
| Verilator, Python 3, cocotb, Scapy | Simulation | Milestone 1 |
| Quartus Prime Lite 25.1std with MAX 10 support | Building for and programming the board | Milestone 6 |
| LibreLane + sky130 PDK | ASIC area, timing and layout | Milestone 8 |

## Roadmap

| # | Milestone | Done when |
|---|---|---|
| 1 | CRC32 and ingress parser | Scapy frames, tagged and untagged, are parsed correctly and bad FCS is detected |
| 2 | Egress: tag insertion, padding, FCS | A frame sent through ingress and egress matches the Scapy reference |
| 3 | Packet buffer, VLAN table, forwarding | Frames never leave their VLAN in randomized tests |
| 4 | MAC learning and aging | Known unicast reaches exactly one port |
| 5 | Priority queues | High-priority frames overtake low-priority ones under congestion |
| 6 | Generators and checkers on the DE10-Lite | The board runs at full rate with zero checker errors |
| 7 | JTAG control from the PC | A Python script configures VLANs, sends a frame and reads it back |
| 8 | ASIC flow | LibreLane produces a layout, with area and timing reports |
