"""Reference model of the switch: same configuration and frames as the RTL."""
import zlib
from dataclasses import dataclass
from enum import IntEnum


class Accept(IntEnum):
    ALL = 0
    TAGGED = 1
    UNTAGGED = 2


@dataclass
class Port:
    pvid: int = 1
    pcp: int = 0
    accept: Accept = Accept.ALL
    enable: bool = True


@dataclass
class Vlan:
    members: set
    untagged: set


def with_fcs(data):
    return data + zlib.crc32(data).to_bytes(4, "little")


class SwitchModel:
    def __init__(self, ports, vlans, max_frame=1518):
        self.ports, self.vlans, self.max_frame = ports, vlans, max_frame

    def forward(self, src, raw):
        """Returns (drop reason or None, {egress port: frame})."""
        port = self.ports[src]
        if not port.enable:
            return None, {}

        has_tag = raw[12:14] == b"\x81\x00"
        if not 64 <= len(raw) <= self.max_frame + 4 * has_tag:
            return "length", {}
        if with_fcs(raw[:-4]) != raw:
            return "fcs", {}

        tci = int.from_bytes(raw[14:16], "big") if has_tag else port.pcp << 13
        vid = tci & 0xFFF
        body = raw[16:-4] if has_tag else raw[12:-4]

        if raw[:5] == bytes.fromhex("0180c20000") and raw[5] < 16:
            return "reserved_da", {}
        if port.accept == Accept.TAGGED and vid == 0 or port.accept == Accept.UNTAGGED and vid != 0:
            return "frame_type", {}

        if vid == 0:
            vid = port.pvid
            tci |= vid
        vlan = self.vlans.get(vid)
        if vid == 4095 or not vlan or src not in vlan.members:
            return "vlan", {}

        out = {}
        for dst in vlan.members - {src}:
            if self.ports[dst].enable:
                tag = b"" if dst in vlan.untagged else b"\x81\x00" + tci.to_bytes(2, "big")
                out[dst] = with_fcs((raw[:12] + tag + body).ljust(60, b"\0"))
        return (None if out else "no_dest"), out
