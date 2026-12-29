import random
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge


async def crc_of(dut, data):
    dut.en.value = 1
    for i, byte in enumerate(data):
        dut.first.value = i == 0
        dut.data.value = byte
        await FallingEdge(dut.clk)
    dut.en.value = 0
    return ~dut.crc.value.to_unsigned() & 0xFFFFFFFF


async def start(dut):
    dut.en.value = 0
    Clock(dut.clk, 20, unit="ns").start()
    await FallingEdge(dut.clk)


@cocotb.test()
async def known_value(dut):
    await start(dut)
    assert await crc_of(dut, b"123456789") == 0xCBF43926


@cocotb.test()
async def matches_zlib(dut):
    await start(dut)
    for _ in range(100):
        data = random.randbytes(random.randint(1, 200))
        assert await crc_of(dut, data) == zlib.crc32(data)


@cocotb.test()
async def holds_when_disabled(dut):
    await start(dut)
    crc = await crc_of(dut, b"hello")
    dut.data.value = 0xFF
    for _ in range(5):
        await FallingEdge(dut.clk)
    assert ~dut.crc.value.to_unsigned() & 0xFFFFFFFF == crc
