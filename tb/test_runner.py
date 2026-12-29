"""Builds each RTL module with Verilator and runs its cocotb tests."""
import os
import shutil
from pathlib import Path

import pytest
from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent

if not shutil.which("verilator"):  # fall back to the pip package
    import verilator

    root = Path(verilator.__file__).parent
    os.environ["VERILATOR_ROOT"] = str(root)
    os.environ["PATH"] = f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"

PARSER = ["rtl/common/switch_pkg.sv", "rtl/common/crc32.sv", "rtl/ingress/ingress_parser.sv"]
FRAMER = ["rtl/common/switch_pkg.sv", "rtl/common/crc32.sv", "rtl/egress/egress_framer.sv"]

BUFFER = [
    "rtl/common/switch_pkg.sv",
    "rtl/common/ram_1r1w.sv",
    "rtl/switch/buffer_writer.sv",
    "rtl/switch/buffer_reader.sv",
    "rtl/switch/packet_buffer.sv",
]
SLOTS = ["rtl/common/switch_pkg.sv", "rtl/switch/slot_manager.sv"]
SWITCH = PARSER + FRAMER[2:] + BUFFER[1:] + SLOTS[1:] + [
    "rtl/common/fifo.sv",
    "rtl/ingress/ingress_port.sv",
    "rtl/egress/egress_port.sv",
    "rtl/switch/vlan_table.sv",
    "rtl/switch/forwarding.sv",
    "rtl/switch/vlan_switch.sv",
]
ASIC = {"NUM_SLOTS": 8, "SLOT_BYTES": 256, "VLAN_ENTRIES": 16}

# (test module, top module, sources, parameters)
TESTS = [
    ("test_crc32", "crc32", ["rtl/common/crc32.sv"], {}),
    ("test_ingress_parser", "ingress_parser", PARSER, {}),
    ("test_egress_framer", "egress_framer", FRAMER, {}),
    ("test_port_loopback", "port_loopback", PARSER + FRAMER[2:] + ["tb/port_loopback.sv"], {}),
    ("test_packet_buffer", "packet_buffer", BUFFER, {}),
    ("test_packet_buffer", "packet_buffer", BUFFER, {"NUM_SLOTS": 4, "SLOT_BYTES": 256}),
    ("test_slot_manager", "slot_manager", SLOTS, {}),
    ("test_slot_manager", "slot_manager", SLOTS, {"NUM_SLOTS": 4}),
    ("test_fifo", "fifo", ["rtl/common/ram_1r1w.sv", "rtl/common/fifo.sv"], {}),
    ("test_vlan_switch", "vlan_switch", SWITCH, {}),
    ("test_vlan_switch", "vlan_switch", SWITCH, ASIC),
]


def name(test):
    module, _, _, parameters = test
    return "-".join([module, *(f"{k}={v}" for k, v in parameters.items())])


@pytest.mark.parametrize("test", TESTS, ids=name)
def test_rtl(test):
    test_module, top, sources, parameters = test
    build_dir = ROOT / "build" / name(test)
    runner = get_runner("verilator")
    runner.build(
        sources=[ROOT / s for s in sources],
        hdl_toplevel=top,
        parameters=parameters,
        build_dir=build_dir,
        build_args=["-Wall", "-Wno-UNUSEDPARAM"],
        always=True,
    )
    runner.test(
        hdl_toplevel=top,
        test_module=test_module,
        build_dir=build_dir,
        test_dir=ROOT / "tb",
        results_xml=build_dir / "results.xml",
    )
