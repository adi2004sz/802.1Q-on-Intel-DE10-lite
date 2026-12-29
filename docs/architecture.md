# Architecture

This document fixes the design decisions and module interfaces before any RTL is written. If the code and this document disagree, one of them has a bug.

## 1. Overview

The switch is **store-and-forward** with a **shared packet buffer**. A frame is written to memory once, whatever its number of destinations. Only small descriptors move through the queues.

```mermaid
flowchart LR
    subgraph DP["Data plane"]
        RX["ingress x4"] -->|frame data| BUF["packet_buffer"]
        RX -->|metadata| FWD["forwarding"]
        VT["vlan_table"] <--> FWD
        MT["mac_table"] <--> FWD
        FWD -->|slot id| Q["egress_queues"]
        Q --> TX["egress x4"]
        BUF -->|frame data| TX
    end
    subgraph CP["Control plane"]
        JTAG["jtag_bridge"] <--> CSR["csr"]
    end
    CSR --> VT
    CSR --> FWD
    DP -->|events| CSR
```

### Life of a frame

1. **Ingress** receives bytes, checks FCS and length, removes the tag if there is one, and writes the frame to a free buffer slot.
2. After the last byte, ingress sends the frame's metadata to **forwarding**.
3. **Forwarding** picks the VLAN, applies the filters, learns the source MAC, looks up the destination and produces a mask of egress ports.
4. The slot id is pushed into one queue for each destination port.
5. **Egress** picks the highest-priority queue, reads the slot, inserts a tag if required, pads and appends a new FCS.
6. When the last destination has sent the frame, the slot is released.

Waiting for the end of the frame adds latency, but corrupted frames are then never forwarded and never teach the switch a wrong MAC address.

## 2. Main parameters

| Parameter | FPGA | ASIC (starting point) | Meaning |
|---|---|---|---|
| `NUM_PORTS` | 4 | 4 | Virtual ports (fixed, see section 3) |
| `NUM_TC` | 4 | 2 | Priority queues per port |
| `NUM_SLOTS` | 32 | 8 | Frames the buffer can hold. At least 2 per port are needed for full rate: one being received, one being sent |
| `SLOT_BYTES` | 2048 | 256 | Slot size, which limits the frame length |
| `VLAN_ENTRIES` | 4096 | 16 | VIDs from 0 to N-1 are usable; higher VIDs have no members |
| `MAC_SETS` x `MAC_WAYS` | 256 x 4 | 4 x 4 | MAC table size |

The ASIC values are small because, without SRAM macros, every memory bit becomes a flip-flop.

## 3. Clock, reset and throughput

- One 50 MHz clock for the whole core. JTAG has its own clock, and the crossing is handled inside `jtag_bridge`.
- Reset `rst_n` is active low, asserted asynchronously and released synchronously.
- Each port carries 1 byte per cycle: **400 Mbit/s per port, 1.6 Gbit/s in total**.
- Ports keep at least 20 idle cycles between frames, equal to Ethernet's 8-byte preamble and 12-byte gap.

**Lookup budget.** The smallest frame takes 64 + 20 = 84 cycles. Four ports share one forwarding engine, so it must finish a frame every 84 / 4 = **21 cycles**. Without MAC lookup it takes 3 cycles, plus up to 3 to find the next waiting port.

**Buffer bandwidth.** The buffer is 32 bits wide with one write port and one read port. Each switch port owns every fourth cycle, for both writes and reads. That gives each port 4 bytes every 4 cycles, which is exactly its line rate, so no arbiter is needed.

## 4. Interfaces

All types live in `rtl/common/switch_pkg.sv`.

### Port stream

| Signal | Width | Description |
|---|---|---|
| `valid` | 1 | `data` is valid in this cycle |
| `data` | 8 | Frame byte, in transmission order |
| `last` | 1 | Last byte of the frame (last FCS byte) |

There is no `ready`: a real Ethernet receiver cannot pause the wire. If no slot is free, the frame is dropped and counted. `valid` stays high from the first to the last byte.

### Frame metadata (ingress to forwarding)

| Field | Width | Description |
|---|---|---|
| `slot` | 5 | Buffer slot holding the frame |
| `len` | 11 | Stored length, without tag and FCS |
| `src_port` | 2 | Ingress port |
| `dst_mac`, `src_mac` | 48 + 48 | Addresses |
| `has_tag` | 1 | The frame arrived with an 802.1Q tag |
| `vid` | 12 | VID from the tag |
| `pcp`, `dei` | 3 + 1 | Priority and drop-eligible bits from the tag |

