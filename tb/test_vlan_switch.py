import random
from collections import Counter

import cocotb
from cocotb.triggers import Combine, FallingEdge, ReadOnly
from frames import IDLE, Lanes, frame, lane, reset
from model import Accept, Port, SwitchModel, Vlan

PORTS = range(4)
FWD_REASONS = ["reserved_da", "frame_type", "vlan", "no_dest"]


def mac(port):
    return f"02:00:00:00:00:0{port}"


def port_mask(ports):
    return sum(1 << p for p in ports)


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.rx_valid, self.rx_data, self.rx_last = Lanes(dut.rx_valid), Lanes(dut.rx_data), Lanes(dut.rx_last)
        self.num_slots = dut.NUM_SLOTS.value.to_unsigned()
        self.vlan_entries = dut.VLAN_ENTRIES.value.to_unsigned()
        self.max_frame = min(1518, dut.SLOT_BYTES.value.to_unsigned())
        dut.queue_limit.value = self.num_slots
        dut.port_cfg.value = dut.vlan_we.value = 0
        self.vids = set()
        self.clear()

    def clear(self):
        self.sent = {p: [] for p in PORTS}  # egress port -> frames
        self.drops = Counter()  # (ingress port, reason) -> frames

    async def cycles(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.clk)

    async def configure(self, ports, vlans):
        value = 0
        for port in reversed(ports):
            value = value << 18 | port.enable << 17 | port.accept << 15 | port.pcp << 12 | port.pvid
        self.dut.port_cfg.value = value
        for vid in self.vids - vlans.keys():
            await self.write_vlan(vid, Vlan(set(), set()))
        for vid, vlan in vlans.items():
            await self.write_vlan(vid, vlan)
        self.vids = set(vlans)
        self.model = SwitchModel(ports, vlans, self.max_frame)

    async def write_vlan(self, vid, vlan):
        self.dut.vlan_we.value = 1
        self.dut.vlan_vid.value = vid
        self.dut.vlan_entry.value = port_mask(vlan.members) << 4 | port_mask(vlan.untagged)
        await self.cycles(1)
        self.dut.vlan_we.value = 0

    async def send(self, port, raw, idle=IDLE):
        for i, byte in enumerate(raw):
            self.rx_valid[port], self.rx_data[port], self.rx_last[port] = 1, byte, i == len(raw) - 1
            await self.cycles(1)
        self.rx_valid[port] = self.rx_last[port] = 0
        await self.cycles(idle)

    async def monitor(self):
        current = {p: bytearray() for p in PORTS}
        dut = self.dut
        per_port = {
            "length": dut.drop_length,
            "fcs": dut.drop_fcs,
            "no_buffer": dut.drop_no_buffer,
            "queue_full": dut.drop_queue_full,
        }
        while True:
            await FallingEdge(dut.clk)
            await ReadOnly()
            valid, last = dut.tx_valid.value.to_unsigned(), dut.tx_last.value.to_unsigned()
            for p in PORTS:
                if valid >> p & 1:
                    current[p].append(lane(dut.tx_data, p))
                    if last >> p & 1:
                        self.sent[p].append(bytes(current[p]))
                        current[p].clear()
                else:
                    assert not current[p], f"pause inside a frame on port {p}"
            for reason, signal in per_port.items():
                if signal.value.to_unsigned():
                    self.drops.update((p, reason) for p in PORTS if lane(signal, p))
            if dut.drop_fwd.value == 1:
                reason = FWD_REASONS[dut.drop_fwd_reason.value.to_unsigned()]
                self.drops[dut.drop_fwd_port.value.to_unsigned(), reason] += 1

    async def drain(self):
        """Waits until nothing moves, then checks that no slot was lost."""
        idle = 0
        while idle < 100:
            await self.cycles(1)
            idle = 0 if self.dut.tx_valid.value.to_unsigned() else idle + 1
        assert self.dut.free_slots.value.to_unsigned() == self.num_slots - 4

    async def run(self, traffic, idle=IDLE):
        """traffic: {ingress port: frames}. Returns what the model expects."""
        self.clear()

        async def source(port, frames):
            for raw in frames:
                await self.send(port, raw, idle() if callable(idle) else idle)

        await Combine(*[cocotb.start_soon(source(p, f)) for p, f in traffic.items()])
        await self.drain()

        sent, drops = {p: {} for p in PORTS}, Counter()
        for src, frames in traffic.items():
            for raw in frames:
                reason, out = self.model.forward(src, raw)
                if reason:
                    drops[src, reason] += 1
                for dst, result in out.items():
                    sent[dst].setdefault(src, []).append(result)
        return sent, drops

    def received(self, dst):
        """Frames sent by an egress port, grouped by ingress port (last byte of the source MAC)."""
        groups = {}
        for raw in self.sent[dst]:
            groups.setdefault(raw[11], []).append(raw)
        return groups

    async def check(self, traffic, idle=IDLE):
        """Runs traffic that must match the model exactly."""
        sent, drops = await self.run(traffic, idle)
        assert self.drops == drops
        for p in PORTS:
            assert self.received(p) == sent[p], f"egress port {p}"
        return drops


