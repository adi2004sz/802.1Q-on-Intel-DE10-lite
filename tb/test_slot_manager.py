import random

import cocotb
from cocotb.triggers import FallingEdge
from frames import Lanes, lane, reset

PORTS = range(4)


class Bench:
    """Drives the slot manager and checks it against a simple model on every cycle."""

    def __init__(self, dut):
        self.dut = dut
        self.num_slots = dut.NUM_SLOTS.value.to_unsigned()
        self.take, self.done, self.done_slot = Lanes(dut.take), Lanes(dut.done), Lanes(dut.done_slot)
        dut.commit.value = 0
        self.reserved = {}  # port -> slot
        self.taken = set()  # taken, not committed
        self.pending = {}  # slot -> ports that still have to send it

    async def step(self, take=(), commit=None, done=()):
        """One cycle. commit = (slot, ports), done = [(port, slot)]."""
        for port in PORTS:
            self.take[port] = port in take
            self.done[port] = 0
        for port, slot in done:
            self.done[port] = 1
            self.done_slot[port] = slot
        self.dut.commit.value = commit is not None
        if commit:
            self.dut.commit_slot.value = commit[0]
            self.dut.commit_ports.value = sum(1 << p for p in commit[1])
        await FallingEdge(self.dut.clk)

        for port in take:
            self.taken.add(self.reserved.pop(port))
        for port, slot in done:
            self.pending[slot].discard(port)
            if not self.pending[slot]:
                del self.pending[slot]
        if commit:
            self.taken.discard(commit[0])
            if commit[1]:
                self.pending[commit[0]] = set(commit[1])
        self.check()

    def check(self):
        mask = self.dut.reserved.value.to_unsigned()
        for port in PORTS:
            if port in self.reserved:
                assert mask >> port & 1 and lane(self.dut.reserved_slot, port) == self.reserved[port]
            elif mask >> port & 1:
                self.reserved[port] = lane(self.dut.reserved_slot, port)
        used = [*self.reserved.values(), *self.taken, *self.pending]
        assert len(used) == len(set(used)), "a slot has two owners"
        assert self.dut.free_slots.value.to_unsigned() == self.num_slots - len(used)


async def start(dut):
    bench = Bench(dut)
    await reset(dut)
    for _ in range(4):
        await bench.step()
    assert len(bench.reserved) == 4
    return bench


@cocotb.test()
async def slot_is_released_after_last_port(dut):
    b = await start(dut)
    slot = b.reserved[0]
    free = b.num_slots - 4
    await b.step(take=[0])
    await b.step(commit=(slot, [1, 2, 3]))
    for port in (2, 1, 3):
        assert slot in b.pending
        await b.step(done=[(port, slot)])
    for _ in range(4):
        await b.step()
    assert dut.free_slots.value.to_unsigned() == free


@cocotb.test()
async def all_ports_finish_in_the_same_cycle(dut):
    b = await start(dut)
    slot = b.reserved[2]
    await b.step(take=[2])
    await b.step(commit=(slot, PORTS))
    await b.step(done=[(p, slot) for p in PORTS])
    assert not b.pending


@cocotb.test()
async def no_destination_releases_at_once(dut):
    b = await start(dut)
    slot = b.reserved[1]
    await b.step(take=[1])
    await b.step(commit=(slot, []))
    assert not b.pending and not b.taken


@cocotb.test()
async def exhausted_buffer_recovers(dut):
    b = await start(dut)
    while b.reserved:
        port = next(iter(b.reserved))
        slot = b.reserved[port]
        await b.step(take=[port])
        await b.step(commit=(slot, [0]))
        for _ in range(4):
            await b.step()
    assert len(b.pending) == b.num_slots
    assert dut.free_slots.value.to_unsigned() == 0
    for slot in list(b.pending):
        await b.step(done=[(0, slot)])
    for _ in range(4):
        await b.step()
    assert len(b.reserved) == 4


@cocotb.test()
async def random_operations(dut):
    b = await start(dut)
    for _ in range(5000):
        take = [p for p in b.reserved if random.random() < 0.3]
        commit = None
        if b.taken and random.random() < 0.7:
            commit = (random.choice(list(b.taken)), [p for p in PORTS if random.random() < 0.5])
        done = []
        for port in PORTS:
            slots = [s for s, ports in b.pending.items() if port in ports]
            if slots and random.random() < 0.3:
                done.append((port, random.choice(slots)))
        await b.step(take, commit, done)
