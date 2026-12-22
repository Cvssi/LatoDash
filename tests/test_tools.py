import asyncio
import json
from pathlib import Path

import pytest

from latodash.config import AppConfig, SSHConfig
from latodash.monitor import Monitor
from latodash.sshlink import RunResult
from latodash.tools import ToolError, Tools


class FakeLink:
    def __init__(self, result=RunResult(0, "", "")):
        self.calls = []
        self.result = result

    async def run(self, command, *, input=None, timeout=30):
        self.calls.append((command, input))
        return self.result


def make(tmp_path, result=RunResult(0, "", "")):
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=tmp_path)
    link = FakeLink(result)
    return Tools(link, Monitor(cfg), cfg), link


def run(coro):
    return asyncio.run(coro)


def test_user_text_only_goes_over_stdin(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "sent 1", ""))
    evil = '"; sudo reboot; echo "'
    run(tools.say(evil))
    cmd, stdin = link.calls[0]
    assert evil not in cmd and stdin == evil
    assert cmd == 'sudo -n lato-say "$(cat)"'


def test_persona_upload_keeps_pc_copy_and_backup(tmp_path):
    (tmp_path / "persona.md").write_text("old")
    tools, link = make(tmp_path, RunResult(0, "2026-10-28-171500\n", ""))
    res = run(tools.persona_put("new persona"))
    assert res["backup"].endswith(".bak-2026-10-28-171500")
    assert (tmp_path / "persona.md").read_text() == "new persona"
    assert (tmp_path / "persona.md.pc-backup").read_text() == "old"
    cmd, stdin = link.calls[0]
    assert stdin == "new persona" and cmd == "sudo -n /usr/local/sbin/lato-persona-install"


def test_empty_persona_refused(tmp_path):
    tools, link = make(tmp_path)
    with pytest.raises(ToolError) as exc:
        run(tools.persona_put("   "))
    assert exc.value.status == 422 and not link.calls


def test_sudo_password_reported(tmp_path):
    tools, _ = make(tmp_path, RunResult(1, "", "sudo: a password is required"))
    with pytest.raises(ToolError) as exc:
        run(tools.restart_bot())
    assert exc.value.status == 403 and "sudoers" in exc.value.message


def test_thinking_parses_output(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "thinking: [ON]  (slower)", ""))
    assert run(tools.thinking("on"))["thinking"] is True
    assert link.calls[0][0] == "lato-config thinking on"
    with pytest.raises(ToolError):
        run(tools.thinking("sideways"))


def test_memory_list_rejects_odd_names(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "ok", ""))
    run(tools.memory_list("ivor"))
    assert link.calls[0][0] == "lato-memory list ivor"
    with pytest.raises(ToolError):
        run(tools.memory_list("x; rm -rf /"))


def test_switch_model_validates_and_quotes(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "latochan now on latochan-orion", ""))
    run(tools.set_live_model("latochan-orion"))
    assert link.calls[-1][0] == "sudo -n /usr/local/sbin/lato-set-model latochan-orion"
    with pytest.raises(ToolError):
        run(tools.set_live_model("x; reboot"))


# ---- v1.0.1: bot settings + gif library --------------------------------------------------------------
LATOCHAN = Path(__file__).resolve().parents[1] / "latodash" / "vendor"


def test_settings_apply_sends_json_over_stdin(tmp_path):
    out = json.dumps({"values": {"thinking": False}})
    tools, link = make(tmp_path, RunResult(0, out, ""))
    res = run(tools.bot_settings_apply({"thinking": False, "gif_chance": 40}))
    cmd, stdin = link.calls[0]
    assert cmd == "lato-config apply" and json.loads(stdin) == {"thinking": False, "gif_chance": 40}
    assert res["values"]["thinking"] is False
    assert tools.mon.settings["thinking"] is False


@pytest.mark.parametrize("bad", [{}, {"Bad Key": 1}, {"x; reboot": 1}, {"thinking": [1]}, {"thinking": "x" * 40}])
def test_settings_apply_rejects_odd_input(tmp_path, bad):
    tools, link = make(tmp_path)
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings_apply(bad))
    assert exc.value.status == 422 and not link.calls


