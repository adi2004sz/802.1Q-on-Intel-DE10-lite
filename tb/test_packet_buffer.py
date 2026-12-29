import random

import cocotb
from cocotb.triggers import Combine, FallingEdge, ReadOnly
from frames import IDLE, Lanes, lane, reset

PORTS = range(4)


class Bench:
    def __init__(self, dut):
        self.dut = dut
        for name in ("wr_valid", "wr_data", "wr_slot", "wr_end", "rd_start", "rd_slot", "rd_en"):
            setattr(self, name, Lanes(getattr(dut, name)))
        self.num_slots = dut.NUM_SLOTS.value.to_unsigned()
        self.slot_bytes = dut.SLOT_BYTES.value.to_unsigned()

    def data(self):
        return random.randbytes(random.randint(min(56, self.slot_bytes), min(300, self.slot_bytes)))

    async def cycles(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.clk)

    async def write(self, port, slot, data):
        for i, byte in enumerate(data):
            self.wr_valid[port] = 1
            self.wr_data[port] = byte
            # Only the slot given with the first byte counts
            self.wr_slot[port] = slot if i == 0 else random.randrange(self.num_slots)
            await self.cycles(1)
        self.wr_valid[port] = 0
        self.wr_data[port] = 0xEE
        self.wr_end[port] = 1
        await self.cycles(1)
        self.wr_end[port] = 0

    async def read(self, port, slot, length, delay=0, pause_at=None):
        """Reads like the egress framer: no pauses, except for the 4 cycles of a tag."""
        self.rd_start[port] = 1
        self.rd_slot[port] = slot
        await self.cycles(1)
        self.rd_start[port] = 0
        waited = 0
        while not self.rd_valid(port):
            await self.cycles(1)
            waited += 1
        assert waited <= 6, f"first byte after {waited} cycles"
        await self.cycles(delay)

        out = bytearray()
        for i in range(length):
            if i == pause_at:
                await self.cycles(4)
            self.rd_en[port] = 1
            await ReadOnly()
            assert self.rd_valid(port), f"no data at byte {i}"
            out.append(self.rd_data(port))
            await self.cycles(1)
            self.rd_en[port] = 0
        return bytes(out)

    def rd_valid(self, port):
        return lane(self.dut.rd_valid, port)

    def rd_data(self, port):
        return lane(self.dut.rd_data, port)


async def start(dut):
    bench = Bench(dut)
    await reset(dut)
    return bench


@cocotb.test()
async def every_length_and_phase(dut):
    """Lengths with a partial last word, written and read at every memory phase."""
    b = await start(dut)
    for length in range(56, 64):
        for phase in range(4):
            data = random.randbytes(length)
            await b.write(0, 1, data)
            await b.cycles(IDLE + phase)
            assert await b.read(0, 1, length) == data


@cocotb.test()
async def reader_never_runs_dry(dut):
    """Every start delay and tag position keeps the byte stream gapless."""
    b = await start(dut)
    data = random.randbytes(120)
    await b.write(0, 0, data)
    await b.cycles(IDLE)
    for delay in range(24):
        for pause_at in (None, 12):
            assert await b.read(2, 0, len(data), delay, pause_at) == data


@cocotb.test()
async def restart_discards_old_data(dut):
    b = await start(dut)
    frames = [b.data(), b.data()]
    for slot, data in enumerate(frames):
        await b.write(0, slot, data)
        await b.cycles(IDLE)
    for used in range(1, 24):
        await b.read(1, 0, used)
        assert await b.read(1, 1, len(frames[1])) == frames[1]


@cocotb.test()
async def one_frame_to_all_ports(dut):
    b = await start(dut)
    data = b.data()
    await b.write(3, 2, data)
    await b.cycles(IDLE)

    async def reader(port):
        assert await b.read(port, 2, len(data), delay=port) == data

    await Combine(*[cocotb.start_soon(reader(p)) for p in PORTS])


@cocotb.test()
async def full_slot(dut):
    b = await start(dut)
    frames = [random.randbytes(b.slot_bytes) for _ in range(3)]
    for slot, data in enumerate(frames):
        await b.write(slot, slot, data)
        await b.cycles(IDLE)
    for slot, data in enumerate(frames):
        assert await b.read(0, slot, len(data)) == data


@cocotb.test()
async def all_ports_at_full_rate(dut):
    """Every port writes and reads at the same time, using its own share of the slots."""
    b = await start(dut)

    async def port_traffic(port):
        slots = range(port, b.num_slots, 4)
        stored = {}

        async def writer():
            for i in range(40):
                slot = slots[i % len(slots)]
                while slot in stored:
                    await b.cycles(1)
                data = b.data()
                await b.write(port, slot, data)
                await b.cycles(IDLE)
                stored[slot] = data

        async def reader():
            for i in range(40):
                slot = slots[i % len(slots)]
                while slot not in stored:
                    await b.cycles(1)
                data = stored[slot]
                out = await b.read((port + 1) % 4, slot, len(data), random.randrange(4), random.choice([None, 12]))
                assert out == data, f"port {port}, frame {i}"
                del stored[slot]

        await Combine(cocotb.start_soon(writer()), cocotb.start_soon(reader()))

    await Combine(*[cocotb.start_soon(port_traffic(p)) for p in PORTS])
