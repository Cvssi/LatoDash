"""Demo mode: a simulated LatoChan server, so the UI can be tried or developed without the real one.

It feeds the real Monitor with synthetic journal entries in the real formats, which also makes it a
handy end-to-end exercise of the parsers.  Run with:  python -m latodash --demo
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import os
import random
import re
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from .app import Runtime
from .config import AppConfig
from .eyes import EyesError
from .monitor import Monitor
from .tools import MAX_PERSONA_BYTES, PERSONA_SLOT_LABELS, PERSONA_SLOTS, ToolError, Tools, check_text
from .workers import state_broadcaster

_cursor = 0
_PLAYING: set = set()
GB = 1024 ** 3

CHATS = [
    ("owner", "lato what time is it in tokyo"), ("owner", "did you remember to remind me about the post"), ("robin", "lato you're slow today"),
    ("owner", "check this gif lol [sent gif]"), ("milo", "lato whats your fav block"), ("owner", "ok ok im going to bed"),
]
REPLIES = ["its like 3am there. go to sleep -_-", "yeah yeah, 9pm. dont make me nag", "says you lol",
           "lmao that cat has no thoughts behind its eyes", "copper. obviously", "night. dont doomscroll"]


def _entry(ts: float, unit: str, message: str, priority: int = 6, ident: str | None = None) -> dict[str, Any]:
    global _cursor
    _cursor += 1
    e = {"__CURSOR": f"demo;{_cursor}", "__REALTIME_TIMESTAMP": str(int(ts * 1e6)), "MESSAGE": message,
         "PRIORITY": str(priority), "_SYSTEMD_UNIT": unit, "SYSLOG_IDENTIFIER": ident or unit.split(".")[0]}
    return e


def _py(ts: float, level: str, msg: str) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ts)) + f",{int(ts * 1000) % 1000:03d} {level} {msg}"


def _gin(ts: float, status: int, latency: str, method: str, path: str) -> str:
    return (time.strftime("[GIN] %Y/%m/%d - %H:%M:%S", time.gmtime(ts))
            + f' | {status} | {latency:>12} |       127.0.0.1 | {method:<8} "{path}"')


def conversation(ts: float, task: int, who: str, text: str, reply: str, *, prompt_tok: int, gen_tok: int,
                 gen_tps: float, prompt_tps: float) -> list[dict[str, Any]]:
    """The journal lines one bot reply produces, starting at ts."""
    bot, oll = "latochan.service", "ollama.service"
    p_ms = prompt_tok / prompt_tps * 1000
    g_ms = gen_tok / gen_tps * 1000
    total = (p_ms + g_ms) / 1000
    out = [
        _entry(ts, bot, _py(ts, "INFO", f"IN   #general | {who}: {text}")),
        _entry(ts + 0.05, oll, f"slot launch_slot_: id  0 | task {task} | processing task, is_child = 0"),
        _entry(ts + 0.06, oll, f"slot   operator(): id  0 | task {task} | new prompt, n_ctx_slot = 8192, n_keep = 4, task.n_tokens = {prompt_tok + 2700}"),
    ]
    if p_ms > 4000:
        out.append(_entry(ts + p_ms / 2000, oll, f"slot print_timing: id  0 | task {task} | prompt processing, n_tokens = {prompt_tok // 2:5d}, progress = 0.50, t = {p_ms / 2000:6.2f} s / {prompt_tps:.2f} tokens per second"))
    out.append(_entry(ts + p_ms / 1000, oll, f"slot print_timing: id  0 | task {task} | prompt processing, n_tokens = {prompt_tok:5d}, progress = 1.00, t = {p_ms / 1000:6.2f} s / {prompt_tps:.2f} tokens per second"))
    end = ts + total
    out += [
        _entry(end, oll, f"slot print_timing: id  0 | task {task} | prompt eval time = {p_ms:10.2f} ms / {prompt_tok:5d} tokens ({p_ms / prompt_tok:8.2f} ms per token, {prompt_tps:8.2f} tokens per second)"),
        _entry(end, oll, f"slot print_timing: id  0 | task {task} |        eval time = {g_ms:10.2f} ms / {gen_tok:5d} tokens ({g_ms / gen_tok:8.2f} ms per token, {gen_tps:8.2f} tokens per second)"),
        _entry(end, oll, f"slot print_timing: id  0 | task {task} |       total time = {p_ms + g_ms:10.2f} ms / {prompt_tok + gen_tok:5d} tokens"),
        _entry(end, oll, f"slot      release: id  0 | task {task} | stop processing: n_tokens = {prompt_tok + gen_tok + 2700}, truncated = 0"),
        _entry(end + 0.01, oll, _gin(end, 200, f"{total + 0.03:.2f}s", "POST", "/api/chat")),
        _entry(end + 0.02, bot, _py(end, "INFO", f"RAW  ({total + 0.1:.1f}s) {reply}")),
        _entry(end + 0.4, bot, _py(end + 0.4, "INFO", f"replied to {who} in #general")),
    ]
    return out


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DemoBot:
    """Bot settings + gif library for the demo. Runs the real rules (botsettings.py / gifstore.py from the
    latochan folder) against a temp directory, so validation and limits behave exactly like the server."""

    SAMPLE = {"happy": ["https://media.example.com/demo/happy-1.gif", "https://media.example.com/demo/happy-2.gif"],
              "sleepy": ["https://media.example.com/demo/sleepy-1.gif"],
              "smug": ["https://media.example.com/demo/smug-1.gif", "https://media.example.com/demo/smug-2.gif",
                       "https://media.example.com/demo/smug-3.gif"]}

    def __init__(self, cfg: AppConfig) -> None:
        self.ok = False
        self.bs: Any = None
        self.gs: Any = None
        d = cfg.latochan_dir or Path(__file__).parent / "vendor"
        if not d:
            return
        try:
            self.bs = _load_module("demo_botsettings", d / "botsettings.py")
            self.gs = _load_module("demo_gifstore", d / "gifstore.py")
        except Exception:  # noqa: BLE001 - demo without the latochan folder just has no settings tabs
            return
        self.tmp = tempfile.TemporaryDirectory(prefix="latodash-demo-")
        self.settings_path = str(Path(self.tmp.name) / "settings.json")
        os.environ["GIF_DIR"] = str(Path(self.tmp.name) / "gifs")   # gifstore reads this on every call
        self.gs.apply("add", self.SAMPLE)
        self.ok = True

    def need(self) -> None:
        if not self.ok:
            raise ToolError(503, "Demo needs botsettings.py and gifstore.py in the latochan folder (app.latochan_dir)")

    def values(self) -> dict[str, Any]:
        return self.bs.clean(self.bs.read_raw(self.settings_path)) if self.ok else {}

    def doc(self) -> dict[str, Any]:
        self.need()
        bs = self.bs
        return {"version": bs.VERSION, "values": self.values(), "defaults": bs.DEFAULTS, "schema": bs.SCHEMA,
                "groups": [{"id": g[0], "label": g[1], "help": g[2]} for g in bs.GROUPS]}

    def guard(self, fn: Any, *args: Any) -> Any:
        self.need()
        try:
            return fn(*args)
        except (ValueError, self.bs.SettingError) as exc:
            raise ToolError(422, str(exc)) from exc


class DemoServer:
    def __init__(self, mon: Monitor, cfg: AppConfig) -> None:
        self.mon, self.cfg = mon, cfg
        self.task = 40000
        self.busy_until = 0.0
        self.rng = random.Random(7)
        self.thinking = False
        self.bot_off = False
        self.gpu_off: set[str] = {"comfyui.service"}   # services switched off (ComfyUI is off by default)
        self.preload_on = False                         # Tools -> load her model after a reboot
        self.bot = DemoBot(cfg)
        self.persona = ("# LatoChan persona (demo)\n\nyou are latochan. all lowercase, short texts, playful, a bit sassy,"
                        " never cruel.\n")
        self.persona_slots: dict[str, str | None] = {"usual": None, "alt": None}   # seeded on first use, like the server
        self.persona_picked = "usual"                     # personas/.live: the slot the last switch picked
        self.memory = "# LatoChan memory export (demo)\n20\tivor\tlikes pineapple pizza\n11\trobin\tis your rival\n"
        self.cli_jobs: list[tuple[float, list[dict[str, Any]]]] = []
        self.live_model = "latochan-mero"

    def next_task(self) -> int:
        self.task += 3
        return self.task

    def backfill(self) -> None:
        now = time.time()
        entries: list[dict[str, Any]] = [
            _entry(now - 20000, "latochan.service", _py(now - 20000, "INFO", "Logged in as LatoChan#8876, model=latochan-mero, retrieval=False")),
            _entry(now - 9000, "latochan.service", _py(now - 9000, "WARNING", "action PIN failed: Forbidden (missing Manage Messages)")),
            _entry(now - 5400, "kernel", "NVRM: Xid (PCI:0000:03:00): 31, pid=1234, name=ollama, Ch 00000008, MMU Fault", 4, "kernel"),
        ]
        entries[-1]["_TRANSPORT"] = "kernel"
        t = now - 23.5 * 3600
        while t < now - 120:
            who, text = self.rng.choice(CHATS)
            reply = self.rng.choice(REPLIES)
            entries += conversation(t, self.next_task(), who, text, reply,
                                    prompt_tok=self.rng.randint(300, 1400), gen_tok=self.rng.randint(15, 90),
                                    gen_tps=self.rng.uniform(17.5, 20.5), prompt_tps=self.rng.uniform(65, 82))
            hour = time.gmtime(t).tm_hour
            t += self.rng.uniform(300, 1500) * (4 if 1 <= hour <= 8 else 1)
        entries.sort(key=lambda e: int(e["__REALTIME_TIMESTAMP"]))
        self.mon.ingest_entries(entries, stream="backfill", live=False)
        self.mon.backfilled = True

    def sample(self, tick: int) -> dict[str, Any]:
        now = time.time()
        busy = now < self.busy_until
        r = self.rng
        cpu = (38 if busy else 3.5) + r.uniform(-2, 4) + 2 * math.sin(tick / 9)
        gpu_busy = r.randint(88, 100) if busy else r.choice([0, 0, 0, 2])
        edge = 46 + (22 if busy else 0) + r.uniform(-1, 1)
        cards = [{"index": i, "vendor": "nvidia", "name": "NVIDIA GeForce RTX 3080", "busy": max(0, gpu_busy - 6 * i),
                  "mem_busy": gpu_busy // 2, "vram_used": int(v * GB), "vram_total": int(10 * GB),
                  "temp_edge": round(edge - 3 * i, 1), "temp_junction": None, "temp_mem": None,
                  "power_w": round((150 if busy else 22) - 10 * i + r.uniform(-3, 3), 1), "power_cap_w": 165,
                  "fan_rpm": None, "fan_pct": 35 + (25 if busy else 0) - 3 * i,
                  "sclk_mhz": 1700 if busy else 210, "mclk_mhz": 9251 if busy else 405, "vddgfx_mv": None}
                 for i, v in enumerate((9.1, 7.0))]
        gpu = {**cards[0], "gpus": cards}
        s: dict[str, Any] = {
            "t": now, "host": "botserver", "uptime": 60500 + tick * 2,
            "cpu": {"pct": round(cpu, 1), "cores": [round(max(0, cpu + r.uniform(-4, 9)), 1) for _ in range(28)],
                    "count": 28, "mhz": 2400 + (900 if busy else 0) + r.randint(-60, 60), "temp": 41 + (12 if busy else 0) + r.uniform(-1, 1),
                    "load": [round(0.05 + (1.8 if busy else 0) + r.uniform(0, .2), 2), 0.4, 0.3]},
            "mem": {"total": 63 * GB, "avail": 46 * GB + r.randint(0, 5) * 2**20, "used": 9 * GB, "cached": 19 * GB,
                    "swap_total": 8 * GB, "swap_used": 78 * 2**20, "disk_total": 295 * GB, "disk_used": 81 * GB},
            "gpu": gpu,
            "net": {"iface": "eth0", "rx_bps": r.uniform(800, 4000) + (60000 if busy else 0), "tx_bps": r.uniform(600, 3000)},
            "cgroups": {"latochan.service": {"cores": round(r.uniform(0, 0.04), 2), "rss": 58 * 2**20, "tasks": 6},
                        "ollama.service": {"cores": round((3.1 if busy else 0.02) + r.uniform(0, .1), 2), "rss": int(1.4 * GB), "tasks": 41}},
        }
        if tick % 5 == 0:
            since = int(now - 4300)
            s["services"] = {u: {"active": "active", "sub": "running" if u.endswith(".service") else "waiting",
                                 "result": "success", "restarts": 0, "since": since} for u in self.cfg.server.units}
            if self.bot_off:
                s["services"][self.cfg.server.bot_unit].update(active="inactive", sub="dead", since=None, enabled="disabled")
            for u in self.cfg.server.vram_units:
                if u in self.gpu_off and u in s["services"]:
                    s["services"][u].update(active="inactive", sub="dead", since=None, enabled="disabled")
            s["services"]["gpu-power-limit.service"] = {"active": "inactive", "sub": "dead", "result": "success", "restarts": 0, "since": None}
            if self.cfg.server.preload_unit in s["services"]:
                s["services"][self.cfg.server.preload_unit] = {"active": "inactive", "sub": "dead", "result": "success", "restarts": 0,
                                                               "since": None, "enabled": "enabled" if self.preload_on else "disabled"}
            s["ollama"] = {"ok": True, "latency_ms": round(r.uniform(0.6, 2.5), 1), "loaded": [
                {"name": "latochan-mero:latest", "size": 6864314038, "vram": 6537619700, "ctx": 8192,
                 "expires": "2026-10-29T16:19:09Z", "params": "25.2B", "quant": "Q4_K_M", "family": "gemma4"}]}
            if tick % 60 == 0:
                s["ollama"]["installed"] = [
                    {"name": n, "size": int(sz * GB), "params": p, "quant": q, "family": f, "modified": "2026-10-28T03:00:00Z"}
                    for n, sz, p, q, f in [("latochan-mero:latest", 15.9, "25.2B", "Q4_K_M", "gemma4"),
                                           ("latochan-orion:latest", 17.9, "25.2B", "Q4_K_M", "gemma4"),
                                           ("nomic-embed-text:latest", 0.27, "137M", "F16", "nomic-bert")]]
            s["settings"] = {**self.bot.values(), "thinking": self.thinking, "live_model": self.live_model}
        return s

    async def run(self) -> None:
        tick = 0
        next_chat = time.time() + 6
        while True:
            now = time.time()
            self.mon.ingest_metrics(self.sample(tick))
            if tick % 5 == 0:
                self.mon.ingest_entry(_entry(now, "ollama.service", _gin(now, 200, "71.2µs", "GET", "/api/ps")))
            if now >= next_chat and now >= self.busy_until:
                who, text = self.rng.choice(CHATS)
                pt, gt = self.rng.randint(400, 1100), self.rng.randint(20, 80)
                lines = conversation(now, self.next_task(), who, text, self.rng.choice(REPLIES),
                                     prompt_tok=pt, gen_tok=gt, gen_tps=self.rng.uniform(18, 20.5), prompt_tps=self.rng.uniform(70, 80))
                self.busy_until = now + pt / 75 + gt / 19
                task = asyncio.create_task(self._play(lines))
                _PLAYING.add(task)                      # keep a reference so it isn't garbage-collected mid-run
                task.add_done_callback(_PLAYING.discard)
                next_chat = now + self.rng.uniform(25, 60)
            tick += 1
            await asyncio.sleep(self.cfg.sample_interval)

    async def _play(self, entries: list[dict[str, Any]]) -> None:
        start = int(entries[0]["__REALTIME_TIMESTAMP"]) / 1e6
        for e in entries:
            delay = int(e["__REALTIME_TIMESTAMP"]) / 1e6 - start - (time.time() - start)
            if delay > 0:
                await asyncio.sleep(delay)
            self.mon.ingest_entry(e)


class DemoTools:
    def __init__(self, server: DemoServer, mon: Monitor) -> None:
        self.s, self.mon = server, mon

    async def _pause(self, label: str, secs: float = 0.6) -> None:
        self.mon.add_event("info", "tool", f"[demo] {label}")
        await asyncio.sleep(secs)

    async def restart_bot(self) -> dict[str, Any]:
        await self._pause("restart LatoChan", 2)
        return {"ok": True, "output": "active\nLogged in as LatoChan#8876, model=latochan-mero, retrieval=False"}

    async def bot_power(self, on: bool, free_gpus: bool = False) -> dict[str, Any]:
        await self._pause(f"turn LatoChan {'on' if on else 'off'}" + (" + free the GPUs" if free_gpus else ""), 1.5)
        self.s.bot_off = not on
        gpus = {}
        if on:
            self.s.gpu_off.discard(self.s.cfg.server.ollama_unit)
            gpus[self.s.cfg.server.ollama_unit] = "active"
        elif free_gpus:
            self.s.gpu_off.update(self.s.cfg.server.vram_units)
            gpus = {u: "inactive" for u in self.s.cfg.server.vram_units}
        return {"ok": True, "on": on, "state": "active" if on else "inactive", "gpu_services": gpus,
                "output": "active" if on else "inactive"}

    async def gpu_service(self, unit: str, on: bool) -> dict[str, Any]:
        from .tools import ToolError
        if unit not in self.s.cfg.server.vram_units:
            raise ToolError(422, "not a GPU service LatoDash may switch")
        await self._pause(f"switch {unit} {'on' if on else 'off'}", 1.0)
        (self.s.gpu_off.discard if on else self.s.gpu_off.add)(unit)
        state = "active" if on else "inactive"
        return {"ok": True, "unit": unit, "on": on, "state": state, "output": f"{unit}: {state}"}

    async def preload(self, on: bool) -> dict[str, Any]:
        await self._pause(f"{'enable' if on else 'disable'} model preload", 0.5)
        self.s.preload_on = on
        state = "enabled" if on else "disabled"
        return {"ok": True, "on": on, "state": state, "output": f"{self.s.cfg.server.preload_unit}: {state}"}

    async def engine(self) -> dict[str, Any]:
        """Nothing to install in the demo: she's on Ollama, and the card says what's missing."""
        return {"installed": False, "backend": "ollama", "profiles": [], "services": {}, "health": {}, "output": ""}

    async def engine_use(self, target: str) -> dict[str, Any]:
        from .tools import ToolError
        raise ToolError(422, "the demo only has the pretend Ollama")

    async def engine_restart(self) -> dict[str, Any]:
        return await self.engine_use("")

    async def restart_ollama(self) -> dict[str, Any]:
        await self._pause("restart Ollama", 2)
        return {"ok": True, "output": "active"}

    async def thinking(self, mode: str) -> dict[str, Any]:
        self.s.thinking = (not self.s.thinking) if mode == "toggle" else mode == "on"
        self.mon.settings = {**self.s.bot.values(), "thinking": self.s.thinking}
        if self.s.bot.ok:
            self.s.bot.guard(self.s.bot.bs.write_patch, {"thinking": self.s.thinking}, self.s.bot.settings_path)
        await self._pause(f"thinking {'on' if self.s.thinking else 'off'}", 0.2)
        return {"thinking": self.s.thinking, "output": f"thinking: {'[ON]' if self.s.thinking else '[OFF]'}"}

    # -- bot settings + gifs (real rules, temp storage)
    async def bot_settings(self) -> dict[str, Any]:
        return self.s.bot.doc()

    async def bot_settings_apply(self, values: dict[str, Any]) -> dict[str, Any]:
        b = self.s.bot
        b.need()
        b.guard(b.bs.write_patch, values, b.settings_path)
        if "thinking" in values:
            self.s.thinking = bool(b.values()["thinking"])
        self.mon.settings = {**self.mon.settings, **b.values()}
        await self._pause(f"settings saved: {', '.join(sorted(values))[:120]}", 0.2)
        return {"values": b.values()}

    async def bot_settings_reset(self, keys: list[str] | None = None) -> dict[str, Any]:
        b = self.s.bot
        b.need()
        keys = keys or list(b.bs.DEFAULTS)
        unknown = [k for k in keys if k not in b.bs.DEFAULTS]
        if unknown:
            raise ToolError(422, "unknown setting: " + ", ".join(unknown))
        b.guard(b.bs.write_patch, {k: b.bs.DEFAULTS[k] for k in keys}, b.settings_path)
        self.s.thinking = bool(b.values()["thinking"])
        self.mon.settings = {**self.mon.settings, **b.values()}
        await self._pause("settings reset", 0.2)
        return {"values": b.values()}

    async def gifs(self) -> dict[str, Any]:
        b = self.s.bot
        b.need()
        return {"moods": b.gs.all_moods(), "known": b.gs.KNOWN_MOODS,
                "limits": {"per_mood": b.gs.MAX_PER_MOOD, "moods": b.gs.MAX_MOODS}}

    async def gifs_apply(self, op: str, moods: dict[str, list[str]]) -> dict[str, Any]:
        moods = Tools.check_gif_request(op, moods)
        res = self.s.bot.guard(self.s.bot.gs.apply, op, moods)
        await self._pause(f"gifs {op}", 0.2)
        return res

    async def gifs_pc(self) -> dict[str, Any]:
        raise ToolError(409, "Importing from the PC folder isn't available in demo mode")

    async def gifs_import_pc(self, mode: str) -> dict[str, Any]:
        raise ToolError(409, "Importing from the PC folder isn't available in demo mode")

    async def gifs_export_pc(self) -> dict[str, Any]:
        raise ToolError(409, "Exporting to the PC folder isn't available in demo mode")

    async def persona_get(self) -> dict[str, Any]:
        await self._pause("download persona")
        return {"content": self.s.persona, "saved_to": None}

    async def persona_put(self, content: str) -> dict[str, Any]:
        self.s.persona = content
        await self._pause("upload persona")
        return {"backup": "/opt/latochan/persona.md.bak-demo", "saved_to": None}

    # persona slots: same rules as server/lato-persona-install
    def _seed(self) -> None:
        if self.s.persona_slots["usual"] is None:
            self.s.persona_slots["usual"] = self.s.persona

    async def persona_slots(self) -> dict[str, Any]:
        sl = self.s.persona_slots
        slots = {k: {"content": sl[k], "exists": sl[k] is not None, "chars": len(sl[k] or "")} for k in PERSONA_SLOTS}
        p = self.s.persona_picked
        live = p if sl[p] is not None and sl[p] == self.s.persona else None
        return {"slots": slots, "live": live, "seeded": sl["usual"] is not None, "live_chars": len(self.s.persona),
                "labels": PERSONA_SLOT_LABELS}

    async def persona_slot_get(self, slot: str) -> dict[str, Any]:
        Tools._check_slot(slot)
        await self._pause(f"download persona slot {slot}")
        seeded = self.s.persona_slots["usual"] is not None
        content = self.s.persona_slots[slot] if seeded or slot != "usual" else self.s.persona
        live = (slot == self.s.persona_picked and content == self.s.persona) if seeded else slot == "usual"
        return {"content": content or "", "saved_to": None, "live": live}

    async def persona_slot_put(self, slot: str, content: str) -> dict[str, Any]:
        Tools._check_slot(slot)
        content = check_text(content, limit=MAX_PERSONA_BYTES, what="persona")
        self._seed()
        live = slot == self.s.persona_picked and self.s.persona_slots[slot] == self.s.persona
        self.s.persona_slots[slot] = content
        if live:
            self.s.persona = content
        await self._pause(f"save persona slot {slot}")
        return {"backup": f"/opt/latochan/personas/{slot}.md.bak-demo", "live": live, "saved_to": None}

    async def persona_slot_use(self, slot: str) -> dict[str, Any]:
        Tools._check_slot(slot)
        self._seed()
        if not (self.s.persona_slots[slot] or "").strip():
            raise ToolError(502, f"use persona {slot} failed (exit 1)", f"the {slot} persona slot is empty: save it first")
        self.s.persona = self.s.persona_slots[slot] or ""
        self.s.persona_picked = slot
        await self._pause(f"use persona {slot}")
        return {"live": slot, "backup": "/opt/latochan/persona.md.bak-demo",
                "output": f"{PERSONA_SLOT_LABELS[slot]} is live on her next message"}

    async def prompt_info(self) -> dict[str, Any]:
        await self._pause("prompt sizes")
        return {"output": "persona   4500 chars  ~1250 tokens\nrules     1600 chars  ~ 440 tokens\ntotal     6100 chars  ~1690 tokens (demo)"}

    async def persona_text(self) -> str:
        return self.s.persona

    async def memory_get(self) -> dict[str, Any]:
        await self._pause("download memory")
        return {"content": self.s.memory, "saved_to": None}

    async def memory_put(self, content: str) -> dict[str, Any]:
        self.s.memory = content
        await self._pause("upload memory")
        return {"output": "imported 2 notes (backup: memory.db.bak-demo)", "saved_to": None}

    async def memory_list(self, who: str | None = None) -> dict[str, Any]:
        await self._pause("list memory", 0.2)
        return {"output": "  20  ivor           2026-10-28 16:06:35  is called davis\n  11  robin            2026-10-28 16:06:35  is your rival"}

    async def reminders(self) -> dict[str, Any]:
        if not hasattr(self, "_rem"):
            self._rem = [{"id": "a1b2c3d4", "text": "complete the charity event form", "due": "2026-11-09T10:00:00+00:00",
                          "when": "2026-11-09T10:00", "done": False, "sent": False},
                         {"id": "e5f6a7b8", "text": "make lato react with :true: when agreeing", "due": None, "when": None,
                          "done": False, "sent": False}]
        return {"reminders": [dict(r) for r in self._rem], "tz": "Europe/London"}

    async def reminders_apply(self, op: dict[str, Any]) -> dict[str, Any]:
        import hashlib
        await self.reminders()
        await self._pause(f"reminder {op.get('op')}", 0.3)
        hit = next((r for r in self._rem if r["id"] == op.get("id")), None)
        if op["op"] != "add" and not hit:
            raise ToolError(422, "that reminder isn't there any more (refresh)")
        if op["op"] == "add":
            if not (op.get("text") or "").strip():
                raise ToolError(422, "reminder text is empty")
            w = op.get("when")
            self._rem.append({"id": hashlib.sha1(f"{op['text']}{w}".encode()).hexdigest()[:8], "text": op["text"].strip(),
                              "due": (w + ":00+00:00") if w else None, "when": w, "done": False, "sent": False})
        elif op["op"] == "remove":
            self._rem.remove(hit)
        elif op["op"] == "done":
            hit["done"] = bool(op.get("done", True))
        else:
            if "text" in op:
                hit["text"] = op["text"]
            if "when" in op:
                hit["when"], hit["due"], hit["sent"] = op["when"], (op["when"] + ":00+00:00") if op["when"] else None, False
        return await self.reminders()

    async def bot_alerts(self) -> dict[str, Any]:
        """Her self-alerts card in the demo: a healthy server, one warning held for the morning."""
        from .tools import bot_alerts_summary
        now = time.time()
        health = {"time": now - 20, "kernel": "7.0.0-44-generic", "driver": "615.71.09", "gpus_expected": 2, "gpu_error": "",
                  "gpus": [{"index": 0, "name": "NVIDIA GeForce RTX 3080", "temp": 61.0, "power": 118.0, "limit": 165.0, "util": 12.0},
                           {"index": 1, "name": "NVIDIA GeForce RTX 3080", "temp": 47.0, "power": 97.0, "limit": 250.0, "util": 9.0}],
                  "failed_units": [], "services": {"ollama": True, "homeassistant": True, "searxng": True},
                  "disk": {"/": {"used_pct": 57.5, "free_gb": 181.4}}, "memory": {"avail_pct": 88.0, "avail_gb": 56.3},
                  "xid": [], "units": {"latochan": {"active": "active", "restarts": 0}},
                  "prev_boot": {"known": True, "clean": True, "ended": now - 9 * 3600, "started_again": now - 9 * 3600 + 120}}
        state = {"active": {"disk:/": {"first": now - 1800, "sent": 0, "level": "warning", "what": "the disk is nearly full", "n": 30}},
                 "events": [], "held": [], "pending": None}
        health["model"] = {"loaded": [{"name": "demo-model:latest", "ctx": 8192}], "reloads": 0, "clients": ["latochan"]}
        lag = {"turns": [[now - 60 * i, 9 + i % 4 * 3] for i in range(12)]}
        return bot_alerts_summary(json.dumps(health), json.dumps(state), "true", now, json.dumps(lag))

    async def lights(self) -> dict[str, Any]:
        if not hasattr(self, "_lamp"):
            self._lamp = {"on": True, "brightness": 70, "rgb": None, "temperature": 1}
        return {"devices": [{"name": "living room lamp", "host": "192.0.2.59", "aliases": ["lamp"], "state": dict(self._lamp)}],
                "has_key": True, "colors": ["red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "magenta"],
                "temperatures": ["warm", "white", "cool"]}

    async def lights_apply(self, op: dict[str, Any]) -> dict[str, Any]:
        await self.lights()
        await self._pause(f"light {op}", 0.3)
        lamp = self._lamp
        if op.get("power") == "toggle":
            op["power"] = "off" if lamp["on"] else "on"
        if op.get("power") == "off":
            lamp["on"] = False
        elif op.get("power") == "on" or any(k in op for k in ("brightness", "color", "temperature")):
            lamp["on"] = True
        if "brightness" in op:
            lamp["brightness"] = op["brightness"]
        if "color" in op:
            lamp["rgb"], lamp["temperature"] = 1, None
        if "temperature" in op:
            lamp["temperature"], lamp["rgb"] = {"warm": 1, "white": 50, "cool": 100}[op["temperature"]], None
        return {"device": "living room lamp", "state": dict(lamp)}

    async def state(self) -> dict[str, Any]:
        now = round(time.time())
        if not hasattr(self, "_jobs"):
            self._jobs = [{"id": 4, "who": "leo", "kind": "say", "at": now + 1500, "label": "at 22:34", "what": "@leo take the pizza out", "repeat": False, "cancelling": False},
                          {"id": 5, "who": "ada", "kind": "followup", "at": now + 80000, "label": "tomorrow at 18:00", "what": "how the exam went", "repeat": False, "cancelling": False},
                          {"id": 2, "who": "you", "kind": "rule", "at": now + 9e6, "label": "when it gets dark (every time)", "what": "lamp on", "repeat": True, "cancelling": False}]
        return {"jobs": self._jobs, "now": now, "gifs": {"captioned": 41, "failed": 3},
                "mood": {"energy": 7.0, "annoyance": 2.4, "fondness": [{"name": "ada", "value": 2.6}, {"name": "leo", "value": -0.8}]},
                "feedback": {"days": 30, "up": 14, "down": 3, "messages": 412, "versions": [],
                             "latest": [{"ts": now - 900, "who": "leo", "asked": "lato is this keyboard any good", "said": "it's fine. it's a keyboard", "kind": "reply",
                                         "think": 0, "version": "1.0", "score": -1, "by": "leo", "voted": now - 800},
                                        {"ts": now - 5000, "who": "ada", "asked": "lato say hi", "said": "no", "kind": "reply", "think": 0, "version": "1.0",
                                         "score": 2, "by": "ada, leo", "voted": now - 4900}]}}

    async def state_cancel(self, job_id: int) -> dict[str, Any]:
        await self.state()
        for j in self._jobs:
            if j["id"] == job_id:
                j["cancelling"] = True
                return {"ok": True, "id": job_id}
        raise ToolError(422, f"no pending job #{job_id}")

    async def playtime(self) -> dict[str, Any]:
        if not hasattr(self, "_optout"):
            self._optout: set[str] = set()
        now, h = round(time.time()), 3600

        def part(*games: tuple[str, float]) -> dict[str, Any]:
            return {"secs": round(sum(x for _, x in games) * h), "games": [{"game": g, "secs": round(x * h)} for g, x in games]}
        people = [("100000000000000500", "leo", ["Space Miners"], now, part(("Space Miners", 2.5)),
                   part(("Space Miners", 19), ("Cat Cafe", 4.5)), part(("Space Miners", 61), ("Cat Cafe", 12))),
                  ("100000000000001400", "ada", [], now - 5 * h, part(), part(("Cat Cafe", 6)), part(("Cat Cafe", 22), ("Tiny Golf", 3)))]
        out = []
        for uid, name, playing, last, today, week, month in people:
            gone = uid in self._optout
            out.append({"id": uid, "name": name, "optout": gone, "playing": [] if gone else playing, "last": None if gone else last,
                        "today": part() if gone else today, "week": part() if gone else week, "month": part() if gone else month})
        return {"people": out, "since": now - 40 * 86400, "now": now}

    async def watched(self) -> dict[str, Any]:
        now, day = round(time.time()), 86400
        return {"shows": [
            {"id": 1, "name": "Cat Detectives", "series": "cat detectives", "kind": "anime", "ref": "", "mal": None, "episodes": 12, "last": now - 3600,
             "characters": [["Mittens", "the detective. hates water, solved the fish case"], ["Bob", "runs the cafe, hides something"]],
             "sittings": [{"what": "episode 3", "ended": now - 3600, "minutes": 24, "seen": True, "with": ["leo", "ada"],
                           "recap": "Mittens finds out that Bob sold the stolen fish. They make up in the end, but the letter is still missing."},
                          {"what": "episode 2", "ended": now - day, "minutes": 9, "seen": False, "with": ["leo"], "recap": ""}]}],
            "games": [{"who": "leo", "name": "Space Miners", "times": 4, "secs": 21600, "last": now - 2 * day}]}

    async def playtime_optout(self, user_id: str, out: bool) -> dict[str, Any]:
        await self.playtime()
        (self._optout.add if out else self._optout.discard)(user_id)
        return {"ok": True, "id": user_id, "optout": out}

    async def friends(self) -> dict[str, Any]:
        if not hasattr(self, "_friends"):
            self._friends = [{"id": "100000000000000500", "name": "leo"}, {"id": "100000000000001400", "name": "ada"},
                             {"id": "100000000000000300", "name": ""}]
        return {"friends": list(self._friends), "owner_id": "100000000000000700", "bot_id": "100000000000002200", "max": 200}

    async def friends_apply(self, op: str, user_id: str, name: str = "") -> dict[str, Any]:
        await self.friends()
        await self._pause(f"{op} friend {user_id}", 0.4)
        if not re.match(r"^\d{17,20}$", user_id or ""):
            raise ToolError(422, "that isn't a Discord user ID (17-20 digits)")
        if op == "add":
            if user_id == "100000000000000700":
                raise ToolError(422, "that's you: you're always her owner, no need to add yourself")
            hit = next((f for f in self._friends if f["id"] == user_id), None)
            if hit:
                hit["name"] = name or hit["name"]
            else:
                self._friends.append({"id": user_id, "name": name, "trusted": False})
        elif op in ("trust", "untrust"):
            hit = next((f for f in self._friends if f["id"] == user_id), None)
            if not hit:
                raise ToolError(422, "not on the friends list (add them first)")
            hit["trusted"] = op == "trust"
        else:
            if not any(f["id"] == user_id for f in self._friends):
                raise ToolError(422, "not on the friends list")
            self._friends = [f for f in self._friends if f["id"] != user_id]
        return {"friends": list(self._friends)}

    async def say(self, text: str, channel: str | None = None) -> dict[str, Any]:
        await self._pause(f"post as LatoChan: {text[:80]}")
        return {"output": "sent 100000000000002300"}

    async def models(self) -> list[dict[str, Any]]:
        return self.mon.ollama.get("installed", [])

    async def model_load(self, name: str) -> dict[str, Any]:
        await self._pause(f"load {name}", 1.5)
        return {"ok": True, "seconds": 1.5}

    async def set_live_model(self, name: str) -> dict[str, Any]:
        self.s.live_model = name
        self.mon.settings = {**self.mon.settings, "live_model": name}
        await self._pause(f"switch LatoChan to {name}", 1.5)
        return {"ok": True, "output": f"latochan now on {name}"}

    async def model_unload(self, name: str) -> dict[str, Any]:
        await self._pause(f"unload {name}", 0.4)
        return {"ok": True}


class DemoChat:
    def __init__(self, server: DemoServer, mon: Monitor) -> None:
        self.s, self.mon = server, mon

    async def stream(self, *, messages: list[dict[str, str]], model: str | None, persona: bool, think: bool,
                     temperature: float | None, max_tokens: int) -> AsyncIterator[dict[str, Any]]:
        model = model or "latochan-mero"
        q = messages[-1]["content"]
        self.mon.add_event("info", "cli", f"CLI → {model}: {q[:200]}")
        yield {"type": "start", "model": model}
        await asyncio.sleep(0.8)
        if think:
            for w in "they want a straight answer. keep it short.".split():
                yield {"type": "thinking", "text": w + " "}
                await asyncio.sleep(0.04)
        reply = ("hm. " if persona else "") + "this is demo mode, so i'm not really thinking. " \
            "connect me to botserver and ask again" + (" -_-" if persona else ".")
        words = reply.split(" ")
        for w in words:
            yield {"type": "token", "text": w + " "}
            await asyncio.sleep(0.05)
        stats = {"gen_tokens": len(words) + 4, "prompt_tokens": 412, "gen_tps": 19.4, "prompt_tps": 76.0,
                 "load_s": 0.01, "total_s": 2.4, "wall_s": 2.5, "done_reason": "stop"}
        self.mon.record_cli_generation(stats)
        self.mon.add_event("info", "cli", f"CLI ← {stats['gen_tokens']} tok @ 19.4 tok/s (2.5s)", stats)
        yield {"type": "done", "stats": stats}


class DemoEyes:
    def __init__(self, model: str) -> None:
        self.on, self.model = False, model

    def status(self) -> dict[str, Any]:
        return {"on": self.on, "state": "ready" if self.on else "off", "problem": "", "model": self.model,
                "pictures": 42 if self.on else 0, "last": time.time() - 8 if self.on else None, "seconds": 1.9 if self.on else None}

    async def switch(self, on: bool) -> dict[str, Any]:
        self.on = on
        return self.status()

    async def look(self, picture: bytes, keep: bool = False, moments: int = 1, shared: str = "") -> dict[str, Any]:
        if not self.on:
            raise EyesError("her eyes are off: LatoDash, Tools, Her eyes")
        return {"text": f"(demo) a picture of {len(picture) // 1000} KB", "heard": True, "show": False}

    async def subtitles(self, picture: bytes) -> dict[str, Any]:
        return {"lines": [], "heard": False, "show": False}

    async def stopped(self) -> bool | None:
        return True

    async def stuck(self, why: str) -> bool | None:
        return True


def demo_runtime(cfg: AppConfig) -> Runtime:
    mon = Monitor(cfg)
    server = DemoServer(mon, cfg)
    rt = Runtime(monitor=mon, tools=DemoTools(server, mon), chat=DemoChat(server, mon), eyes=DemoEyes(cfg.eyes.model),
                 start=lambda: asyncio.sleep(0), stop=lambda: asyncio.sleep(0), demo=True)

    async def start() -> None:
        mon.set_link("connected", None)
        server.backfill()
        rt.tasks += [asyncio.create_task(server.run(), name="demo"),
                     asyncio.create_task(state_broadcaster(mon, cfg.sample_interval), name="broadcast")]

    async def stop() -> None:
        for t in rt.tasks:
            t.cancel()
        await asyncio.gather(*rt.tasks, return_exceptions=True)

    rt.start, rt.stop = start, stop
    return rt