def test_server_rejection_becomes_422(tmp_path):
    tools, _ = make(tmp_path, RunResult(1, "", "rejected: gif_chance: must be between 0 and 100\n"))
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings_apply({"gif_chance": 500}))
    assert exc.value.status == 422 and "between 0 and 100" in exc.value.message


def test_unexpected_server_output_is_502(tmp_path):
    tools, _ = make(tmp_path, RunResult(0, "not json", ""))
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings())
    assert exc.value.status == 502


def test_reset_quotes_keys(tmp_path):
    tools, link = make(tmp_path, RunResult(0, json.dumps({"values": {}}), ""))
    run(tools.bot_settings_reset(["gif_chance", "sass"]))
    assert link.calls[0][0] == "lato-config reset gif_chance sass"
    with pytest.raises(ToolError):
        run(tools.bot_settings_reset(["x; rm -rf /"]))


def test_gif_request_validation(tmp_path):
    tools, link = make(tmp_path, RunResult(0, json.dumps({"added": 1, "removed": 0, "moods": {}}), ""))
    run(tools.gifs_apply("add", {"happy": ["https://x.io/a.gif"]}))
    cmd, stdin = link.calls[0]
    assert cmd == "lato-gifs apply" and json.loads(stdin) == {"op": "add", "moods": {"happy": ["https://x.io/a.gif"]}}
    for op, moods in [("nuke", {"happy": []}), ("add", {}), ("add", {"../etc": ["https://a.b/c"]}),
                      ("add", {"Happy": ["https://a.b/c"]}), ("add", {"happy": ["h" * 600]}), ("add", {"happy": "https://a.b/c"})]:
        with pytest.raises(ToolError) as exc:
            run(tools.gifs_apply(op, moods))
        assert exc.value.status == 422
    assert len(link.calls) == 1


def test_pc_gif_folder_roundtrip(tmp_path):
    gifs = tmp_path / "gifs"
    (gifs / "happy").mkdir(parents=True)
    (gifs / "happy" / "links.txt").write_text("# comment\nhttps://a.io/1.gif\nhttps://a.io/1.gif\nhttp://bad.io/x\n\nhttps://a.io/2.gif\n")
    (gifs / "Not A Mood").mkdir()
    (gifs / "Not A Mood" / "links.txt").write_text("https://a.io/zzz\n")
    (gifs / "sad").mkdir()
    (gifs / "sad" / "links.txt").write_text("# nothing yet\n")
    reply = json.dumps({"added": 2, "removed": 0, "skipped": [], "moods": {}})
    tools, link = make(tmp_path, RunResult(0, reply, ""))
    pc = run(tools.gifs_pc())
    assert pc["moods"] == {"happy": ["https://a.io/1.gif", "https://a.io/2.gif"], "sad": []}
    run(tools.gifs_import_pc("add"))
    sent = json.loads(link.calls[-1][1])
    assert sent == {"op": "add", "moods": {"happy": ["https://a.io/1.gif", "https://a.io/2.gif"]}}   # empty moods never sent
    run(tools.gifs_import_pc("replace"))
    assert json.loads(link.calls[-1][1])["op"] == "replace"
    with pytest.raises(ToolError):
        run(tools.gifs_import_pc("merge"))


def test_pc_export_keeps_backup(tmp_path):
    (tmp_path / "gifs" / "happy").mkdir(parents=True)
    (tmp_path / "gifs" / "happy" / "links.txt").write_text("https://old.io/x\n")
    reply = json.dumps({"moods": {"happy": ["https://new.io/y"], "sad": [], "Bad Name": ["https://z"]}})
    tools, _ = make(tmp_path, RunResult(0, reply, ""))
    res = run(tools.gifs_export_pc())
    assert (tmp_path / "gifs" / "happy" / "links.txt").read_text() == "https://new.io/y\n"
    assert (tmp_path / "gifs" / "happy" / "links.txt.pc-backup").read_text() == "https://old.io/x\n"
    assert (tmp_path / "gifs" / "sad" / "links.txt").read_text() == ""
    assert not (tmp_path / "gifs" / "Bad Name").exists() and res["written"] == 2


