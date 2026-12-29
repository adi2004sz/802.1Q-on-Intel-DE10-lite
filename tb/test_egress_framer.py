import random

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly
from frames import IDLE, packet, reset, tx_monitor, with_fcs


async def run(dut, jobs):
    """Sends (payload, tag) jobs as fast as possible and compares them with Scapy."""
    dut.start.value = 0
    await reset(dut)
    sent, gaps = [], []
    cocotb.start_soon(tx_monitor(dut, sent, gaps))

    for payload, tag in jobs:
        stored = packet(payload)
        dut.start.value = 1
        dut.len.value = len(stored)
        dut.add_tag.value = tag is not None
        dut.tci.value = (tag[0] << 13 | tag[1] << 12 | tag[2]) if tag else random.getrandbits(16)
        while dut.ready.value != 1:
            await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        # New request while busy: must not disturb the current frame
        dut.len.value = random.getrandbits(11)
        dut.add_tag.value = random.getrandbits(1)
        dut.tci.value = random.getrandbits(16)

        used = 0
        while dut.ready.value != 1:
            dut.rd_data.value = stored[used] if used < len(stored) else 0xEE
            await ReadOnly()
            used += int(dut.rd_en.value)
            await FallingEdge(dut.clk)
        assert used == len(stored), f"{used} bytes read, {len(stored)} stored"

    dut.start.value = 0
    expected = [with_fcs(packet(p, t).ljust(60, b"\0")) for p, t in jobs]
    assert sent == expected
    assert gaps[1:] == [IDLE] * (len(jobs) - 1)
    return sent


@cocotb.test()
async def untagged(dut):
    await run(dut, [(random.randbytes(100), None)])


@cocotb.test()
async def tagged(dut):
    tags = [(0, 0, 1), (5, 0, 10), (7, 1, 4094), (2, 1, 0xABC)]
    await run(dut, [(random.randbytes(100), t) for t in tags])


@cocotb.test()
async def padding(dut):
    """Stored frames of 56 to 64 bytes, around the 60-byte minimum."""
    jobs = [(random.randbytes(n - 14), t) for n in range(56, 65) for t in (None, (1, 0, 10))]
    sent = await run(dut, jobs)
    assert min(map(len, sent)) == 64


@cocotb.test()
async def maximum_length(dut):
    sent = await run(dut, [(random.randbytes(1500), None), (random.randbytes(1500), (1, 0, 10))])
    assert [len(s) for s in sent] == [1518, 1522]


@cocotb.test()
async def random_frames(dut):
    jobs = []
    for _ in range(200):
        tag = random.choice([None, (random.randrange(8), random.randrange(2), random.randrange(4096))])
        jobs.append((random.randbytes(random.randint(42, 300)), tag))
    await run(dut, jobs)
