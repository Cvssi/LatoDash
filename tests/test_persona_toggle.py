"""Both live on the server in personas/<slot>.md; the
bot reads persona.md only, so switching copies a slot into it (server/lato-persona-install, which backs up first)."""
import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from latodash.config import AppConfig, SSHConfig
from latodash.demo import DemoServer, DemoTools
from latodash.monitor import Monitor
from latodash.sshlink import RunResult
from latodash.tools import ToolError, Tools

HELPER = Path(__file__).resolve().parent.parent / "server" / "lato-persona-install"


class Link:
    """Fake SSH: answers the slot read with `files`, everything else with `out`."""
    def __init__(self, files=None, out="2026-11-15-120000"):
        self.files, self.out, self.calls = files or {}, out, []

    async def run(self, command, *, input=None, timeout=30):
        self.calls.append((command, input))
        if command.startswith("python3 -c"):
            return RunResult(0, json.dumps(self.files), "")
        if command.startswith("cat -- "):
            return RunResult(0, self.files.get("live") or "", "")
        return RunResult(0, self.out + "\n", "")


def make(tmp_path, link):
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=tmp_path)
    return Tools(link, Monitor(cfg), cfg)


def run(c):
    return asyncio.run(c)


def test_live_slot_is_the_picked_one_while_persona_md_matches_it(tmp_path):
    t = make(tmp_path, Link({"live": "ALT", "usual": "USUAL", "alt": "ALT", "marker": "alt\n"}))
    assert run(t.persona_slots())["live"] == "alt"
    t = make(tmp_path, Link({"live": "USUAL", "usual": "USUAL", "alt": "ALT", "marker": "usual\n"}))
    assert run(t.persona_slots())["live"] == "usual"
    t = make(tmp_path, Link({"live": "USUAL", "usual": "USUAL", "alt": "ALT", "marker": None}))   # never switched: usual
    assert run(t.persona_slots())["live"] == "usual"
    t = make(tmp_path, Link({"live": "edited by a .bat", "usual": "USUAL", "alt": "ALT", "marker": "alt\n"}))
    assert run(t.persona_slots())["live"] is None


def test_identical_slots_are_not_guessed_from_content(tmp_path):
    t = make(tmp_path, Link({"live": "SAME", "usual": "SAME", "alt": "SAME", "marker": None}))
    assert run(t.persona_slots())["live"] == "usual"
    assert run(t.persona_slot_get("alt"))["live"] is False


def test_not_seeded_yet_usual_shows_her_current_persona(tmp_path):
    t = make(tmp_path, Link({"live": "CURRENT", "usual": None, "alt": None}))
    data = run(t.persona_slots())
    assert data["seeded"] is False and data["live"] is None
    got = run(t.persona_slot_get("usual"))
    assert got["content"] == "CURRENT" and got["live"] is True
    assert (tmp_path / "personas" / "usual.md").read_text() == "CURRENT"      # PC copy, like Pull persona


def test_save_and_switch_use_the_helper_with_text_on_stdin_only(tmp_path):
    link = Link({"live": "USUAL", "usual": "USUAL", "alt": "ALT"})
    t = make(tmp_path, link)
    evil = '"; sudo reboot; echo "'
    run(t.persona_slot_put("alt", evil))
    cmd, stdin = link.calls[-1]
    assert cmd == "sudo -n /usr/local/sbin/lato-persona-install save alt" and stdin == evil
    res = run(t.persona_slot_use("alt"))
    assert res["live"] == "alt"
    assert any(c == "sudo -n /usr/local/sbin/lato-persona-install use alt" and i is None for c, i in link.calls)


def test_save_reports_whether_she_got_it(tmp_path):
    assert run(make(tmp_path, Link(out="2026-11-15-120000 live")).persona_slot_put("alt", "x"))["live"] is True
    assert run(make(tmp_path, Link(out="2026-11-15-120000")).persona_slot_put("alt", "x"))["live"] is False


@pytest.mark.parametrize("slot", ["", "../persona", "usual; reboot", "ALT", "main"])
def test_unknown_slot_refused_before_ssh(tmp_path, slot):
    link = Link()
    t = make(tmp_path, link)
    for call in (t.persona_slot_get(slot), t.persona_slot_put(slot, "x"), t.persona_slot_use(slot)):
        with pytest.raises(ToolError) as e:
            run(call)
        assert e.value.status == 422
    assert link.calls == []


def test_blank_persona_refused(tmp_path):
    link = Link()
    with pytest.raises(ToolError):
        run(make(tmp_path, link).persona_slot_put("alt", "   \n"))
    assert link.calls == []


