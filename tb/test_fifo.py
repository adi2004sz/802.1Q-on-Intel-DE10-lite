import random
from collections import deque

import cocotb
from cocotb.triggers import FallingEdge
from frames import reset


@cocotb.test()
async def matches_a_queue(dut):
    """Random pushes and pops, with phases where the FIFO fills up and empties."""
    dut.push.value = dut.pop.value = 0
    await reset(dut)
    depth = dut.DEPTH.value.to_unsigned()
    model, counts, waited = deque(), set(), 0
    for i in range(5000):
        pop = dut.valid.value == 1 and random.random() < (0.9 if i // 200 % 2 else 0.2)
        push = len(model) < depth and random.random() < (0.3 if i // 200 % 2 else 0.9)
        if dut.valid.value == 1:
            assert dut.rdata.value.to_unsigned() == model[0]
        waited = 0 if dut.valid.value == 1 or not model else waited + 1
        assert waited <= 2, "data is available but not shown"

        dut.push.value, dut.pop.value = push, pop
        dut.wdata.value = data = random.getrandbits(len(dut.wdata))
        await FallingEdge(dut.clk)
        if pop:
            model.popleft()
        if push:
            model.append(data)
        assert dut.count.value.to_unsigned() == len(model)
        counts.add(len(model))
    assert counts == set(range(depth + 1))