def test_no_pc_folder_is_a_clean_error():
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")))
    tools = Tools(FakeLink(), Monitor(cfg), cfg)
    with pytest.raises(ToolError) as exc:
        run(tools.gifs_pc())
    assert exc.value.status == 409


@pytest.mark.skipif(not (LATOCHAN / "botsettings.py").exists(), reason="latochan folder not next to the dashboard")
def test_demo_bot_uses_real_rules():
    from latodash.demo import DemoBot
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=LATOCHAN)
    bot = DemoBot(cfg)
    assert bot.ok and bot.doc()["values"]["thinking"] is False          # the bot's default since 2.8.0 (fail closed)
    bot.bs.write_patch({"thinking": True, "gif_chance": 35}, bot.settings_path)
    assert bot.values()["thinking"] is True and bot.values()["gif_chance"] == 35
    with pytest.raises(ToolError) as exc:
        bot.guard(bot.bs.write_patch, {"gif_chance": 999}, bot.settings_path)
    assert exc.value.status == 422
    assert "happy" in bot.gs.all_moods()


def test_bot_power_uses_exact_sudoers_commands(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "active\nlogged in", ""))
    res = run(tools.bot_power(True))
    assert res["on"] is True and res["state"] == "active"
    assert link.calls[0][0].startswith("sudo -n systemctl enable --now ollama.service && ")  # she needs Ollama
    assert link.calls[-1][0].startswith("sudo -n systemctl enable --now latochan.service && ")
    tools, link = make(tmp_path, RunResult(3, "inactive", ""))
    res = run(tools.bot_power(False))
    assert res["on"] is False and res["state"] == "inactive"
    assert link.calls[-1][0].startswith("sudo -n systemctl disable --now latochan.service; ")
    rules = (Path(__file__).parent.parent / "server" / "sudoers-latodash").read_text()
    for verb in ("enable", "disable"):
        assert f"NOPASSWD: /usr/bin/systemctl {verb} --now latochan.service" in rules


def test_friends_user_input_only_over_stdin_and_validated(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"friends": [{"id": "100000000000001200", "name": "leo"}]}', ""))
    res = run(tools.friends_apply("add", "100000000000001200", "leo; rm -rf /"))
    cmd, stdin = link.calls[-1]
    assert cmd == "lato-friends apply"
    assert json.loads(stdin) == {"op": "add", "id": "100000000000001200", "name": "leo; rm -rf /"}
    assert res["friends"][0]["id"] == "100000000000001200"
    for bad in ("123", "x; reboot", ""):
        with pytest.raises(ToolError):
            run(tools.friends_apply("add", bad))
    with pytest.raises(ToolError):
        run(tools.friends_apply("nuke", "100000000000001200"))


def test_friends_rejection_is_a_422(tmp_path):
    tools, _ = make(tmp_path, RunResult(1, "", "rejected: that's you: you're always her owner"))
    with pytest.raises(ToolError) as exc:
        run(tools.friends_apply("add", "100000000000000700"))
    assert exc.value.status == 422 and "owner" in exc.value.message


def test_lights_apply_validated_and_stdin_only(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"device": "living room lamp", "state": {"on": true}}', ""))
    run(tools.lights_apply({"device": "living room lamp", "color": "blue", "brightness": 40, "extra": "rm -rf /"}))
    cmd, stdin = link.calls[-1]
    assert cmd == "/usr/local/sbin/lato-lights apply"
    assert json.loads(stdin) == {"device": "living room lamp", "color": "blue", "brightness": 40}
    for bad in ({"device": ""}, {"device": "lamp", "power": "explode"}, {"device": "lamp", "brightness": 0},
                {"device": "lamp", "brightness": True}, {"device": "lamp", "color": "ultraviolet"}, {"device": "x" * 41}):
        with pytest.raises(ToolError):
            run(tools.lights_apply(bad))