def test_demo_toggle_round_trip(tmp_path):
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=None)
    mon = Monitor(cfg)
    tools = DemoTools(DemoServer(mon, cfg), mon)
    tools._pause = lambda *_a, **_k: asyncio.sleep(0)
    usual = tools.s.persona
    assert run(tools.persona_slots())["seeded"] is False
    with pytest.raises(ToolError):
        run(tools.persona_slot_use("alt"))                        # nothing saved there yet
    assert run(tools.persona_slot_put("alt", "new her"))["live"] is False
    assert tools.s.persona == usual                                # saving alt doesn't change her
    run(tools.persona_slot_use("alt"))
    assert tools.s.persona == "new her" and run(tools.persona_slots())["live"] == "alt"
    assert run(tools.persona_slot_put("alt", "new her v2"))["live"] is True
    assert tools.s.persona == "new her v2"                         # she's on alt: saving it is live
    run(tools.persona_slot_use("usual"))
    assert tools.s.persona == usual                                # back to Usual, unchanged
    run(tools.persona_slot_put("alt", usual))                      # alt identical to usual + live
    assert run(tools.persona_slot_put("alt", "draft"))["live"] is False and tools.s.persona == usual


# ---- the real helper script, in bash against a temp folder (Linux; also runs on the server's test pass)
@pytest.fixture
def helper(tmp_path):
    if not shutil.which("bash") or os.name == "nt":
        pytest.skip("needs bash (Linux)")
    root = tmp_path / "opt"
    root.mkdir()
    src = HELPER.read_text(encoding="utf-8")
    src = src.replace("P=/opt/latochan/persona.md", f"P={root}/persona.md").replace("D=/opt/latochan/personas", f"D={root}/personas")
    src = src.replace("-o latochan -g latochan ", "")               # no latochan user in the test
    script = tmp_path / "helper"
    script.write_text(src, encoding="utf-8")
    (root / "persona.md").write_text("USUAL\n", encoding="utf-8")

    def call(*args, stdin=""):
        r = subprocess.run(["bash", str(script), *args], input=stdin, capture_output=True, text=True, timeout=30, check=False)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def read(name):
        p = root / name
        return p.read_text(encoding="utf-8") if p.exists() else None
    return call, read, root


def test_helper_toggle_flow(helper):
    call, read, root = helper
    code, out, _ = call("save", "alt", stdin="ALT\n")
    assert code == 0 and not out.endswith("live")
    assert read("personas/usual.md") == "USUAL\n"          # Usual kept before anything else happened
    assert read("persona.md") == "USUAL\n"                # saving alt didn't touch her
    code, out, _ = call("use", "alt")
    assert code == 0 and out.endswith("live") and read("persona.md") == "ALT\n"
    assert any(p.name.startswith("persona.md.bak-") for p in root.iterdir())
    code, out, _ = call("save", "alt", stdin="ALT 2\n")   # she's on alt: saving it is live
    assert out.endswith("live") and read("persona.md") == "ALT 2\n"
    code, out, _ = call("use", "usual")
    assert code == 0 and read("persona.md") == "USUAL\n"
    code, out, _ = call("use", "usual")                    # already on it: no change, no new backup needed
    assert code == 0


def test_helper_identical_slots_save_alt_stays_off(helper):
    call, read, root = helper
    call("save", "alt", stdin="USUAL\n")                   # alt = copy of usual (and of persona.md)
    code, out, _ = call("save", "alt", stdin="NEW LATO\n")
    assert code == 0 and not out.endswith("live") and read("persona.md") == "USUAL\n"
    call("use", "alt")
    assert read("persona.md") == "NEW LATO\n" and read("personas/.live") == "alt\n"
    call("use", "usual")
    assert read("personas/.live") == "usual\n"
    code, out, _ = call("save", "alt", stdin="NEW LATO 2\n")   # she's on usual: alt stays off
    assert not out.endswith("live") and read("persona.md") == "USUAL\n"
    code, out, _ = call("save", "usual", stdin="USUAL 2\n")     # ...and saving usual is live
    assert out.endswith("live") and read("persona.md") == "USUAL 2\n"


def test_helper_refuses_bad_input(helper):
    call, read, _ = helper
    assert call("use", "alt")[0] == 1                     # empty slot
    assert read("persona.md") == "USUAL\n"
    assert call("save", "alt", stdin="  \n")[0] == 1      # blank
    assert call("save", "../x", stdin="x")[0] == 2        # unknown slot
    assert call("use", "usual;reboot")[0] == 2
    assert call("rm")[0] == 2
    assert read("persona.md") == "USUAL\n"


def test_helper_without_arguments_is_unchanged(helper):
    call, read, _ = helper
    code, out, _ = call(stdin="FROM THE BAT\n")           # the Upload persona .bat / old Push persona path
    assert code == 0 and read("persona.md") == "FROM THE BAT\n" and read("personas/usual.md") is None
