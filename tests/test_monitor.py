from pathlib import Path

from latodash.config import AppConfig, SSHConfig
from latodash.monitor import Monitor

CFG = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")))
T0 = 1_793_200_000


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def e(ts, msg, unit="ollama.service", cursor=None):
    d = {"__REALTIME_TIMESTAMP": str(int(ts * 1e6)), "MESSAGE": msg, "PRIORITY": "6", "_SYSTEMD_UNIT": unit}
    if cursor:
        d["__CURSOR"] = cursor
    return d


def bot(ts, msg):
    return e(ts, f"2026-10-28 16:19:09,123 INFO {msg}", "latochan.service")


def conversation(mon, ts, task=7, gen_tokens=41, prompt_tokens=887):
    mon.ingest_entry(bot(ts, "IN   #general | owner: hi"))
    mon.ingest_entry(e(ts + .1, f"slot launch_slot_: id  0 | task {task} | processing task, is_child = 0"))
    mon.ingest_entry(e(ts + .2, f"slot   operator(): id  0 | task {task} | new prompt, n_ctx_slot = 8192, n_keep = 4, task.n_tokens = 3660"))
    mon.ingest_entry(e(ts + 5, f"slot print_timing: id  0 | task {task} | prompt processing, n_tokens =    375, progress = 0.50, t =   5.25 s / 71.46 tokens per second"))
    mon.ingest_entry(e(ts + 13, f"slot print_timing: id  0 | task {task} | prompt eval time =   11643.20 ms /   {prompt_tokens} tokens (   13.13 ms per token,    76.18 tokens per second)"))
    mon.ingest_entry(e(ts + 13, f"slot print_timing: id  0 | task {task} |        eval time =    2047.97 ms /    {gen_tokens} tokens (   51.20 ms per token,    19.53 tokens per second)"))
    mon.ingest_entry(e(ts + 13, f"slot print_timing: id  0 | task {task} |       total time =   13691.18 ms /   928 tokens"))
    mon.ingest_entry(e(ts + 13, f"slot      release: id  0 | task {task} | stop processing: n_tokens = 3700, truncated = 0"))
    mon.ingest_entry(e(ts + 13, '[GIN] 2026/10/28 - 16:19:09 | 200 |   13.78s |       127.0.0.1 | POST     "/api/chat"'))
    mon.ingest_entry(bot(ts + 13.1, "RAW  (13.8s) yo"))
    mon.ingest_entry(bot(ts + 13.5, "replied to owner in #general"))


def test_generation_assembled_and_stats():
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    clock.t = T0 + 20
    conversation(mon, T0)
    assert len(mon.generations) == 1
    g = mon.generations[0]
    assert g["prompt_tokens"] == 887 and g["gen_tokens"] == 41 and g["gen_tps"] == 19.53
    assert g["ctx"] == 8192 and g["ctx_used"] == 3700 and g["source"] == "bot"
    assert mon.inflight is None and mon.pending_reply is None
    s = mon.stats()
    assert s["llm"]["calls"] == 1 and s["llm"]["gen_tokens"] == 41
    assert s["bot"]["in"] == 1 and s["bot"]["replied"] == 1 and s["bot"]["reply_avg_s"] == 13.8
    assert s["api"]["by_service"] == {"ollama": 1, "engine": 0, "discord": 1}
    assert sum(h["gen"] for h in s["hourly"]) == 41


def test_inflight_tracking():
    mon = Monitor(CFG, clock=Clock())
    mon.ingest_entry(e(T0, "slot launch_slot_: id  0 | task 9 | processing task, is_child = 0"))
    mon.ingest_entry(e(T0 + 1, "slot print_timing: id  0 | task 9 | prompt processing, n_tokens =    883, progress = 1.00, t =  11.30 s / 78.16 tokens per second"))
    assert mon.inflight["phase"] == "generating"


def test_cursor_dedupe():
    mon = Monitor(CFG, clock=Clock())
    line = '[GIN] 2026/10/28 - 16:19:09 | 200 |   13.78s |       127.0.0.1 | POST     "/api/chat"'
    assert mon.ingest_entry(e(T0, line, cursor="c1"))
    assert mon.ingest_entry(e(T0, line, cursor="c1")) is None
    assert len(mon.api_calls) == 1


def test_health_calls_counted_not_listed():
    mon = Monitor(CFG, clock=Clock())
    mon.ingest_entry(e(T0, '[GIN] 2026/10/28 - 16:33:39 | 200 | 64.964µs |       127.0.0.1 | GET      "/api/ps"'))
    assert mon.health["count"] == 1 and not mon.api_calls and not mon.logs


