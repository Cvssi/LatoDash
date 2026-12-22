import asyncio
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from latodash import wol
from latodash.config import AppConfig, ConfigError, SSHConfig, WakeConfig, load_config
from latodash.monitor import Monitor
from latodash.tools import ToolError, Tools

MAC = "AA:BB:CC:DD:EE:FF"


def test_parse_mac_accepts_common_spellings():
    want = bytes.fromhex("aabbccddeeff")
    for text in (MAC, "aa-bb-cc-dd-ee-ff", "aabbccddeeff", "aabb.ccdd.eeff", " AA:BB:CC:DD:EE:FF "):
        assert wol.parse_mac(text) == want


@pytest.mark.parametrize("bad", ["", "AA:BB:CC", "GG:BB:CC:DD:EE:FF", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "x" * 12])
def test_parse_mac_rejects_garbage(bad):
    with pytest.raises(ValueError):
        wol.parse_mac(bad)


def test_magic_packet_layout():
    pkt = wol.magic_packet(MAC)
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    assert pkt[6:] == bytes.fromhex("aabbccddeeff") * 16


def test_default_broadcast():
    assert wol.default_broadcast("192.0.2.53") == "192.0.2.255"
    assert wol.default_broadcast("lato.local") == "255.255.255.255"


class FakeSocket:
    sent: list = []
    fail_for: set = set()

    def __init__(self, *a, **k): ...
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def setsockopt(self, *a): ...

    def sendto(self, data, addr):
        if addr[0] in FakeSocket.fail_for:
            raise OSError("network unreachable")
        FakeSocket.sent.append((data, addr))


@pytest.fixture
def fake_socket(monkeypatch):
    FakeSocket.sent, FakeSocket.fail_for = [], set()
    # replace only wol's view of the socket module; patching socket.socket itself would break asyncio
    monkeypatch.setattr(wol, "socket", SimpleNamespace(socket=FakeSocket, AF_INET=socket.AF_INET,
                        SOCK_DGRAM=socket.SOCK_DGRAM, SOL_SOCKET=socket.SOL_SOCKET, SO_BROADCAST=socket.SO_BROADCAST))
    return FakeSocket


def test_send_goes_to_every_target_three_times(fake_socket):
    sent = wol.send_magic_packet(MAC, ["192.0.2.255", "255.255.255.255"], port=9)
    assert sent == ["192.0.2.255", "255.255.255.255"]
    assert len(fake_socket.sent) == 6
    assert {addr for _, addr in fake_socket.sent} == {("192.0.2.255", 9), ("255.255.255.255", 9)}
    assert all(data == wol.magic_packet(MAC) for data, _ in fake_socket.sent)


def test_send_survives_one_bad_target_but_not_all(fake_socket):
    fake_socket.fail_for = {"192.0.2.255"}
    assert wol.send_magic_packet(MAC, ["192.0.2.255", "255.255.255.255"]) == ["255.255.255.255"]
    fake_socket.fail_for = {"192.0.2.255", "255.255.255.255"}
    with pytest.raises(OSError):
        wol.send_magic_packet(MAC, ["192.0.2.255", "255.255.255.255"])


def make_tools(tmp_path, wake=WakeConfig()):
    cfg = AppConfig(ssh=SSHConfig(host="192.0.2.53", user="u", key_file=Path("k"), known_hosts=Path("kh")),
                    wake=wake, latochan_dir=tmp_path)
    return Tools(object(), Monitor(cfg), cfg)


def test_wake_tool_needs_a_mac(tmp_path):
    with pytest.raises(ToolError) as exc:
        asyncio.run(make_tools(tmp_path).wake())
    assert exc.value.status == 422 and "[wake] mac" in exc.value.message


def test_wake_tool_sends_to_subnet_and_global_broadcast(tmp_path, fake_socket):
    res = asyncio.run(make_tools(tmp_path, WakeConfig(mac=MAC)).wake())
    assert res["sent_to"] == ["192.0.2.255", "255.255.255.255"]
    assert fake_socket.sent[0][0] == wol.magic_packet(MAC)


def test_wake_tool_reports_network_failure(tmp_path, fake_socket):
    fake_socket.fail_for = {"192.0.2.255", "255.255.255.255"}
    with pytest.raises(ToolError) as exc:
        asyncio.run(make_tools(tmp_path, WakeConfig(mac=MAC)).wake())
    assert exc.value.status == 502


GOOD = """
[ssh]
host = "192.0.2.53"
user = "owner"
key_file = "keys/k"
known_hosts = "keys/kh"
"""


def test_config_reads_wake_section_and_rejects_a_bad_mac(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(GOOD + f'\n[wake]\nmac = "{MAC}"\nport = 7\n')
    cfg = load_config(p)
    assert cfg.wake.mac == MAC and cfg.wake.port == 7
    p.write_text(GOOD + '\n[wake]\nmac = "nope"\n')
    with pytest.raises(ConfigError):
        load_config(p)
    p.write_text(GOOD)
    assert load_config(p).wake.mac == ""