async def start(dut, ports, vlans):
    bench = Bench(dut)
    await reset(dut)
    while dut.init_done.value != 1:
        await FallingEdge(dut.clk)
    cocotb.start_soon(bench.monitor())
    await bench.configure(ports, vlans)
    return bench


# Ports 0 and 1: access VLAN 10. Port 2: access VLAN 11. Port 3: trunk.
OFFICE_PORTS = [Port(10, 3), Port(10), Port(11), Port(1, accept=Accept.TAGGED)]
OFFICE_VLANS = {10: Vlan({0, 1, 3}, {0, 1}), 11: Vlan({2, 3}, {2})}


@cocotb.test()
async def access_and_trunk(dut):
    b = await start(dut, OFFICE_PORTS, OFFICE_VLANS)
    await b.check({0: [frame(100, src=mac(0))]})
    assert [len(b.sent[p]) for p in PORTS] == [0, 1, 0, 1]
    assert b.sent[3][0][12:16] == bytes.fromhex("8100600a")  # PCP 3, VID 10

    await b.check({3: [frame(100, (5, 0, 11), src=mac(3))]})
    assert [len(b.sent[p]) for p in PORTS] == [0, 0, 1, 0]


@cocotb.test()
async def every_drop_reason(dut):
    b = await start(dut, OFFICE_PORTS, OFFICE_VLANS)
    bad_fcs = bytearray(frame(src=mac(0)))
    bad_fcs[-1] ^= 1
    drops = await b.check(
        {
            0: [
                frame(63, src=mac(0)),
                bytes(bad_fcs),
                frame(dst="01:80:c2:00:00:00", src=mac(0)),
                frame(dst="01:80:c2:00:00:0f", src=mac(0)),
                frame(dst="01:80:c2:00:00:10", src=mac(0)),  # not reserved
                frame(tag=(0, 0, 11), src=mac(0)),  # not a member
                frame(tag=(0, 0, 4095), src=mac(0)),
            ],
            3: [frame(src=mac(3)), frame(tag=(6, 0, 0), src=mac(3)), frame(tag=(0, 0, 12), src=mac(3))],
        }
    )
    assert drops == {
        (0, "length"): 1,
        (0, "fcs"): 1,
        (0, "reserved_da"): 2,
        (0, "vlan"): 2,
        (3, "frame_type"): 2,
        (3, "vlan"): 1,
    }


@cocotb.test()
async def vid_4095_is_never_forwarded(dut):
    """Even if the table is configured for it."""
    b = await start(dut, OFFICE_PORTS, {4095: Vlan({0, 1}, set())})
    assert await b.check({0: [frame(tag=(0, 0, 4095), src=mac(0))]}) == {(0, "vlan"): 1}


@cocotb.test()
async def priority_tagged_frame_keeps_its_pcp(dut):
    b = await start(dut, OFFICE_PORTS, OFFICE_VLANS)
    await b.check({0: [frame(tag=(6, 1, 0), src=mac(0))]})
    assert b.sent[3][0][14:16] == bytes.fromhex("d00a")  # PCP 6, DEI 1, VID 10


@cocotb.test()
async def disabled_port_is_silent(dut):
    ports = [Port(10), Port(10, enable=False), Port(10), Port(10)]
    b = await start(dut, ports, {10: Vlan(set(PORTS), set(PORTS)), 11: Vlan({0, 1}, set())})
    drops = await b.check({p: [frame(src=mac(p))] for p in PORTS} | {0: [frame(tag=(0, 0, 11), src=mac(0))]})
    assert drops == {(0, "no_dest"): 1}
    assert not b.sent[1]


@cocotb.test()
async def enable_takes_effect_at_frame_boundaries(dut):
    vlans = {10: Vlan({0, 1}, {0, 1})}
    on, off = [Port(10)] * 4, [Port(10, enable=False), *[Port(10)] * 3]
    b = await start(dut, on, vlans)
    for before, after, forwarded in ((off, on, 0), (on, off, 1)):
        await b.configure(before, vlans)
        b.clear()
        sending = cocotb.start_soon(b.send(0, frame(100, src=mac(0))))
        await b.cycles(30)
        await b.configure(after, vlans)
        await sending
        await b.drain()
        assert len(b.sent[1]) == forwarded and not b.drops