def test_reminders_use_fixed_sudo_command_and_stdin(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"reminders": [], "tz": "Europe/London"}', ""))
    run(tools.reminders_apply({"op": "add", "text": "router; rm -rf /", "when": "2026-11-09T10:00"}))
    cmd, stdin = link.calls[-1]
    assert cmd == "sudo -n /usr/local/sbin/lato-reminders-edit"
    assert json.loads(stdin) == {"op": "add", "text": "router; rm -rf /", "when": "2026-11-09T10:00"}
    run(tools.reminders_apply({"op": "remove", "id": "a1b2c3d4"}))
    assert json.loads(link.calls[-1][1]) == {"op": "remove", "id": "a1b2c3d4"}
    for bad in ({"op": "add", "text": ""}, {"op": "add", "text": "x", "when": "next tuesday"},
                {"op": "remove", "id": "../../etc"}, {"op": "explode"}):
        with pytest.raises(ToolError):
            run(tools.reminders_apply(bad))
    rules = (Path(__file__).parent.parent / "server" / "sudoers-latodash").read_text()
    assert "NOPASSWD: /usr/local/sbin/lato-reminders-edit" in rules


def test_brain_cli_uses_full_prompt(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "persona\n\nrules\n\nmodules", ""))
    assert run(tools.persona_text()) == "persona\n\nrules\n\nmodules"
    assert link.calls[0][0] == "lato-prompt --raw"


def test_prompt_sizes(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "persona  4500 chars\ntotal  9000 chars\n", ""))
    assert run(tools.prompt_info())["output"].endswith("total  9000 chars")
    assert link.calls[0][0] == "lato-prompt"


def test_friend_trust_ops(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"friends": [{"id": "100000000000001200", "name": "leo", "trusted": true}]}', ""))
    res = run(tools.friends_apply("trust", "100000000000001200"))
    cmd, stdin = link.calls[0]
    assert cmd == "lato-friends apply" and json.loads(stdin)["op"] == "trust"
    assert res["friends"][0]["trusted"] is True


def test_text_limits_count_characters_not_bytes(tmp_path):
    # Emoji are 4 bytes each: a 1999-character message is fine for Discord and must not be refused as "too large".
    tools, link = make(tmp_path, RunResult(0, "sent", ""))
    run(tools.say("😀" * 1999))
    assert link.calls[0][1] == "😀" * 1999
    with pytest.raises(ToolError) as exc:
        run(tools.say("😀" * 2001))
    assert exc.value.status == 413 and exc.value.message == "message is longer than 2000 characters"
    tools, link = make(tmp_path, RunResult(0, '{"reminders": []}', ""))
    run(tools.reminders_apply({"op": "add", "text": "🎂" * 300}))
    with pytest.raises(ToolError) as exc:
        run(tools.reminders_apply({"op": "add", "text": "🎂" * 301}))
    assert "300 characters" in exc.value.message
    tools, link = make(tmp_path, RunResult(0, '{"friends": []}', ""))
    run(tools.friends_apply("add", "100000000000001200", "✨" * 32))
    with pytest.raises(ToolError) as exc:
        run(tools.friends_apply("add", "100000000000001200", "✨" * 33))
    assert "32 characters" in exc.value.message and len(link.calls) == 1


def test_byte_limit_message_is_honest():
    from latodash.tools import check_text
    with pytest.raises(ToolError) as exc:
        check_text("x" * 200, limit=128, what="name")
    assert exc.value.message == "name is larger than 128 bytes"


def test_say_channel_must_be_exactly_digits_and_is_quoted(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "sent", ""))
    run(tools.say("hi", "1234567890123456"))
    assert link.calls[0][0] == "sudo -n lato-say -c 1234567890123456 \"$(cat)\""
    for bad in ("1234567890123456\n", "1234567890123456\nreboot", " 1234567890123456", "12345"):
        with pytest.raises(ToolError):
            run(tools.say("hi", bad))
    assert len(link.calls) == 1


