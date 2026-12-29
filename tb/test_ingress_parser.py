import random
import zlib
from collections import namedtuple

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly
from scapy.all import Dot1Q, Ether, Raw

DST, SRC = "02:00:00:00:00:01", "02:00:00:00:00:02"
IDLE = 20  # minimum gap between frames

Info = namedtuple("Info", "len dst src has_tag pcp dei vid")
FIELDS = [("len", 11), ("dst", 48), ("src", 48), ("has_tag", 1), ("pcp", 3), ("dei", 1), ("vid", 12)]


def frame(size=64, tag=None, dst=DST, src=SRC):
    """Frame of `size` bytes, FCS included. tag = (pcp, dei, vid)."""
    header = Ether(dst=dst, src=src, type=0x88B5)
    if tag:
        header = Ether(dst=dst, src=src) / Dot1Q(prio=tag[0], id=tag[1], vlan=tag[2], type=0x88B5)
    data = bytes(header / Raw(random.randbytes(size - 4 - len(header))))
    return with_fcs(data)


def with_fcs(data):
    return data + zlib.crc32(data).to_bytes(4, "little")


def expect(raw):
    """Reference result for a frame: (outcome, info, stored bytes)."""
    tag = Dot1Q(raw[14:]) if raw[12:14] == b"\x81\x00" else None
    if not 64 <= len(raw) <= (1522 if tag else 1518):
        return "length", None, None
    if zlib.crc32(raw[:-4]).to_bytes(4, "little") != raw[-4:]:
        return "fcs", None, None
    stored = raw[:12] + raw[16:-4] if tag else raw[:-4]
    info = Info(
        len(stored),
        int.from_bytes(raw[0:6], "big"),
        int.from_bytes(raw[6:12], "big"),
        int(tag is not None),
        tag.prio if tag else 0,
        int(tag.id) if tag else 0,
        tag.vlan if tag else 0,
    )
    return "ok", info, stored


def decode(value):
    out = []
    for _, width in reversed(FIELDS):
        out.append(value & ((1 << width) - 1))
        value >>= width
    return Info(*reversed(out))


async def monitor(dut, results):
    """Appends one (outcome, info, stored bytes) per frame."""
    stored = bytearray()
    while True:
        await FallingEdge(dut.clk)
        await ReadOnly()
        flags = {
            "ok": dut.info_valid.value,
            "length": dut.drop_length.value,
            "fcs": dut.drop_fcs.value,
        }
        active = [name for name, value in flags.items() if value == 1]
        assert len(active) <= 1, f"several outcomes at once: {active}"
        if active:
            ok = active[0] == "ok"
            info = decode(dut.info.value.to_unsigned()) if ok else None
            results.append((active[0], info, bytes(stored) if ok else None))
            stored.clear()
        if dut.wr_valid.value == 1:
            stored.append(dut.wr_data.value.to_unsigned())


async def start(dut):
    dut.rx_valid.value = dut.rx_last.value = dut.rx_data.value = 0
    dut.rst_n.value = 0
    Clock(dut.clk, 20, unit="ns").start()
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    results = []
    cocotb.start_soon(monitor(dut, results))
    return results


async def send(dut, raw, idle=IDLE):
    for i, byte in enumerate(raw):
        await FallingEdge(dut.clk)
        dut.rx_valid.value = 1
        dut.rx_data.value = byte
        dut.rx_last.value = i == len(raw) - 1
    for _ in range(idle):
        await FallingEdge(dut.clk)
        dut.rx_valid.value = dut.rx_last.value = 0


async def check(dut, frames, idle=IDLE):
    results = await start(dut)
    for raw in frames:
        await send(dut, raw, idle)
    await send(dut, b"", IDLE)
    assert len(results) == len(frames)
    for i, (got, raw) in enumerate(zip(results, frames)):
        assert got == expect(raw), f"frame {i}, {len(raw)} bytes"
    return [outcome for outcome, _, _ in results]


@cocotb.test()
async def untagged(dut):
    assert await check(dut, [frame()]) == ["ok"]


@cocotb.test()
async def tagged(dut):
    tags = [(0, 0, 1), (5, 0, 10), (7, 1, 4095), (3, 0, 0)]
    assert await check(dut, [frame(tag=t) for t in tags]) == ["ok"] * 4


@cocotb.test()
async def tag_does_not_leak_into_next_frame(dut):
    assert await check(dut, [frame(tag=(7, 1, 4095)), frame()]) == ["ok"] * 2


@cocotb.test()
async def only_outer_ctag_is_parsed(dut):
    qinq = bytes(Ether(dst=DST, src=SRC, type=0x88A8) / Dot1Q(vlan=5) / Raw(bytes(60)))
    double = bytes(Ether(dst=DST, src=SRC) / Dot1Q(vlan=5) / Dot1Q(vlan=6) / Raw(bytes(60)))
    assert await check(dut, [with_fcs(qinq), with_fcs(double)]) == ["ok"] * 2


@cocotb.test()
async def length_limits(dut):
    tag = (1, 0, 10)
    # 2200 would look like a valid length if the 11-bit byte counter wrapped
    frames = [frame(63), frame(64), frame(1518), frame(1519), frame(2200)]
    frames += [frame(63, tag), frame(64, tag), frame(1522, tag), frame(1523, tag)]
    assert await check(dut, frames) == [
        "length", "ok", "ok", "length", "length",
        "length", "ok", "ok", "length",
    ]  # fmt: skip


@cocotb.test()
async def runts(dut):
    frames = [random.randbytes(n) for n in range(18, 64)] + [frame()]
    assert (await check(dut, frames))[-1] == "ok"


@cocotb.test()
async def very_short_runts(dut):
    results = await start(dut)
    for n in range(1, 18):
        await send(dut, random.randbytes(n))
    good = frame()
    await send(dut, good)
    assert [r[0] for r in results] == ["length"] * 17 + ["ok"]
    assert results[-1] == expect(good)


@cocotb.test()
async def every_single_bit_error_is_detected(dut):
    good = frame(tag=(5, 0, 10))
    frames = []
    for bit in range(len(good) * 8):
        bad = bytearray(good)
        bad[bit // 8] ^= 1 << (bit % 8)
        frames.append(bytes(bad))
    assert set(await check(dut, frames)) == {"fcs"}


@cocotb.test()
async def back_to_back(dut):
    frames = [frame(tag=(i % 8, 0, i + 1) if i % 2 else None) for i in range(20)]
    assert await check(dut, frames, idle=0) == ["ok"] * 20


@cocotb.test()
async def random_traffic(dut):
    frames = []
    for _ in range(300):
        tag = random.choice([None, (random.randrange(8), random.randrange(2), random.randrange(4096))])
        raw = bytearray(frame(random.randint(60, 300), tag, random.randbytes(6), random.randbytes(6)))
        if random.random() < 0.2:
            raw[random.randrange(len(raw))] ^= random.randint(1, 255)
        frames.append(bytes(raw))
    outcomes = await check(dut, frames)
    assert set(outcomes) == {"ok", "length", "fcs"}
