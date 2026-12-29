import random

import cocotb
from cocotb.triggers import FallingEdge
from frames import frame, packet, reset, send, tx_monitor, with_fcs

PVID = (3, 0, 20)


async def run(dut, cases):
    """cases: (payload, tag on input, tagged on output)."""
    dut.rx_valid.value = dut.rx_last.value = 0
    dut.pvid_tci.value = PVID[0] << 13 | PVID[1] << 12 | PVID[2]
    await reset(dut)
    sent = []
    cocotb.start_soon(tx_monitor(dut, sent, []))
    for payload, tag_in, tag_out in cases:
        dut.tag_out.value = tag_out
        await send(dut, with_fcs(packet(payload, tag_in).ljust(60, b"\0")))
        for _ in range(len(payload) + 100):
            await FallingEdge(dut.clk)

        # The input was padded, so the stored payload can be longer than the original
        header = 18 if tag_in else 14
        stored = payload.ljust(60 - header, b"\0")
        expected = packet(stored, (tag_in or PVID) if tag_out else None)
        assert sent.pop() == with_fcs(expected.ljust(60, b"\0"))
        assert not sent


@cocotb.test()
async def access_to_trunk(dut):
    await run(dut, [(random.randbytes(100), None, True)])


@cocotb.test()
async def trunk_to_access(dut):
    await run(dut, [(random.randbytes(100), (5, 1, 10), False)])


@cocotb.test()
async def minimum_tagged_frame_is_padded_after_untagging(dut):
    await run(dut, [(random.randbytes(42), (5, 0, 10), False)])


@cocotb.test()
async def corrupted_frame_is_not_sent(dut):
    dut.rx_valid.value = dut.rx_last.value = 0
    dut.tag_out.value = dut.pvid_tci.value = 0
    await reset(dut)
    sent = []
    cocotb.start_soon(tx_monitor(dut, sent, []))
    bad = bytearray(frame(100))
    bad[50] ^= 1
    await send(dut, bytes(bad), idle=200)
    assert not sent


@cocotb.test()
async def random_traffic(dut):
    cases = []
    for _ in range(200):
        tag = random.choice([None, (random.randrange(8), random.randrange(2), random.randrange(4096))])
        cases.append((random.randbytes(random.randint(0, 300)), tag, random.random() < 0.5))
    await run(dut, cases)