@cocotb.test()
async def queue_limit_is_exact(dut):
    """While port 3 sends a long frame, two more arrive for it."""
    ports = [Port(10), Port(11), Port(12), Port(1)]
    b = await start(dut, ports, {10 + p: Vlan({p, 3}, {3}) for p in range(3)})
    for limit, dropped in ((1, 1), (2, 0)):
        dut.queue_limit.value = limit
        b.clear()
        await b.send(0, frame(200, src=mac(0)))
        await Combine(*[cocotb.start_soon(b.send(p, frame(64, src=mac(p)))) for p in (1, 2)])
        await b.drain()
        assert sum(b.drops.values()) == dropped
        assert len(b.sent[3]) == 3 - dropped


@cocotb.test()
async def full_rate_on_all_ports(dut):
    """Minimum frames with minimum gaps on all ports at once: nothing may be lost."""
    ports = [Port(10), Port(10), Port(11), Port(11)]
    b = await start(dut, ports, {10: Vlan({0, 1}, {0, 1}), 11: Vlan({2, 3}, {2, 3})})
    drops = await b.check({p: [frame(src=mac(p)) for _ in range(100)] for p in PORTS})
    assert not drops


@cocotb.test()
async def congestion_loses_only_counted_frames(dut):
    """Three ports send to port 3 at full rate."""
    vid = [10, 11, 12]
    ports = [Port(v) for v in vid] + [Port(1)]
    b = await start(dut, ports, {v: Vlan({p, 3}, {p}) for p, v in enumerate(vid)})
    for limit in (b.num_slots, 2):
        dut.queue_limit.value = limit
        expected, _ = await b.run({p: [frame(src=mac(p)) for _ in range(60)] for p in range(3)})
        for src, frames in b.received(3).items():
            remaining = iter(expected[3][src])
            assert all(raw in remaining for raw in frames), "wrong or reordered frame"
        lost = 180 - len(b.sent[3])
        reasons = {reason for _, reason in b.drops}
        assert 0 < lost == sum(b.drops.values())
        assert reasons <= {"no_buffer", "queue_full"}
        if limit == 2:
            assert "queue_full" in reasons
        assert not any(b.sent[p] for p in range(3))


@cocotb.test()
async def congested_port_does_not_block_others(dut):
    """Ports 0 and 1 flood port 3; with a queue limit, port 2 -> 1 loses nothing."""
    ports = [Port(10), Port(11), Port(12), Port(1)]
    vlans = {10: Vlan({0, 3}, {0, 3}), 11: Vlan({1, 3}, {1, 3}), 12: Vlan({2, 1}, {2, 1})}
    b = await start(dut, ports, vlans)
    dut.queue_limit.value = b.num_slots // 4
    expected, _ = await b.run({p: [frame(src=mac(p)) for _ in range(100)] for p in range(3)})
    assert b.received(1) == expected[1]
    assert {reason for _, reason in b.drops} == {"queue_full"}


def random_frame(b, src, vids):
    tag = random.choice([None, (random.randrange(8), random.randrange(2), random.choice([0, 4095, *vids, *vids]))])
    dst = random.choice(["01:80:c2:00:00:0e", "ff:ff:ff:ff:ff:ff", *[mac(p) for p in PORTS]])
    raw = bytearray(frame(random.randint(62, min(200, b.max_frame)), tag, dst, mac(src)))
    if random.random() < 0.1:
        raw[random.choice([20, -1])] ^= 1
    return bytes(raw)


@cocotb.test()
async def random_configurations(dut):
    """Random VLANs, port settings and traffic, light enough that nothing is lost."""
    b = await start(dut, OFFICE_PORTS, OFFICE_VLANS)
    seen = Counter()
    for _ in range(25):
        vids = random.sample(range(1, min(4095, b.vlan_entries)), 5)
        vlans = {
            vid: Vlan({p for p in PORTS if random.random() < 0.7}, {p for p in PORTS if random.random() < 0.5})
            for vid in vids[:4]  # the last VID stays unconfigured
        }
        ports = [
            Port(random.choice(vids), random.randrange(8), random.choice(list(Accept)), random.random() < 0.9)
            for _ in PORTS
        ]
        await b.configure(ports, vlans)
        traffic = {p: [random_frame(b, p, vids) for _ in range(12)] for p in PORTS}
        seen += await b.check(traffic, idle=lambda: random.randint(700, 1000))
    reasons = {reason for _, reason in seen}
    assert reasons >= {"length", "fcs", "reserved_da", "frame_type", "vlan"}