def test_ids_and_names_reject_a_trailing_newline(tmp_path):
    from latodash.ollama import valid_model
    tools, link = make(tmp_path, RunResult(0, "{}", ""))
    with pytest.raises(ToolError):
        run(tools.friends_apply("add", "100000000000001200\n"))
    with pytest.raises(ToolError):
        run(tools.memory_list("leo\n"))
    with pytest.raises(ToolError):
        run(tools.bot_settings_reset(["gif_chance\n"]))
    assert not link.calls
    assert valid_model("latochan-orion:latest") == "latochan-orion:latest"
    with pytest.raises(ValueError):
        valid_model("latochan-orion\n")


def test_settings_accept_as_many_keys_as_the_api(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"values": {}}', ""))
    many = {"k_" + "a" * (i // 26) + chr(97 + i % 26): True for i in range(300)}
    run(tools.bot_settings_apply(many))
    assert json.loads(link.calls[0][1]) == many
    run(tools.bot_settings_reset(list(many)))
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings_apply({**many, "one_more": 1}))
    assert "too many changes" in exc.value.message
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings_reset([*many, "one_more"]))
    assert "too many settings" in exc.value.message
    with pytest.raises(ToolError) as exc:
        run(tools.bot_settings_apply({}))
    assert exc.value.message == "nothing to save"
    assert len(link.calls) == 2


# ---- GPU services (Ollama / ComfyUI off switch)
def test_bot_off_can_free_the_gpus(tmp_path):
    tools, link = make(tmp_path, RunResult(3, "inactive", ""))
    res = run(tools.bot_power(False, free_gpus=True))
    cmds = [c for c, _ in link.calls]
    assert cmds[0].startswith("sudo -n systemctl disable --now latochan.service; ")
    assert cmds[1].startswith("sudo -n systemctl disable --now ollama.service && ")
    assert cmds[2].startswith("sudo -n systemctl disable --now lato-llm.service && ")    # llama.cpp holds the cards too
    assert cmds[3].startswith("sudo -n systemctl disable --now comfyui.service && ")
    assert res["gpu_services"] == {"ollama.service": "inactive", "lato-llm.service": "inactive", "comfyui.service": "inactive"}
    tools, link = make(tmp_path, RunResult(3, "inactive", ""))
    run(tools.bot_power(False))
    assert len(link.calls) == 1                     # plain off leaves Ollama alone


def test_gpu_service_only_known_units_and_checks_result(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "active", ""))
    res = run(tools.gpu_service("comfyui.service", True))
    assert res["state"] == "active" and link.calls[-1][0].startswith("sudo -n systemctl enable --now comfyui.service && ")
    with pytest.raises(ToolError) as exc:
        run(tools.gpu_service("latochan.service", False))
    assert exc.value.status == 422
    tools, link = make(tmp_path, RunResult(0, "active", ""))    # still running after "off" -> error
    with pytest.raises(ToolError):
        run(tools.gpu_service("ollama.service", False))
    rules = (Path(__file__).parent.parent / "server" / "sudoers-latodash").read_text()
    for unit in ("ollama.service", "comfyui.service"):
        for verb in ("enable", "disable"):
            assert f"NOPASSWD: /usr/bin/systemctl {verb} --now {unit}" in rules


# ---- load her model after a reboot (lato-preload.service)
def test_preload_switch_enables_only_and_checks_result(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "enabled", ""))
    res = run(tools.preload(True))
    assert res["state"] == "enabled"
    assert link.calls[-1][0].startswith("sudo -n systemctl enable lato-preload.service 2>&1; ")
    assert "--now" not in link.calls[-1][0]                   # nothing loads when you flip the switch
    tools, link = make(tmp_path, RunResult(1, "disabled", ""))
    assert run(tools.preload(False))["state"] == "disabled"
    assert link.calls[-1][0].startswith("sudo -n systemctl disable lato-preload.service 2>&1; ")
    tools, link = make(tmp_path, RunResult(1, "Failed to enable unit: Unit file lato-preload.service does not exist.\n", ""))
    with pytest.raises(ToolError) as exc:
        run(tools.preload(True))
    assert exc.value.status == 502
    rules = (Path(__file__).parent.parent / "server" / "sudoers-latodash").read_text()
    for verb in ("enable", "disable"):
        assert f"NOPASSWD: /usr/bin/systemctl {verb} lato-preload.service" in rules


