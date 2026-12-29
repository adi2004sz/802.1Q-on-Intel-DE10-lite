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

# test module -> (top module, sources)
TESTS = {
    "test_crc32": ("crc32", ["rtl/common/crc32.sv"]),
    "test_ingress_parser": ("ingress_parser", PARSER),
    "test_egress_framer": ("egress_framer", FRAMER),
    "test_port_loopback": ("port_loopback", PARSER + FRAMER[2:] + ["tb/port_loopback.sv"]),
}


@pytest.mark.parametrize("test_module", TESTS)
def test_rtl(test_module):
    top, sources = TESTS[test_module]
    build_dir = ROOT / "build" / top
    runner = get_runner("verilator")
    runner.build(
        sources=[ROOT / s for s in sources],
        hdl_toplevel=top,
        build_dir=build_dir,
        build_args=["-Wall"],
        always=True,
    )
    runner.test(
        hdl_toplevel=top,
        test_module=test_module,
        build_dir=build_dir,
        test_dir=ROOT / "tb",
        results_xml=build_dir / "results.xml",
    )
