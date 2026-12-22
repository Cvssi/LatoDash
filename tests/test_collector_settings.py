"""The remote collector asks sudo for LatoChan's model rarely, not every 10 s (stdlib only; sudo is faked)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "latodash" / "remote" / "collector.py"


def load(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["collector.py", json.dumps({"settings": str(tmp_path / "settings.json")})])
    spec = importlib.util.spec_from_file_location("collector_settings_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / "settings.json").write_text('{"gif_chance": 40}')
    env = tmp_path / "latochan.env"
    env.write_text("x")
    os.utime(env, (1000, 1000))
    monkeypatch.setattr(mod, "ENV_FILE", str(env))
    monkeypatch.setattr(mod, "BACKEND_FILE", str(tmp_path / "no-backend.env"))   # before lato-engine-ctl ran
    clock = [5000.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
    calls = []
    model = ["latochan-orion"]

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, model[0] + "\n", "")
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    return mod, clock, calls, model, env


def test_model_is_cached_between_samples(monkeypatch, tmp_path):
    mod, clock, calls, model, env = load(monkeypatch, tmp_path)
    for _ in range(11):                       # 11 samples, 10 s apart = 110 s
        s = mod.settings_section()
        assert s == {"gif_chance": 40, "live_model": "latochan-orion"}   # every sample still carries the model
        clock[0] += 10
    assert len(calls) == 1 and calls[0][:2] == ["sudo", "-n"]
    clock[0] += 10                            # past MODEL_EVERY: ask again
    model[0] = "latochan-mero"
    assert mod.settings_section()["live_model"] == "latochan-mero" and len(calls) == 2


def test_env_file_change_refreshes_at_once(monkeypatch, tmp_path):
    mod, clock, calls, model, env = load(monkeypatch, tmp_path)
    mod.settings_section()
    model[0] = "latochan-mero"
    os.utime(env, (2000, 2000))               # lato-set-model rewrote the env file
    clock[0] += 10
    assert mod.settings_section()["live_model"] == "latochan-mero" and len(calls) == 2


def test_sudo_failure_keeps_last_value(monkeypatch, tmp_path):
    mod, clock, calls, model, env = load(monkeypatch, tmp_path)
    assert mod.settings_section()["live_model"] == "latochan-orion"
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "sudo: a password is required"))
    clock[0] += 200
    assert mod.settings_section()["live_model"] == "latochan-orion"