def test_preload_script_matches_her_requests():
    script = (Path(__file__).parent.parent / "server" / "lato-preload").read_text()
    assert "LLM_MODEL" in script and "NUM_CTX" in script and '"keep_alive\\":\\"24h' in script
    unit = (Path(__file__).parent.parent / "server" / "lato-preload.service").read_text()
    assert "Type=simple" in unit and "WantedBy=multi-user.target" in unit


# -- her self-alerts card (LatoChan 2.15): read-only, no sudo ------------------------------------------
def _alerts_stdout(health, state, enabled="true", now=1_800_000_000):
    from latodash.tools import _SEP
    return f"{json.dumps(health) if health is not None else ''}\n{_SEP}\n{json.dumps(state) if state is not None else ''}\n{_SEP}\n{enabled}\n{_SEP}\n{now}\n"


HEALTH = {"time": 1_800_000_000 - 30, "kernel": "7.0.0-44-generic", "driver": "615.71.09", "gpus_expected": 2, "gpu_error": "",
          "gpus": [{"index": 0, "name": "RTX 3080", "temp": 67.0, "power": 118.0, "limit": 165.0, "util": 0.0, "bus": "x"}],
          "failed_units": ["gpu-power-limit.service"], "services": {"ollama": True, "homeassistant": False},
          "disk": {"/": {"used_pct": 57.5, "free_gb": 181.4}}, "memory": {"avail_pct": 90.3, "avail_gb": 57.5},
          "xid": [], "units": {}, "prev_boot": {"known": True, "clean": False, "ended": 1, "started_again": 2, "last_gpus": [1]}}


def test_bot_alerts_reads_two_files_without_sudo(tmp_path):
    state = {"active": {"homeassistant": {"first": 10, "sent": 20, "level": "warning", "what": "home assistant isn't answering", "n": 3},
                        "driver": {"first": 30, "sent": 40, "level": "critical", "what": "the nvidia driver isn't loaded", "n": 2},
                        "disk:/": {"first": 5, "sent": 0, "level": "warning", "what": "the disk is nearly full", "n": 9}},
             "events": ["outage:abc"], "held": [{"key": "restart:latochan:x:1", "what": "you crashed and got restarted"}],
             "pending": {"sent": 40, "answered": False, "escalated": True, "friend": "robin", "ids": [1], "cid": 2}}
    tools, link = make(tmp_path, RunResult(0, _alerts_stdout(HEALTH, state), ""))
    d = run(tools.bot_alerts())
    cmd, stdin = link.calls[0]
    assert "sudo" not in cmd and stdin is None
    assert "/run/lato-health/health.json" in cmd and "/var/lib/latochan/mod/alerts/state.json" in cmd
    assert d["enabled"] is True
    assert d["check"] == {"installed": True, "age_s": 30, "fresh": True}
    assert [a["key"] for a in d["open"]] == ["driver", "disk:/", "homeassistant"]      # critical first, then oldest
    assert d["open"][1]["held"] is True and d["open"][1]["told"] is False
    assert d["later"] == [{"key": "restart:latochan:x:1", "what": "you crashed and got restarted"}]
    assert d["waiting"] == {"since": 40, "answered": False, "escalated": True, "friend": "robin", "test": False}
    s = d["server"]
    assert s["failed_units"] == ["gpu-power-limit.service"] and s["services"]["homeassistant"] is False
    assert s["last_boot"] == {"clean": False, "ended": 1, "started_again": 2}
    assert "bus" not in s["gpus"][0]


def test_bot_alerts_without_the_check_or_her_state(tmp_path):
    from latodash.tools import bot_alerts_summary
    d = bot_alerts_summary("", "", "", 1_800_000_000)
    assert d["enabled"] is None and d["check"]["installed"] is False and "server" not in d
    assert d["open"] == [] and d["waiting"] is None
    d = bot_alerts_summary(json.dumps({**HEALTH, "time": 1_800_000_000 - 900}), "{not json", "false", 1_800_000_000)
    assert d["enabled"] is False and d["check"] == {"installed": True, "age_s": 900, "fresh": False}
    assert d["open"] == []


