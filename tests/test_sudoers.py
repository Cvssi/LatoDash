"""Also: the server files stay LF and the scripts parse."""
import asyncio
import contextlib
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from latodash.config import AppConfig, SSHConfig
from latodash.monitor import Monitor
from latodash.sshlink import RunResult
from latodash.tools import Tools

SERVER = Path(__file__).resolve().parent.parent / "server"
# what sudo finds through Ubuntu's secure_path for a bare command name
WHERE = {"systemctl": "/usr/bin/systemctl", "lato-say": "/usr/local/bin/lato-say"}


class RecordingLink:
    def __init__(self):
        self.calls: list[str] = []

    async def run(self, command, *, input=None, timeout=30):
        self.calls.append(command)
        return RunResult(0, "active\nenabled\n{}\n", "")


def rules() -> list[list[str]]:
    out = []
    for ln in (SERVER / "sudoers-latodash").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\w+\s+ALL=\(root\)\s+NOPASSWD:\s*(.+)$", ln.strip())
        if m:
            out.append(m.group(1).split())
    return out


def allowed(argv: list[str]) -> bool:
    """sudoers: a rule without arguments allows any; a rule with arguments must match them exactly."""
    argv = [WHERE.get(argv[0], argv[0]), *argv[1:]]
    return any(r[0] == argv[0] and (len(r) == 1 or r[1:] == argv[1:]) for r in rules())


def sudo_commands(cmd: str) -> list[list[str]]:
    out = []
    for m in re.finditer(r"sudo -n (.+?)(?=\s*(?:&&|\|\||;|2>&1|$))", cmd):
        argv = shlex.split(m.group(1))
        out.append([a for a in argv if not a.startswith("$(")])   # "$(cat)" = text over stdin, not an argument
    return out


def test_every_sudo_command_latodash_sends_is_allowed(tmp_path):
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=tmp_path)
    link = RecordingLink()
    tools = Tools(link, Monitor(cfg), cfg)
    calls = [tools.restart_bot(), tools.bot_power(True), tools.bot_power(False, free_gpus=True), tools.restart_ollama(),
             tools.preload(True), tools.preload(False), tools.persona_put("x"), tools.reminders(), tools.say("hi"),
             tools.set_live_model("latochan-orion"),
             tools.persona_slot_put("alt", "x"), tools.persona_slot_use("alt"), tools.persona_slot_use("usual")]
    calls += [tools.gpu_service(u, on) for u in cfg.server.vram_units for on in (True, False)]
    for c in calls:
        with contextlib.suppress(Exception):    # the fake output doesn't satisfy every parser; only the commands matter
            asyncio.run(c)
    sent = [argv for cmd in link.calls for argv in sudo_commands(cmd)]
    assert len(sent) >= 18, link.calls
    refused = [" ".join(a) for a in sent if not allowed(a)]
    assert refused == [], "add these to dashboard/server/sudoers-latodash (and the server's /etc/sudoers.d/latodash)"


def test_rule_matching_is_strict():
    assert allowed(["systemctl", "enable", "--now", "ollama.service"])
    assert not allowed(["systemctl", "enable", "--now", "ssh.service"])
    assert not allowed(["systemctl", "mask", "ollama.service"])
    assert allowed(["/usr/local/sbin/lato-set-model", "anything"])     # rule without arguments


def test_server_files_are_lf():
    for p in SERVER.iterdir():
        if p.is_file():
            assert b"\r" not in p.read_bytes(), f"{p.name} has CRLF: it breaks on the server"


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="needs bash (Linux)")
def test_server_scripts_parse():
    for p in SERVER.iterdir():
        if p.is_file() and p.read_bytes().startswith(b"#!/bin/"):
            r = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True, check=False)
            assert r.returncode == 0, f"{p.name}: {r.stderr}"