Handshake: `valid` / `ready`. Each port stores its request, because the next frame can overwrite the parser fields before the request is served. Frames that fail the FCS or length check never reach this interface, and ingress reuses their slot for the next frame.

### Register bus

| Signal | Width | Description |
|---|---|---|
| `req`, `we` | 1 + 1 | Request, and write enable |
| `addr` | 16 | Byte address, 32-bit aligned |
| `wdata`, `rdata` | 32 + 32 | Data |
| `ack` | 1 | Request completed; `rdata` is valid |

### Switch configuration

Until the register block exists, `vlan_switch` takes its configuration as plain inputs: `port_cfg` for each port, `queue_limit`, and a write port for the VLAN table. A port that is enabled or disabled in the middle of a frame changes state at the next frame. After reset, frames are ignored until the VLAN table is cleared (`init_done`).

## 5. Ingress

- **Stored format:** frames are always stored *without* tag and *without* FCS. VID, PCP and DEI travel as metadata, so the rest of the switch handles a single format.
- A 4-byte delay line lets the parser remove the tag and the FCS while bytes are streaming.
- **Valid length**, including FCS: 64 to 1518 bytes untagged, 64 to 1522 bytes tagged.
- A frame with both a bad length and a bad FCS counts only as `DROP_LENGTH`.
- Only the outer `0x8100` tag is parsed. Any other EtherType is treated as untagged payload.

## 6. Forwarding

Steps run in this order. The first failing check drops the frame and increments one counter.

| Step | Rule | Drop reason |
|---|---|---|
| 1. Reserved address | Destination `01:80:C2:00:00:00` to `0F` is never forwarded | `RESERVED_DA` |
| 2. Frame type | Port accepts: all / only VLAN-tagged / only untagged and priority-tagged | `FRAME_TYPE` |
| 3. Classification | Untagged or VID 0: use the port's PVID. VID 4095 is invalid | `VLAN` |
| 4. Ingress filter | The ingress port must be a member of the VLAN | `VLAN` |
| 5. Learning | Store (VID, source MAC) -> port, unless the source is a group address | - |
| 6. Lookup | Find (VID, destination MAC). A miss or a group address floods the VLAN | - |
| 7. Egress mask | Result AND VLAN members AND NOT ingress port | `NO_DEST` if empty |

A priority-tagged frame (VID 0) keeps its own PCP. An untagged frame gets the port's default PCP.

### VLAN table

Indexed directly by VID. Each entry holds `members[3:0]` and `untagged[3:0]`. A VLAN with no members does not exist.

| Port role | Configuration |
|---|---|
| Access, VLAN 10 | PVID = 10, member and untagged in VLAN 10 |
| Trunk, VLANs 10 and 20 | Member and tagged in both, accepts only tagged frames |

### MAC table

- 4-way set associative, 1024 entries, indexed by a hash of {VID, MAC}.
- Entry (64 bits): `valid`, `recent`, `port[1:0]`, `vid[11:0]`, `mac[47:0]`.
- Including the VID in the key gives **independent VLAN learning**: the same MAC can sit on different ports in different VLANs.
- **Replacement:** an existing entry is updated, otherwise a free way is used, otherwise a way is replaced round-robin.
- **Aging:** learning sets `recent`. A periodic sweep clears it, and removes entries where it is already clear. With a 150 s sweep, an idle entry disappears after 150 to 300 s.

## 7. Buffer and queues

- Every ingress port keeps one free slot reserved, so a new frame never waits for a slot. A replacement is ready within 4 cycles, if any slot is free. If the port has no slot when a frame starts, the whole frame is dropped (`NO_BUFFER`).
- Each slot has a `pending[3:0]` mask with one bit per destination. Egress clears its own bit, and the slot is free when the mask reaches zero. Unlike a reference counter, this needs no arbitration when two ports finish in the same cycle.
- Traffic class comes from a configurable PCP map. The default is `TC = PCP >> 1`.
- The frame memory is written in 32-bit words. A partial last word is completed with filler bytes, which fits in the gap between frames.
- For each egress port, the reader fetches 4 words ahead. The first byte is available at most 6 cycles after a slot is selected, and the bytes then flow without pauses.
- A queue entry holds the slot, the stored length, the tag value and whether to insert the tag (33 bits). Egress needs no other table.
- A queue at its configured limit drops new frames for that port only (`QUEUE_FULL`). This stops one congested port from taking the whole buffer.
- Scheduling is strict priority, so low classes can starve under constant high-priority load. Weighted scheduling is a possible extension.

## 8. Egress