def test_bot_alerts_server_down_is_a_clear_error(tmp_path):
    from latodash.sshlink import LinkDown
    tools, link = make(tmp_path)

    async def down(*a, **k):
        raise LinkDown("no route")
    link.run = down
    with pytest.raises(ToolError) as e:
        run(tools.bot_alerts())
    assert e.value.status == 503


def test_bot_alerts_hides_a_finished_test_run():
    from latodash.tools import bot_alerts_summary
    pend = {"sent": 40, "answered": False, "escalated": True, "friend": "Theo", "test": {"friend": 1, "name": "Theo"}}
    d = bot_alerts_summary(json.dumps(HEALTH), json.dumps({"active": {}, "pending": pend}), "true", 1_800_000_000)
    assert d["waiting"] is None
    running = {**pend, "escalated": False}
    d = bot_alerts_summary(json.dumps(HEALTH), json.dumps({"active": {}, "pending": running}), "true", 1_800_000_000)
    assert d["waiting"]["test"] is True and d["waiting"]["escalated"] is False


def test_playtime_reads_without_sudo_and_optout_is_validated(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"people": [], "since": null, "now": 1}', ""))
    assert run(tools.playtime()) == {"people": [], "since": None, "now": 1}
    assert link.calls[0][0] == "lato-playtime --json"
    tools, link = make(tmp_path, RunResult(0, '{"shows": [], "games": []}', ""))
    assert run(tools.watched()) == {"shows": [], "games": []} and link.calls[0][0] == "lato-watched --json"
    tools, link = make(tmp_path, RunResult(0, '{"ok": true, "id": "100000000000001200", "optout": true}', ""))
    assert run(tools.playtime_optout("100000000000001200", True))["optout"] is True
    assert link.calls[0][0] == "lato-playtime optout 100000000000001200 on"
    for bad in ("", "1; rm -rf /", "123", "100000000000001200 "):
        with pytest.raises(ToolError):
            run(tools.playtime_optout(bad, True))
    assert len(link.calls) == 1


def test_reply_lag_and_model_reloads(tmp_path):
    now = 1_800_000_000
    lag = {"turns": [[now - 5000, 900], [now - 600, 12], [now - 300, 20.5], [now - 10, 200]]}
    health = {**HEALTH, "model": {"loaded": [{"name": "x", "ctx": 8192}], "reloads": 4, "clients": ["latochan", "owner"]}}
    tools, link = make(tmp_path, RunResult(0, _alerts_stdout(health, {}) + "---LATODASH-SEP---\n" + json.dumps(lag), ""))
    d = run(tools.bot_alerts())
    assert "/var/lib/latochan/lag.json" in link.calls[0][0]
    assert d["lag"] == {"replies": 3, "typical": 20.5, "slowest": 200.0}           # the last hour only
    assert d["server"]["model"]["reloads"] == 4
    tools, link = make(tmp_path, RunResult(0, _alerts_stdout(HEALTH, {}), ""))     # a bot from before 2.17
    d = run(tools.bot_alerts())
    assert d["lag"] is None and d["server"]["model"] is None


def test_state_and_cancel(tmp_path):
    tools, link = make(tmp_path, RunResult(0, '{"jobs": [], "mood": null, "feedback": null}', ""))
    assert run(tools.state())["jobs"] == []
    assert link.calls[0][0] == "lato-state json"
    tools, link = make(tmp_path, RunResult(0, '{"ok": true, "id": 7}', ""))
    assert run(tools.state_cancel(7))["ok"] is True
    assert link.calls[0][0] == "lato-state cancel 7"
    for bad in (0, -1, True, "7; rm -rf /", 10**9):
        with pytest.raises(ToolError):
            run(tools.state_cancel(bad))
    assert len(link.calls) == 1