def test_cli_generation_tagged_either_order():
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    mon.record_cli_generation({"gen_tokens": 41, "prompt_tokens": 887})
    conversation(mon, T0)
    assert mon.generations[-1]["source"] == "cli"
    conversation(mon, T0 + 100, task=8, gen_tokens=12, prompt_tokens=100)
    assert mon.generations[-1]["source"] == "bot"
    mon.record_cli_generation({"gen_tokens": 12, "prompt_tokens": 100})
    assert mon.generations[-1]["source"] == "cli"


def test_alerts_pending_reply_and_hot_gpu():
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    mon.set_link("connected", None)
    mon.ingest_metrics({"t": T0, "gpu": {"temp_junction": 101}, "ollama": {"ok": True, "latency_ms": 2,
                        "loaded": [{"name": "latochan-mero:latest"}]}})
    mon.ingest_entry(bot(T0, "IN   #general | owner: hi"))
    clock.t = T0 + 5
    ids = {a["id"]: a["level"] for a in mon.alerts()}
    assert ids.get("gpu-temp") == "crit" and "pending" not in ids
    clock.t = T0 + 10
    mon.ingest_metrics({"t": T0 + 130})  # server clock moves on; telemetry still fresh
    ids = {a["id"]: a["level"] for a in mon.alerts()}
    assert ids.get("pending") == "warn"


def test_alerts_link_down_short_circuits():
    mon = Monitor(CFG, clock=Clock())
    mon.set_link("error", "timed out")
    alerts = mon.alerts()
    assert len(alerts) == 1 and alerts[0]["id"] == "link"


def test_service_and_model_alerts():
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    mon.set_link("connected", None)
    mon.ingest_metrics({"t": T0, "services": {
        "latochan.service": {"active": "inactive", "result": "exit-code", "restarts": 0},
        "ollama.service": {"active": "active", "restarts": 2},
        "gpu-power-limit.service": {"active": "inactive", "result": "success"},   # a oneshot that ran fine
    }, "ollama": {"ok": True, "latency_ms": 1, "loaded": []}})
    ids = {a["id"]: a["level"] for a in mon.alerts()}
    assert ids["svc:latochan.service"] == "crit"
    assert ids["restart:ollama.service"] == "warn"
    assert "svc:gpu-power-limit.service" not in ids
    assert ids["model"] == "warn"


def test_services_switched_off_on_purpose_raise_no_alerts():
    mon = Monitor(CFG, clock=Clock())
    mon.set_link("connected", None)
    mon.ingest_metrics({"t": T0, "services": {
        "latochan.service": {"active": "inactive", "result": "success", "enabled": "disabled"},
        "ollama.service": {"active": "inactive", "result": "success", "enabled": "disabled"},
        "comfyui.service": {"active": "inactive", "result": "success", "enabled": "disabled"},
    }, "ollama": {"ok": False, "error": "connection refused"}})
    ids = {a["id"] for a in mon.alerts()}
    assert not ids & {"svc:latochan.service", "svc:ollama.service", "svc:comfyui.service", "ollama", "model"}
    mon.ingest_metrics({"t": T0 + 5, "services": {"ollama.service": {"active": "inactive", "result": "exit-code", "enabled": "enabled"}}})
    assert "svc:ollama.service" in {a["id"] for a in mon.alerts()}     # stopped but meant to run -> still an alert


def test_publish_and_overflow():
    mon = Monitor(CFG, clock=Clock())
    sub = mon.subscribe()
    for i in range(2100):
        mon.add_event("info", "tool", f"x{i}")
    assert sub.overflowed and sub.queue.qsize() == 2000
    mon.unsubscribe(sub)


def test_one_crash_counts_as_one_error():
    mon = Monitor(CFG, clock=Clock())  # Clock() starts at T0, so these events are inside the 24 h window
    unit = "latochan.service"
    mon.ingest_entry(e(T0, "2026-10-28 16:19:09,123 ERROR respond failed", unit))
    mon.ingest_entry({**e(T0 + .01, "Traceback (most recent call last):", unit), "PRIORITY": "3"})
    mon.ingest_entry(e(T0 + .02, '  File "/opt/latochan/gateway.py", line 126, in <module>', unit))
    mon.ingest_entry(e(T0 + .03, "discord.errors.HTTPException: 503 Service Unavailable", unit))
    assert mon.stats()["bot"]["error"] == 1 and len(mon.error_events) == 1
    mon.ingest_entry(e(T0 + 60, "2026-10-28 16:20:09,123 ERROR LLM call failed", unit))
    assert mon.stats()["bot"]["error"] == 2


def test_head_404_not_an_api_error():
    mon = Monitor(CFG, clock=Clock())
    mon.ingest_entry(e(T0, '[GIN] 2026/10/28 - 02:55:03 | 404 |     97.25µs |       127.0.0.1 | HEAD     "/api/blobs/sha256:54f4"'))
    mon.ingest_entry(e(T0, '[GIN] 2026/10/28 - 02:55:03 | 500 |     2.88s |       127.0.0.1 | POST     "/api/chat"'))
    assert mon.stats()["api"]["errors"] == 1