- If the port is tagged for the frame's VLAN, 4 bytes are inserted after the source MAC: `0x8100`, then {PCP, DEI, VID}.
- Removing a tag can leave a 64-byte frame at only 60 bytes. Egress pads with zeros back to the 64-byte minimum.
- FCS is always recalculated.
- The framer keeps exactly 20 idle cycles between queued frames.

**Framer interface**

| Signal | Width | Description |
|---|---|---|
| `start`, `ready` | 1 + 1 | A frame is accepted when both are high |
| `len` | 11 | Stored length, without tag and FCS |
| `add_tag`, `tci` | 1 + 16 | Whether to insert a tag, and {PCP, DEI, VID} |
| `rd_data`, `rd_en` | 8 + 1 | `rd_data` always shows the next stored byte; `rd_en` consumes it |

Once a frame has started, its bytes must arrive without pauses, so the buffer reader has to fetch ahead.

## 9. Register map

| Address | Content |
|---|---|
| `0x0000` | ID and version (read only) |
| `0x0008` | Control: switch enable, flush MAC table |
| `0x000C` | Status: initialization done, free slots |
| `0x0010` | Aging period |
| `0x0014` | PCP to traffic class map |
| `0x0018` | Queue limit |
| `0x0100 + 0x20*p` | Port `p`: enable, PVID, default PCP, accepted frame types |
| `0x1000 + 0x40*p` | Port `p` counters (read only) |
| `0x4000` - `0x7FFC` | VLAN table, one word per VID |
| `0x8000` - `0x8FFC` | Test block: generators, checkers, frame injection and capture |

Counters are 32-bit and wrap around.

| Offset | Counter | Counted on |
|---|---|---|
| `0x00` | `RX_OK` | Ingress port |
| `0x04` | `TX_OK` | Egress port |
| `0x08` | `DROP_FCS` | Ingress port |
| `0x0C` | `DROP_LENGTH` | Ingress port |
| `0x10` | `DROP_NO_BUFFER` | Ingress port |
| `0x14` | `DROP_RESERVED_DA` | Ingress port |
| `0x18` | `DROP_FRAME_TYPE` | Ingress port |
| `0x1C` | `DROP_VLAN` | Ingress port |
| `0x20` | `DROP_NO_DEST` | Ingress port |
| `0x24` | `DROP_QUEUE_FULL` | Egress port |

## 10. FPGA memory budget

The MAX 10 10M50 has 182 M9K blocks (1638 Kbit). These are estimates, to be replaced by Quartus results.

| Block | Organization | M9K |
|---|---|---|
| Packet buffer | 16384 x 32 | 64 |
| VLAN table | 4096 x 8 | 4 |
| MAC table | 4 ways of 256 x 64 | 8 |
| Queues | 4 ports of 128 x 33 | 4 |
| JTAG injection and capture | 2 buffers of 2048 x 8 | 4 |
| **Total** | | **84 (46%)** |

The remaining blocks are available for Signal Tap.

## 11. Rules for portable RTL

The same core must build in Verilator, Quartus and an open-source ASIC flow.

- Intel IP and primitives appear only in `rtl/top/`.
- Memories are instantiated only through wrappers in `rtl/common/`, with synchronous read.
- No memory relies on initial contents. A state machine clears the tables after reset, because SRAM in an ASIC powers up with random data.
- Yosys reads the RTL through its `read_slang` frontend. The built-in Verilog frontend mishandles arrays of packed structs.
- Package names are written in full (`switch_pkg::name`), so every name shows where it comes from.
- Allowed SystemVerilog: `logic`, `always_ff`, `always_comb`, packages, enums, packed structs, parameters. No `interface`, classes or `initial` blocks in RTL.

## 12. Verification

**Reference model.** A short Python model of the switch takes the same frames and configuration as the RTL and predicts the output of each port. Tests compare the two.

| Level | What is tested |
|---|---|
| Module | CRC32 against known values, parser, tag insertion, MAC table collisions |
| Switch, directed | Access to trunk, VID 0, VID 4095, wrong VLAN, bad FCS, minimum and maximum length |
| Switch, random | Random VLAN configurations and traffic, compared with the model |
| Board | Generators send numbered frames; checkers report loss, corruption and VLAN leaks |

Properties that must always hold:

1. A frame never leaves through a port outside its VLAN.
2. A frame never returns to the port it came from.
3. Every frame sent out has a valid FCS and at least 64 bytes.
4. When traffic stops, every slot is either free or reserved by an ingress port.

## 13. Open questions

- Does the design meet 50 MHz on speed grade C7 without extra pipeline stages?
- Is Virtual JTAG enough for frame injection, or is a JTAG-to-Avalon bridge simpler?
- ASIC version: flip-flop memories, or sky130 SRAM macros?
