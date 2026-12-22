"""Tests."""
import asyncio
import json
from pathlib import Path

import pytest

from latodash.config import AppConfig, SSHConfig
from latodash.journal import parse_entry
from latodash.monitor import Monitor
from latodash.ollama import EngineClient
from latodash.sshlink import RunResult
from latodash.tools import ToolError, Tools

STATUS = {"installed": True, "backend": "openai", "model": "qwen3.8-27b", "ctx": "16384", "profile": "qwen3.8-27b",
          "llama": "/opt/llama.cpp/b13373", "services": {"lato-llm": "active", "lato-embed": "active", "ollama": "inactive"},
          "health": {"engine": True, "embed": True}, "profiles": [{"name": "qwen3.8-27b", "ready": True}]}


class FakeLink:
    def __init__(self, result=RunResult(0, "", "")):
        self.calls, self.result = [], result

    async def run(self, command, *, input=None, timeout=30):
        self.calls.append((command, input))
        return self.result


def cfg(tmp_path):
    return AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")), latochan_dir=tmp_path)


def make(tmp_path, result=RunResult(0, "", "")):
    c = cfg(tmp_path)
    link = FakeLink(result)
    return Tools(link, Monitor(c), c), link


def run(coro):
    return asyncio.run(coro)


def test_brain_reads_the_ctl_status(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "noise\n" + json.dumps(STATUS), ""))
    st = run(tools.engine())
    assert link.calls[0][0] == "sudo -n /usr/local/sbin/lato-engine-ctl status --json"
    assert st["profile"] == "qwen3.8-27b" and tools.mon.on_engine()


def test_brain_not_installed(tmp_path):
    tools, _ = make(tmp_path, RunResult(1, "", "sudo: /usr/local/sbin/lato-engine-ctl: command not found"))
    st = run(tools.engine())
    assert st["installed"] is False and "not found" in st["output"]


def test_switch_only_to_a_profile_name(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "latochan now on llama.cpp (qwen4-35b-a3b)", ""))
    res = run(tools.engine_use("qwen4-35b-a3b"))
    assert res["ok"] and link.calls[-1][0] == "sudo -n /usr/local/sbin/lato-engine-ctl use qwen4-35b-a3b"
    for bad in ("x; reboot", "../etc", "", "embed", "a" * 65):
        with pytest.raises(ToolError) as exc:
            run(tools.engine_use(bad))
        assert exc.value.status == 422


def test_ollama_model_switch_is_refused_on_llama_cpp(tmp_path):
    tools, _ = make(tmp_path)
    tools.mon.engine = {"backend": "openai"}
    with pytest.raises(ToolError) as exc:
        run(tools.set_live_model("latochan-qwen27"))
    assert exc.value.status == 409


def test_bot_on_starts_her_engine(tmp_path):
    tools, link = make(tmp_path, RunResult(0, "active", ""))
    tools.mon.engine = {"backend": "openai"}
    run(tools.bot_power(True))
    cmds = [c for c, _ in link.calls]
    assert any(c.startswith("sudo -n systemctl enable --now lato-llm.service") for c in cmds)
    assert not any("ollama.service" in c for c in cmds)


def test_engine_alerts_and_no_ollama_alerts(tmp_path):
    mon = Monitor(cfg(tmp_path))
    mon.link = {"state": "connected", "error": None}
    mon.last_metrics_at = mon.server_now() if hasattr(mon, "server_now") else None
    mon.ingest_metrics({"t": 1e9, "services": {"ollama.service": {"active": "inactive", "enabled": "disabled"}},
                        "ollama": {"ok": False, "error": "refused"},
                        "engine": {"backend": "openai", "ok": False, "error": "URLError", "embed_ok": False}})
    keys = {a["id"] for a in mon.alerts()}
    assert "engine" in keys and "embed" in keys and "ollama" not in keys


def test_bot_engine_line_is_an_api_call(tmp_path):
    mon = Monitor(cfg(tmp_path))
    line = "2026-12-16 15:00:00,000 INFO ENGINE slot=1 where=dm prompt_new=44 cached=7544 gen=120 tps=61.3 secs=2.0"
    ev = mon.ingest_entry({"MESSAGE": line, "__REALTIME_TIMESTAMP": "1797433200000000", "_SYSTEMD_UNIT": "latochan.service"})
    assert ev.kind == "engine" and ev.data["slot"] == "1" and ev.data["cached"] == 7544
    call = mon.api_calls[-1]
    assert call["service"] == "engine" and call["latency_ms"] == 2000 and "slot 1, dm" in call["path"]


def test_lato_llm_logs_are_engine_lines():
    ev = parse_entry({"MESSAGE": "slot print_timing: id  0 | task 750 |        eval time =    5429.22 ms /   191 tokens "
                                 "(   28.57 ms per token,    35.00 tokens per second)",
                      "__REALTIME_TIMESTAMP": "1797433200000000", "_SYSTEMD_UNIT": "lato-llm.service"})
    assert ev.source == "engine" and ev.kind == "t_eval" and ev.data["tps"] == 35.0


def test_engine_chat_body_and_final_chunk():
    body = EngineClient.body({"messages": [{"role": "user", "content": "hi"}], "think": True,
                              "options": {"num_ctx": 8192, "num_predict": 300, "temperature": 0.7}})
    assert body["chat_template_kwargs"] == {"enable_thinking": True} and body["max_tokens"] == 300
    assert body["temperature"] == 0.7 and body["stream"] and "options" not in body
    fin = EngineClient.final_chunk({"predicted_n": 40, "predicted_ms": 800, "prompt_n": 50, "prompt_ms": 100,
                                    "cache_n": 7000}, "stop")
    assert fin["done"] and fin["eval_count"] == 40 and fin["eval_duration"] == 800e6 and fin["cached"] == 7000


def load_collector(monkeypatch):
    import importlib.util
    import sys
    src = Path(__file__).resolve().parents[1] / "latodash" / "remote" / "collector.py"
    monkeypatch.setattr(sys, "argv", ["collector.py", "{}"])
    spec = importlib.util.spec_from_file_location("collector_engine_under_test", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_collector_engine_section(tmp_path, monkeypatch):
    collector = load_collector(monkeypatch)
    f = tmp_path / "backend.env"
    f.write_text("LLM_BACKEND=openai\nLLM_MODEL=qwen3.8-27b\nDISCORD_BOT_TOKEN=never\n")
    monkeypatch.setattr(collector, "BACKEND_FILE", str(f))
    assert collector.backend_info() == {"LLM_BACKEND": "openai", "LLM_MODEL": "qwen3.8-27b"}
    assert collector.live_model() == "qwen3.8-27b"

    def fake_get(base, path, timeout=4):
        if path == "/props":
            return {"default_generation_settings": {"n_ctx": 24576}, "total_slots": 2, "model_alias": "qwen3.8-27b"}, 3.0
        return [{"id": 0, "is_processing": True, "n_ctx": 24576}, {"id": 1, "is_processing": False, "n_ctx": 24576}], 1.0
    monkeypatch.setattr(collector, "engine_get", fake_get)
    out = collector.engine_section()
    assert out["ok"] and out["ctx"] == 24576 and [s["busy"] for s in out["slots"]] == [True, False]
    f.write_text("LLM_BACKEND=ollama\n")
    assert collector.engine_section() == {"backend": "ollama", "model": None, "ok": False}