def test_nvidia_core_temp_alert_when_no_hotspot_sensor():
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    mon.set_link("connected", None)
    mon.ingest_metrics({"t": T0, "gpu": {"temp_edge": 93}, "ollama": {"ok": True, "latency_ms": 2, "loaded": []}})
    clock.t = T0 + 5
    assert {a["id"]: a["level"] for a in mon.alerts()}.get("gpu-temp") == "crit"
    mon.ingest_metrics({"t": T0 + 6, "gpu": {"temp_edge": 70}, "ollama": {"ok": True, "latency_ms": 2, "loaded": []}})
    clock.t = T0 + 8
    assert "gpu-temp" not in {a["id"] for a in mon.alerts()}
    mon.ingest_metrics({"t": T0 + 9, "gpu": {"temp_edge": 80, "temp_junction": 60}, "ollama": {"ok": True, "latency_ms": 2, "loaded": []}})
    assert "gpu-temp" not in {a["id"] for a in mon.alerts()}   # AMD card with a hotspot sensor: edge rule is not used


def test_state_broadcaster_skips_work_with_no_browser_open():
    import asyncio

    from latodash.workers import state_broadcaster

    async def go():
        mon = Monitor(CFG)
        built = []
        real_state = mon.state
        mon.state = lambda: built.append(1) or real_state()
        task = asyncio.create_task(state_broadcaster(mon, interval=0.01))
        await asyncio.sleep(0.08)
        idle = len(built)
        sub = mon.subscribe()
        assert mon.has_subscribers
        await asyncio.sleep(0.08)
        mon.unsubscribe(sub)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return idle, len(built), sub.queue.qsize(), mon.has_subscribers
    idle, total, queued, subs = asyncio.run(go())
    assert idle == 0 and total > 0 and queued > 0 and not subs


def _two_cards(c0=None, c1=None):
    base = {"vendor": "nvidia", "temp_edge": 60, "temp_junction": None, "vram_used": 9 * 2**30,
            "vram_total": 10 * 2**30}
    cards = [dict(base, index=0, name="NVIDIA GeForce RTX 3080", **(c0 or {})),
             dict(base, index=1, name="NVIDIA GeForce RTX 3080", **(c1 or {}))]
    return {**cards[0], "gpus": cards}


def _alerts_for(gpu):
    clock = Clock()
    mon = Monitor(CFG, clock=clock)
    mon.set_link("connected", None)
    mon.ingest_metrics({"t": T0, "gpu": gpu, "ollama": {"ok": True, "latency_ms": 2, "loaded": []}})
    clock.t = T0 + 1
    return mon, {a["id"]: a for a in mon.alerts()}


def test_two_cards_cool_no_gpu_alerts():
    _, al = _alerts_for(_two_cards())
    assert not [k for k in al if k.startswith(("gpu-temp", "vram"))]


def test_hot_second_card_gets_its_own_alert():
    _, al = _alerts_for(_two_cards(c1={"temp_edge": 93}))
    assert "gpu-temp" not in al
    assert al["gpu-temp:1"]["level"] == "crit"
    assert "GPU 1" in al["gpu-temp:1"]["title"] and "RTX 3080" in al["gpu-temp:1"]["title"]
    assert "Vega" not in al["gpu-temp:1"]["detail"]
    _, al = _alerts_for(_two_cards(c0={"temp_edge": 88}, c1={"vram_used": 10 * 2**30}))
    assert al["gpu-temp"]["level"] == "warn" and "GPU 0" in al["gpu-temp"]["title"]
    assert "vram" not in al and al["vram:1"]["level"] == "warn"


def test_na_values_do_not_crash_state():
    """nvidia-smi [N/A] arrives as None (key present): state() and the websocket must keep working."""
    gpu = _two_cards(c0={"vram_used": None, "vram_total": None, "temp_edge": None},
                     c1={"vram_used": None, "temp_edge": None, "temp_junction": None})
    mon, al = _alerts_for(gpu)
    assert not [k for k in al if k.startswith(("gpu-temp", "vram"))]
    mon.state()                                                        # used to raise TypeError
    _, al = _alerts_for({"vram_used": None, "vram_total": 8 * 2**30, "temp_edge": None})   # single card, no "gpus"
    assert "vram" not in al
    _, al = _alerts_for({"vram_used": 8 * 2**30, "vram_total": 8 * 2**30, "temp_junction": 101})
    assert al["vram"]["title"] == "GPU VRAM almost full" and al["gpu-temp"]["level"] == "crit"
