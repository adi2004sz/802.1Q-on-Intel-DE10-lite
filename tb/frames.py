"""Helpers shared by the tests."""
import random
import zlib

from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly
from scapy.all import Dot1Q, Ether, Raw

DST, SRC = "02:00:00:00:00:01", "02:00:00:00:00:02"
ETHERTYPE = 0x88B5  # reserved for local experiments
IDLE = 20  # minimum gap between frames


def with_fcs(data):
    return data + zlib.crc32(data).to_bytes(4, "little")


def packet(payload, tag=None, dst=DST, src=SRC):
    """Frame without FCS. tag = (pcp, dei, vid)."""
    if tag:
        pkt = Ether(dst=dst, src=src) / Dot1Q(prio=tag[0], id=tag[1], vlan=tag[2], type=ETHERTYPE)
    else:
        pkt = Ether(dst=dst, src=src, type=ETHERTYPE)
    return bytes(pkt / Raw(payload))


def frame(size=64, tag=None, dst=DST, src=SRC):
    """Random frame of `size` bytes, FCS included."""
    header = 18 if tag else 14
    return with_fcs(packet(random.randbytes(size - header - 4), tag, dst, src))


async def reset(dut):
    dut.rst_n.value = 0
    Clock(dut.clk, 20, unit="ns").start()
    for _ in range(3):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def send(dut, raw, idle=IDLE):
    for i, byte in enumerate(raw):
        await FallingEdge(dut.clk)
        dut.rx_valid.value = 1
        dut.rx_data.value = byte
        dut.rx_last.value = i == len(raw) - 1
    for _ in range(idle):
        await FallingEdge(dut.clk)
        dut.rx_valid.value = dut.rx_last.value = 0


async def tx_monitor(dut, sent, gaps):
    """Collects frames from tx_* and the idle cycles before each one."""
    raw, idle = bytearray(), 0
    while True:
        await FallingEdge(dut.clk)
        await ReadOnly()
        if dut.tx_valid.value == 1:
            if not raw:
                gaps.append(idle)
                idle = 0
            raw.append(dut.tx_data.value.to_unsigned())
            if dut.tx_last.value == 1:
                sent.append(bytes(raw))
                raw.clear()
        else:
            assert not raw, "tx_valid dropped inside a frame"
            idle += 1


def lane(handle, port, ports=4):
    """Value of one port of a packed [PORTS][width] output."""
    width = len(handle) // ports
    return handle.value.to_unsigned() >> (port * width) & ((1 << width) - 1)


class Lanes:
    """Drives single ports of a packed [PORTS][width] input."""

    def __init__(self, handle, ports=4):
        self.handle, self.width = handle, len(handle) // ports
        self.value = 0
        handle.value = 0

    def __setitem__(self, port, value):
        shift = port * self.width
        mask = (1 << self.width) - 1
        self.value = self.value & ~(mask << shift) | int(value) << shift
        self.handle.value = self.value
