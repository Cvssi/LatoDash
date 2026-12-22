"""The LatoChan .bat tools, as server actions the web UI can call.

    Restart LatoChan.bat            -> restart_bot()
    (on/off switch)                 -> bot_power(True | False)
    LatoChan thinking toggle.bat    -> thinking("toggle" | "on" | "off")
    Download persona from server    -> persona_get()   (also refreshes the PC copy, like the .bat)
    Upload persona to server        -> persona_put()   (server keeps a timestamped .bak, like the .bat)
    Download memory from server     -> memory_get()    (also refreshes latochan-memory.txt on the PC)
    Upload memory to server         -> memory_put()    (lato-memory import backs up the DB itself)
    LatoChan brain.bat              -> the CLI tab (live journal stream)
  plus: restart Ollama, list notes, post as LatoChan (lato-say), load/unload models.

Every command string here is fixed; anything the user typed goes over stdin only.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from .config import AppConfig
from .monitor import Monitor
from .ollama import EngineClient, OllamaClient, OllamaError, valid_model
from .sshlink import LinkDown, RunResult, SSHLink
from .wol import default_broadcast, send_magic_packet

MAX_PERSONA_BYTES = 256 * 1024
MAX_MEMORY_BYTES = 512 * 1024
MEMORY_FILE = "latochan-memory.txt"
PERSONA_HELPER = "/usr/local/sbin/lato-persona-install"
PERSONA_SLOTS = ("alt", "usual")          # the persona toggle: usual = her usual persona, alt = the one being tested
PERSONA_SLOT_LABELS = {"alt": "Alt persona", "usual": "Usual"}
MODEL_HELPER = "/usr/local/sbin/lato-set-model"
ENGINE_HELPER = "/usr/local/sbin/lato-engine-ctl"   # latochan/deploy/engine: llama.cpp profiles or Ollama (migration)
_PROFILE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SUDO_PW = re.compile(r"a password is required|a terminal is required|no tty present", re.I)
_CHANNEL = re.compile(r"^\d{15,22}$")
_USER_ID = re.compile(r"^\d{17,20}$")
LIGHTS_CMD = "/usr/local/sbin/lato-lights"
REMINDERS_CMD = "/usr/local/sbin/lato-reminders-edit"
LIGHT_COLORS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "magenta")
LIGHT_TEMPS = ("warm", "white", "cool")
_WHO = re.compile(r"^[\w .'-]{1,40}$")
_SETTING_KEY = re.compile(r"^[a-z_]{1,40}$")
_MOOD = re.compile(r"^[a-z_]{1,24}$")
MAX_GIF_LINKS = 300
MAX_SETTING_CHANGES = 300   # same as SettingsBody / ResetBody in app.py
MAX_GIF_LINK_LEN = 500


# Her self-alerts (LatoChan 2.15): the server check's report and her alert state. Both files are readable
# by the SSH user (no sudo); lato-config tells whether the alerts module is on. Read-only: nothing here changes them.
HEALTH_FILE = "/run/lato-health/health.json"
BOT_ALERTS_STATE = "/var/lib/latochan/mod/alerts/state.json"
BOT_LAG_FILE = "/var/lib/latochan/lag.json"      # seconds from message to reply, per turn (LatoChan 2.17)
_SEP = "---LATODASH-SEP---"
BOT_ALERTS_CMD = (f"cat {HEALTH_FILE} 2>/dev/null; echo; echo {_SEP}; cat {BOT_ALERTS_STATE} 2>/dev/null; echo; "
                  f"echo {_SEP}; lato-config get mod_alerts 2>/dev/null; echo {_SEP}; date +%s; "
                  f"echo {_SEP}; cat {BOT_LAG_FILE} 2>/dev/null")
HEALTH_STALE_S = 300            # same as the bot: older = the check stopped


def _json_or_none(text: str) -> Any:
    try:
        return json.loads(text) if text.strip() else None
    except ValueError:
        return None


def lag_summary(text: str, now: float, window: float = 3600) -> dict[str, Any] | None:
    """Her replies in the last hour: how many, the typical and the slowest wait. None = no lag file (older bot)."""
    d = _json_or_none(text)
    if not isinstance(d, dict) or not isinstance(d.get("turns"), list):
        return None
    secs = sorted(float(x[1]) for x in d["turns"] if isinstance(x, list) and len(x) == 2 and now - float(x[0]) < window)
    return {"replies": len(secs), "typical": secs[len(secs) // 2] if secs else None, "slowest": secs[-1] if secs else None}


def bot_alerts_summary(health_text: str, state_text: str, enabled_text: str, now: float, lag_text: str = "") -> dict[str, Any]:
    """What the Alerts card shows, from the raw files (pure: the tests feed it samples)."""
    h = _json_or_none(health_text)
    st = _json_or_none(state_text)
    h = h if isinstance(h, dict) else None
    st = st if isinstance(st, dict) else {}
    word = enabled_text.strip().lower()
    out: dict[str, Any] = {"enabled": True if word == "true" else False if word == "false" else None}
    age = round(now - float(h.get("time") or 0)) if h else None
    out["check"] = {"installed": h is not None, "age_s": age, "fresh": age is not None and age <= HEALTH_STALE_S}
    out["lag"] = lag_summary(lag_text, now)
    if h:
        pb = h.get("prev_boot") or {}
        out["server"] = {
            "gpus": [{k: g.get(k) for k in ("index", "name", "temp", "power", "limit", "util")} for g in h.get("gpus") or []],
            "gpus_expected": h.get("gpus_expected"), "gpu_error": h.get("gpu_error") or "", "driver": h.get("driver") or "",
            "kernel": h.get("kernel") or "", "failed_units": list(h.get("failed_units") or []),
            "services": dict(h.get("services") or {}), "disk": dict(h.get("disk") or {}), "memory": dict(h.get("memory") or {}),
            "model": h.get("model") if isinstance(h.get("model"), dict) else None,
            "xid": len(h.get("xid") or []), "units": dict(h.get("units") or {}),
            "last_boot": ({"clean": pb.get("clean"), "ended": pb.get("ended"), "started_again": pb.get("started_again")}
                          if pb.get("known") else None),
        }
    active = st.get("active") if isinstance(st.get("active"), dict) else {}
    out["open"] = sorted(({"key": k, "level": v.get("level", ""), "what": v.get("what", ""), "since": v.get("first"),
                           "told": bool(v.get("sent")), "held": not v.get("sent") and int(v.get("n") or 0) >= 2}
                          for k, v in active.items() if isinstance(v, dict)),
                         key=lambda a: (a["level"] != "critical", a["since"] or 0))
    out["later"] = [{"key": x.get("key"), "what": x.get("what")} for x in st.get("held") or [] if isinstance(x, dict)]
    p = st.get("pending") if isinstance(st.get("pending"), dict) else None
    if p and p.get("test") and (p.get("answered") or p.get("escalated")):
        p = None                    # a finished live test run (LatoChan 2.15.2+): nothing to wait for any more
    out["waiting"] = ({"since": p.get("sent"), "answered": bool(p.get("answered")), "escalated": bool(p.get("escalated")),
                       "friend": p.get("friend") or "", "test": bool(p.get("test"))} if p else None)
    out["told_once"] = len(st.get("events") or [])
    return out


class ToolError(Exception):
    def __init__(self, status: int, message: str, output: str = "") -> None:
        super().__init__(message)
        self.status, self.message, self.output = status, message, output


def check_text(content: Any, *, limit: int, what: str, allow_empty: bool = False, max_chars: int | None = None) -> str:
    """limit is in UTF-8 bytes (a guard on what goes over SSH); max_chars is the user-facing length limit."""
    if not isinstance(content, str):
        raise ToolError(422, f"{what} must be text")
    if "\x00" in content:
        raise ToolError(422, f"{what} contains a NUL byte")
    if not allow_empty and not content.strip():
        raise ToolError(422, f"{what} is empty - refusing to overwrite the server copy with nothing")
    if max_chars is not None and len(content) > max_chars:
        raise ToolError(413, f"{what} is longer than {max_chars} characters")
    if len(content.encode("utf-8")) > limit:
        size = f"{limit // 1024} KB" if limit >= 1024 else f"{limit} bytes"
        raise ToolError(413, f"{what} is larger than {size}")
    return content


class Tools:
    def __init__(self, link: SSHLink, mon: Monitor, cfg: AppConfig) -> None:
        self.link, self.mon, self.cfg = link, mon, cfg
        self.ollama = OllamaClient(link)
        self.engine_client = EngineClient(link)
        self._persona_cache: tuple[float, str] | None = None

    # -- plumbing -----------------------------------------------------------------------------
    async def _run(self, label: str, command: str, *, input: str | None = None, timeout: float = 30,
                   ok_codes: tuple[int, ...] = (0,)) -> RunResult:
        try:
            res = await self.link.run(command, input=input, timeout=timeout)
        except LinkDown as exc:
            raise ToolError(503, f"server not reachable: {exc}") from exc
        except TimeoutError as exc:
            self.mon.add_event("error", "tool", f"{label}: timed out")
            raise ToolError(504, str(exc)) from exc
        if res.exit_status not in ok_codes:
            if _SUDO_PW.search(res.stderr):
                msg = ("sudo on the server asked for a password. Install the narrow sudoers rule from "
                       "server/sudoers-latodash (see README) and try again.")
                self.mon.add_event("error", "tool", f"{label}: sudo needs a password")
                raise ToolError(403, msg, res.stderr)
            detail = (res.stderr or res.stdout).strip()[-600:]
            self.mon.add_event("error", "tool", f"{label} failed (exit {res.exit_status}): {detail[:200]}")
            raise ToolError(502, f"{label} failed (exit {res.exit_status})", detail)
        return res

    def _save_local(self, name: str, content: str) -> str | None:
        """Mirror of the .bat behaviour: keep a PC copy, previous one as <name>.pc-backup."""
        d = self.cfg.latochan_dir
        if not d or not d.is_dir():
            return None
        target = d / name                 # name may hold one fixed sub-folder (personas/alt.md)
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            backup = target.with_name(target.name + ".pc-backup")
            backup.write_bytes(target.read_bytes())
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(content)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return str(target)

    # -- bot / service control -------------------------------------------------------------------
    async def restart_bot(self) -> dict[str, Any]:
        unit = shlex.quote(self.cfg.server.bot_unit)
        self.mon.add_event("warn", "tool", "Restarting LatoChan…")
        res = await self._run(
            "restart LatoChan",
            f"sudo -n systemctl restart {unit} && sleep 5 && systemctl is-active {unit} "
            f"&& journalctl -u {unit} -n 3 --no-pager -o cat",
            timeout=60,
        )
        self.mon.add_event("info", "tool", "LatoChan restarted")
        return {"ok": True, "output": res.stdout.strip()}

    async def bot_power(self, on: bool, free_gpus: bool = False) -> dict[str, Any]:
        """Turn LatoChan on or off. Off = stopped AND disabled, so she stays off after a server reboot until
        switched back on here. The commands are fixed strings so the sudoers rule can match them exactly.
        free_gpus (off only): also switch off Ollama + the other VRAM services, so the cards are completely free.
        On: her engine (Ollama, or lato-llm + lato-embed once she's on llama.cpp) is switched back on first."""
        unit = shlex.quote(self.cfg.server.bot_unit)
        gpus: dict[str, str] = {}
        if on:
            self.mon.add_event("warn", "tool", "Turning LatoChan on…")
            srv = self.cfg.server
            for u in ((srv.engine_unit, srv.embed_unit) if self.mon.on_engine() else (srv.ollama_unit,)):
                gpus[u] = await self._unit_power(u, True)
            res = await self._run("turn LatoChan on", f"sudo -n systemctl enable --now {unit} && sleep 5 && "
                                  f"systemctl is-active {unit} && journalctl -u {unit} -n 3 --no-pager -o cat", timeout=60)
        else:
            self.mon.add_event("warn", "tool", "Turning LatoChan off…" + (" and freeing the GPUs" if free_gpus else ""))
            res = await self._run("turn LatoChan off", f"sudo -n systemctl disable --now {unit}; "
                                  f"systemctl is-active {unit}", timeout=60, ok_codes=(0, 3))
            if free_gpus:
                for u in self.cfg.server.vram_units:
                    if self.mon.services and not (self.mon.services.get(u) or {}).get("enabled"):
                        continue                  # not installed on the server (e.g. lato-llm before the migration)
                    gpus[u] = await self._unit_power(u, False)
        state = (res.stdout.strip().splitlines() or ["?"])[0 if on else -1]
        extra = "".join(f", {u.removesuffix('.service')} {st}" for u, st in gpus.items())
        self.mon.add_event("info", "tool", f"LatoChan is {'ON' if on else 'OFF'} ({state}){extra}")
        return {"ok": True, "on": on, "state": state, "gpu_services": gpus,
                "output": "\n".join([res.stdout.strip(), *(f"{u}: {st}" for u, st in gpus.items())]).strip()}

    # -- services that hold VRAM (Ollama, ComfyUI): on = enable --now, off = disable --now (stays off after a reboot)
    async def _unit_power(self, unit: str, on: bool) -> str:
        verb = "enable --now" if on else "disable --now"
        u = shlex.quote(unit)
        res = await self._run(f"{'start' if on else 'stop'} {unit}", f"sudo -n systemctl {verb} {u} && sleep 2; systemctl is-active {u}",
                              timeout=90, ok_codes=(0, 3))
        states = ("active", "inactive", "activating", "deactivating", "failed", "reloading")
        state = next((ln.strip() for ln in reversed(res.stdout.splitlines()) if ln.strip() in states), "unknown")
        if (state == "active") != on and not (on and state == "activating"):
            detail = (res.stderr or res.stdout).strip()[-400:]
            self.mon.add_event("error", "tool", f"{unit} is {state} after switching it {'on' if on else 'off'}")
            raise ToolError(502, f"{unit} is {state} after switching it {'on' if on else 'off'}", detail)
        return state

    async def gpu_service(self, unit: str, on: bool) -> dict[str, Any]:
        if unit not in self.cfg.server.vram_units:
            raise ToolError(422, "not a GPU service LatoDash may switch")
        self.mon.add_event("warn", "tool", f"Switching {unit} {'on' if on else 'off'}…")
        state = await self._unit_power(unit, on)
        self.mon.add_event("info", "tool", f"{unit} is {state}")
        return {"ok": True, "unit": unit, "on": on, "state": state, "output": f"{unit}: {state}"}

    # -- load her model a minute after a reboot (lato-preload.service): on = enable, off = disable; nothing starts now
    async def preload(self, on: bool) -> dict[str, Any]:
        unit = shlex.quote(self.cfg.server.preload_unit)
        verb = "enable" if on else "disable"
        res = await self._run(f"{verb} model preload", f"sudo -n systemctl {verb} {unit} 2>&1; systemctl is-enabled {unit}",
                              timeout=30, ok_codes=(0, 1))
        state = (res.stdout.strip().splitlines() or ["?"])[-1].strip()
        if (state == "enabled") != on:
            detail = (res.stderr or res.stdout).strip()[-400:]
            if "No such file" in detail or "not found" in detail or state in ("", "?"):
                detail = "lato-preload isn't installed on the server yet (see dashboard/README.md, sudo section). " + detail
            self.mon.add_event("error", "tool", f"model preload is {state or 'unknown'} after switching it {'on' if on else 'off'}")
            raise ToolError(502, f"model preload is {state or 'unknown'} after switching it {'on' if on else 'off'}", detail)
        self.mon.add_event("info", "tool", "Her model will load ~1 min after a reboot" if on else "Model preload after a reboot: off")
        return {"ok": True, "on": on, "state": state, "output": f"{self.cfg.server.preload_unit}: {state}"}

    # -- which engine runs her (Ollama migration: latochan/deploy/engine, lato-engine-ctl) ---------------------------
    async def engine(self) -> dict[str, Any]:
        """backend (ollama | openai), profile, profiles, services and health. installed=False when lato-engine-ctl or
        its sudo rule isn't on the server yet (the card then says how to install it)."""
        res = await self._run("read engine state", f"sudo -n {ENGINE_HELPER} status --json", timeout=20, ok_codes=(0, 1, 2, 127))
        lines = res.stdout.strip().splitlines()
        try:
            st = json.loads(lines[-1]) if res.exit_status == 0 and lines else None
        except ValueError:
            st = None
        if not isinstance(st, dict):
            return {"installed": False, "backend": "ollama", "profiles": [], "services": {}, "health": {},
                    "output": (res.stderr or res.stdout).strip()[-300:]}
        self.mon.engine_state(st)
        return st

    async def engine_use(self, target: str) -> dict[str, Any]:
        """Switch her engine: a llama.cpp profile, or "ollama". lato-engine-ctl puts Ollama back by itself if
        llama.cpp doesn't come up."""
        if not _PROFILE.fullmatch(target or "") or target == "embed":
            raise ToolError(422, "pick one of the profiles, or ollama")
        label = "Ollama" if target == "ollama" else f"llama.cpp ({target})"
        self.mon.add_event("warn", "tool", f"Switching her to {label} (she restarts; the model loads, ~1 min)…")
        res = await self._run(f"switch her to {label}", f"sudo -n {ENGINE_HELPER} use {shlex.quote(target)}", timeout=330)
        out = res.stdout.strip().splitlines()
        self.mon.add_event("info", "tool", out[-1] if out else f"now on {label}")
        return {"ok": True, "target": target, "output": res.stdout.strip()}

    async def engine_restart(self) -> dict[str, Any]:
        self.mon.add_event("warn", "tool", "Restarting her llama.cpp engine (replies wait ~30 s)…")
        res = await self._run("restart the engine", f"sudo -n {ENGINE_HELPER} restart", timeout=300)
        self.mon.add_event("info", "tool", "Engine restarted")
        return {"ok": True, "output": res.stdout.strip()}

    async def restart_ollama(self) -> dict[str, Any]:
        unit = shlex.quote(self.cfg.server.ollama_unit)
        self.mon.add_event("warn", "tool", "Restarting Ollama… (model will reload on next message)")
        res = await self._run("restart Ollama",
                              f"sudo -n systemctl restart {unit} && sleep 3 && systemctl is-active {unit}", timeout=90)
        self.mon.add_event("info", "tool", "Ollama restarted")
        return {"ok": True, "output": res.stdout.strip()}

    async def wake(self) -> dict[str, Any]:
        """Power the server on with Wake-on-LAN. Runs on this PC (no SSH: the server is off), so it needs the
        server's MAC in config.toml and only works on the same LAN."""
        w = self.cfg.wake
        if not w.mac:
            raise ToolError(422, "No MAC address set. Add [wake] mac = \"AA:BB:CC:DD:EE:FF\" to config.toml "
                                 "(the server's network card; run `ip -br link` on the server to see it).")
        targets = [w.broadcast] if w.broadcast else [default_broadcast(self.cfg.ssh.host), "255.255.255.255"]
        try:
            sent = await asyncio.to_thread(send_magic_packet, w.mac, targets, w.port)
        except OSError as exc:
            self.mon.add_event("error", "tool", f"Wake-on-LAN failed: {exc}")
            raise ToolError(502, str(exc)) from exc
        self.mon.add_event("warn", "tool", f"Wake-on-LAN packet sent to {', '.join(sent)} - the server takes ~1-2 min to boot")
        return {"ok": True, "sent_to": sent,
                "output": f"Magic packet sent to {', '.join(sent)}. If the server is shut down and Wake-on-LAN is "
                          "enabled it boots in a minute or two; LatoChan starts on her own."}

    async def thinking(self, mode: str) -> dict[str, Any]:
        if mode not in ("on", "off", "toggle"):
            raise ToolError(422, "mode must be on, off or toggle")
        res = await self._run("thinking toggle", f"lato-config thinking {mode}")
        on = "[ON]" in res.stdout
        self.mon.settings = {**self.mon.settings, "thinking": on}
        self.mon.add_event("info", "tool", f"Thinking mode {'ON' if on else 'OFF'}")
        return {"thinking": on, "output": res.stdout.strip()}

    # -- bot settings + gif library (the server owns the rules: botsettings.py / gifstore.py) ------------
    async def _json_tool(self, label: str, command: str, *, input: str | None = None, timeout: float = 30) -> dict[str, Any]:
        res = await self._run(label, command, input=input, timeout=timeout, ok_codes=(0, 1))
        if res.exit_status == 1:
            msg = (res.stderr or res.stdout).strip()
            if msg.startswith("rejected:"):
                raise ToolError(422, msg[len("rejected:"):].strip() or "rejected")
            self.mon.add_event("error", "tool", f"{label} failed: {msg[:200]}")
            raise ToolError(502, f"{label} failed", msg[-600:])
        try:
            data = json.loads(res.stdout)
        except ValueError:
            raise ToolError(502, f"{label}: the server sent something unexpected", res.stdout[-300:]) from None
        if not isinstance(data, dict):
            raise ToolError(502, f"{label}: the server sent something unexpected")
        return data

    async def bot_settings(self) -> dict[str, Any]:
        data = await self._json_tool("read settings", "lato-config json")
        if isinstance(data.get("values"), dict):
            self.mon.settings = {**self.mon.settings, **data["values"]}
        return data

    async def bot_settings_apply(self, values: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(values, dict) or not values:
            raise ToolError(422, "nothing to save")
        if len(values) > MAX_SETTING_CHANGES:
            raise ToolError(422, f"too many changes at once (max {MAX_SETTING_CHANGES})")
        for key, val in values.items():
            if not _SETTING_KEY.fullmatch(str(key)):
                raise ToolError(422, "unexpected setting name")
            if not (isinstance(val, (bool, int, float)) or (isinstance(val, str) and len(val) <= 20)):
                raise ToolError(422, f"{key}: unexpected value")
        data = await self._json_tool("save settings", "lato-config apply", input=json.dumps(values))
        if isinstance(data.get("values"), dict):
            self.mon.settings = {**self.mon.settings, **data["values"]}
        names = ", ".join(sorted(values))
        self.mon.add_event("info", "tool", f"Bot settings saved: {names[:200]}")
        return data

    async def bot_settings_reset(self, keys: list[str] | None = None) -> dict[str, Any]:
        keys = keys or []
        if len(keys) > MAX_SETTING_CHANGES:
            raise ToolError(422, f"too many settings to reset at once (max {MAX_SETTING_CHANGES})")
        if not all(isinstance(k, str) and _SETTING_KEY.fullmatch(k) for k in keys):
            raise ToolError(422, "unexpected setting name")
        cmd = "lato-config reset" + "".join(" " + shlex.quote(k) for k in keys)
        data = await self._json_tool("reset settings", cmd)
        if isinstance(data.get("values"), dict):
            self.mon.settings = {**self.mon.settings, **data["values"]}
        self.mon.add_event("warn", "tool", "Bot settings reset to defaults" + (f" ({len(keys)})" if keys else ""))
        return data

    async def gifs(self) -> dict[str, Any]:
        return await self._json_tool("read gifs", "lato-gifs json")

    @staticmethod
    def check_gif_request(op: str, moods: Any) -> dict[str, list[str]]:
        if op not in ("add", "remove", "replace"):
            raise ToolError(422, "op must be add, remove or replace")
        if not isinstance(moods, dict) or not moods or len(moods) > 40:
            raise ToolError(422, "nothing to do")
        out: dict[str, list[str]] = {}
        for mood, links in moods.items():
            if not isinstance(mood, str) or not _MOOD.fullmatch(mood):
                raise ToolError(422, f"bad mood name: {str(mood)[:30]!r} (lowercase letters and underscores)")
            if not isinstance(links, list) or len(links) > MAX_GIF_LINKS or not all(
                    isinstance(x, str) and len(x) <= MAX_GIF_LINK_LEN for x in links):
                raise ToolError(422, f"{mood}: too many or oversized links")
            out[mood] = links
        return out

    async def gifs_apply(self, op: str, moods: dict[str, list[str]]) -> dict[str, Any]:
        moods = self.check_gif_request(op, moods)
        data = await self._json_tool("update gifs", "lato-gifs apply", input=json.dumps({"op": op, "moods": moods}), timeout=60)
        self.mon.add_event("info", "tool", f"Gifs {op}: +{data.get('added', 0)} / -{data.get('removed', 0)} "
                           f"({', '.join(sorted(moods))[:120]})")
        return data

    def _pc_gif_root(self) -> Path:
        d = self.cfg.latochan_dir
        if not d or not d.is_dir():
            raise ToolError(409, "No PC folder is set up (app.latochan_dir in config.toml)")
        return d / "gifs"

    def _read_pc_gifs(self) -> dict[str, list[str]]:
        root = self._pc_gif_root()
        found: dict[str, list[str]] = {}
        if not root.is_dir():
            return found
        for sub in sorted(root.iterdir()):
            f = sub / "links.txt"
            if not (sub.is_dir() and _MOOD.fullmatch(sub.name) and f.is_file()):
                continue
            seen: list[str] = []
            for line in f.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                line = line.strip()
                if line.startswith("https://") and len(line) <= MAX_GIF_LINK_LEN and line not in seen:
                    seen.append(line)
            found[sub.name] = seen[:MAX_GIF_LINKS]
        return found

    async def gifs_pc(self) -> dict[str, Any]:
        return {"moods": self._read_pc_gifs(), "folder": str(self._pc_gif_root())}

    async def gifs_import_pc(self, mode: str) -> dict[str, Any]:
        if mode not in ("add", "replace"):
            raise ToolError(422, "mode must be add or replace")
        moods = {m: links for m, links in self._read_pc_gifs().items() if links}
        if not moods:
            raise ToolError(404, "No links found in the PC gifs folder")
        return await self.gifs_apply("replace" if mode == "replace" else "add", moods)

    async def gifs_export_pc(self) -> dict[str, Any]:
        root = self._pc_gif_root()
        data = await self.gifs()
        written = 0
        for mood, links in (data.get("moods") or {}).items():
            if not _MOOD.fullmatch(mood):
                continue
            folder = root / mood
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / "links.txt"
            text = "".join(link + "\n" for link in links)
            if target.exists():
                old = target.read_text(encoding="utf-8-sig", errors="replace")
                if old == text:
                    continue
                if old.strip():
                    target.with_name("links.txt.pc-backup").write_text(old, encoding="utf-8", newline="")
            target.write_text(text, encoding="utf-8", newline="")
            written += 1
        self.mon.add_event("info", "tool", f"Gif library copied to the PC ({written} folders changed)")
        return {"written": written, "folder": str(root)}

    # -- persona ----------------------------------------------------------------------------------
    async def persona_get(self) -> dict[str, Any]:
        path = shlex.quote(self.cfg.server.persona_path)
        res = await self._run("download persona", f"cat -- {path}")
        content = res.stdout
        saved = self._save_local(Path(self.cfg.server.persona_path).name, content)
        self.mon.add_event("info", "tool", f"Persona downloaded ({len(content)} chars)"
                           + (", PC copy saved" if saved else ""))
        return {"content": content, "saved_to": saved}

    async def persona_put(self, content: str) -> dict[str, Any]:
        content = check_text(content, limit=MAX_PERSONA_BYTES, what="persona")
        # Root-owned helper (server/lato-persona-install): backs up, then installs stdin as the persona.
        # A fixed command with no arguments keeps the sudoers rule exact (sudo-rs allows no wildcards).
        res = await self._run("upload persona", f"sudo -n {PERSONA_HELPER}", input=content, timeout=30)
        stamp = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else "?"
        self._persona_cache = None        # next Brain CLI chat re-reads the full prompt
        saved = self._save_local(Path(self.cfg.server.persona_path).name, content)
        self.mon.add_event("info", "tool", f"Persona uploaded; old version kept as .bak-{stamp}")
        return {"backup": f"{self.cfg.server.persona_path}.bak-{stamp}", "saved_to": saved}

    # -- persona toggle: "usual" (her usual persona) and "alt" (the one being tested), in personas/<slot>.md next to persona.md.
    #    The bot only reads persona.md; "use" copies a slot into it (server/lato-persona-install, which backs up first).
    def _slot_dir(self) -> str:
        return str(Path(self.cfg.server.persona_path).parent / "personas").replace("\\", "/")

    async def persona_slots(self) -> dict[str, Any]:
        """Both slots + which one she's on. live = the slot the last switch picked (personas/.live, usual if none)
        while persona.md still holds its text; None = persona.md was changed outside the toggle (e.g. the Upload
        persona .bat). Same rule as server/lato-persona-install: never guessed from content alone, because usual,
        alt and persona.md can all be identical (alt starts as a copy of usual)."""
        live_path = self.cfg.server.persona_path
        files = {"live": live_path, "marker": f"{self._slot_dir()}/.live",
                 **{s: f"{self._slot_dir()}/{s}.md" for s in PERSONA_SLOTS}}
        # fixed script, no user input; prints one JSON object
        script = ("import json,sys\nout={}\nfor k,p in json.loads(sys.argv[1]).items():\n"
                  "    try: out[k]=open(p,encoding='utf-8').read()\n    except FileNotFoundError: out[k]=None\n"
                  "print(json.dumps(out))")
        res = await self._run("read personas", f"python3 -c {shlex.quote(script)} {shlex.quote(json.dumps(files))}")
        try:
            got = json.loads(res.stdout)
        except ValueError as e:
            raise ToolError(502, "couldn't read the persona slots", res.stdout[-300:]) from e
        live_text = got.get("live")
        slots = {s: {"content": got.get(s), "exists": got.get(s) is not None, "chars": len(got.get(s) or "")}
                 for s in PERSONA_SLOTS}
        picked = (got.get("marker") or "").strip()
        picked = picked if picked in PERSONA_SLOTS else "usual"
        live = picked if slots[picked]["exists"] and got.get(picked) == live_text else None
        return {"slots": slots, "live": live, "seeded": slots["usual"]["exists"],
                "live_chars": len(live_text or ""), "labels": PERSONA_SLOT_LABELS}

    async def persona_slot_get(self, slot: str) -> dict[str, Any]:
        self._check_slot(slot)
        data = await self.persona_slots()
        content = data["slots"][slot]["content"]
        if content is None and slot == "usual":
            content = await self._live_persona()          # not seeded yet: the usual slot is what she runs now
        content = content or ""
        saved = self._save_local(f"personas/{slot}.md", content) if content else None
        self.mon.add_event("info", "tool", f"Persona slot {slot} downloaded ({len(content)} chars)")
        return {"content": content, "saved_to": saved, "live": data["live"] == slot or (slot == "usual" and not data["seeded"])}

    async def persona_slot_put(self, slot: str, content: str) -> dict[str, Any]:
        self._check_slot(slot)
        content = check_text(content, limit=MAX_PERSONA_BYTES, what="persona")
        res = await self._run(f"save persona slot {slot}", f"sudo -n {PERSONA_HELPER} save {slot}", input=content, timeout=30)
        stamp, live = self._stamp(res.stdout)
        if live:
            self._persona_cache = None
        saved = self._save_local(f"personas/{slot}.md", content)
        self.mon.add_event("info", "tool", f"Persona slot {slot} saved" + (" (she's on it: live now)" if live else ""))
        return {"backup": f"{self._slot_dir()}/{slot}.md.bak-{stamp}", "live": live, "saved_to": saved}

    async def persona_slot_use(self, slot: str) -> dict[str, Any]:
        self._check_slot(slot)
        res = await self._run(f"use persona {slot}", f"sudo -n {PERSONA_HELPER} use {slot}", timeout=30)
        stamp, _ = self._stamp(res.stdout)
        self._persona_cache = None
        with contextlib.suppress(ToolError):          # keep ..\latochan\persona.md = what she runs (like Pull persona)
            self._save_local(Path(self.cfg.server.persona_path).name, await self._live_persona())
        self.mon.add_event("warn", "tool", f"Her persona is now: {PERSONA_SLOT_LABELS[slot]}")
        return {"live": slot, "backup": f"{self.cfg.server.persona_path}.bak-{stamp}",
                "output": f"{PERSONA_SLOT_LABELS[slot]} is live on her next message"}

    @staticmethod
    def _check_slot(slot: str) -> None:
        if slot not in PERSONA_SLOTS:
            raise ToolError(422, f"unknown persona slot (use {' or '.join(PERSONA_SLOTS)})")

    @staticmethod
    def _stamp(out: str) -> tuple[str, bool]:
        last = (out.strip().splitlines() or ["?"])[-1].split()
        return (last[0] if last else "?"), "live" in last[1:]

    async def _live_persona(self) -> str:
        res = await self._run("download persona", f"cat -- {shlex.quote(self.cfg.server.persona_path)}")
        return res.stdout

    async def persona_text(self, max_age: float = 120) -> str:
        """Her full system prompt as the bot builds it (persona + rules + enabled modules), for the Brain CLI.
        Falls back to the bare persona file on a server without lato-prompt."""
        if self._persona_cache and time.monotonic() - self._persona_cache[0] < max_age:
            return self._persona_cache[1]
        try:
            res = await self._run("read prompt", "lato-prompt --raw")
        except ToolError:
            res = await self._run("read persona", f"cat -- {shlex.quote(self.cfg.server.persona_path)}")
        self._persona_cache = (time.monotonic(), res.stdout)
        return res.stdout

    async def prompt_info(self) -> dict[str, Any]:
        """Size of each part of her system prompt (lato-prompt)."""
        res = await self._run("prompt sizes", "lato-prompt")
        return {"output": res.stdout.rstrip()}

    # -- memory -----------------------------------------------------------------------------------
    async def memory_get(self) -> dict[str, Any]:
        res = await self._run("download memory", "lato-memory export")
        saved = self._save_local(MEMORY_FILE, res.stdout)
        self.mon.add_event("info", "tool", "Memory downloaded" + (", PC copy saved" if saved else ""))
        return {"content": res.stdout, "saved_to": saved}

    async def memory_put(self, content: str) -> dict[str, Any]:
        content = check_text(content, limit=MAX_MEMORY_BYTES, what="memory file")
        res = await self._run("upload memory", "lato-memory import", input=content, timeout=60)
        saved = self._save_local(MEMORY_FILE, content)
        self.mon.add_event("info", "tool", "Memory uploaded (server backed up the old DB)")
        return {"output": (res.stdout + res.stderr).strip(), "saved_to": saved}

    async def memory_list(self, who: str | None = None) -> dict[str, Any]:
        cmd = "lato-memory list"
        if who:
            if not _WHO.fullmatch(who):
                raise ToolError(422, "name/id has unexpected characters")
            cmd += " " + shlex.quote(who)
        res = await self._run("list memory", cmd)
        return {"output": res.stdout.rstrip()}

    # -- discord ----------------------------------------------------------------------------------
    # -- reminders (the pinned "LatoChan state" message; lato-reminders-edit needs the bot token -> sudo) -----
    async def reminders(self) -> dict[str, Any]:
        return await self._json_tool("read reminders", f"sudo -n {REMINDERS_CMD}", input=json.dumps({"op": "list"}), timeout=30)

    async def reminders_apply(self, op: dict[str, Any]) -> dict[str, Any]:
        kind = op.get("op")
        if kind not in ("add", "update", "done", "remove"):
            raise ToolError(422, "op must be add, update, done or remove")
        clean: dict[str, Any] = {"op": kind}
        if kind != "add":
            if not re.fullmatch(r"[0-9a-f]{8}", str(op.get("id") or "")):
                raise ToolError(422, "which reminder?")
            clean["id"] = op["id"]
        if "text" in op and op["text"] is not None:
            clean["text"] = check_text(op["text"], limit=1200, max_chars=300, what="reminder")
        elif kind == "add":
            raise ToolError(422, "reminder text is empty")
        if "when" in op:
            w = op["when"]
            if w is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(w)):
                raise ToolError(422, "time must look like 2026-11-09T10:00")
            clean["when"] = w
        if kind == "done":
            clean["done"] = bool(op.get("done", True))
        data = await self._json_tool(f"{kind} reminder", f"sudo -n {REMINDERS_CMD}", input=json.dumps(clean), timeout=30)
        self.mon.add_event("info", "tool", f"Reminder {kind}: {clean.get('text', clean.get('id', ''))[:80]}")
        return data

    # -- her self-alerts (read-only) ---------------------------------------------------------------
    async def bot_alerts(self) -> dict[str, Any]:
        res = await self._run("read her alerts", BOT_ALERTS_CMD, timeout=15)
        parts = (res.stdout.split(_SEP) + [""] * 5)[:5]
        try:
            now = float(parts[3].strip())
        except ValueError:
            now = time.time()
        return bot_alerts_summary(parts[0], parts[1], parts[2], now, parts[4])

    # -- lights (lato-lights on the server; key file is readable by owner, so no sudo) ------------
    async def lights(self) -> dict[str, Any]:
        return await self._json_tool("read lights", f"{LIGHTS_CMD} json", timeout=20)

    async def lights_apply(self, op: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        dev = str(op.get("device") or "")
        if not dev or len(dev) > 40:
            raise ToolError(422, "which light?")
        clean["device"] = dev
        if op.get("power") is not None:
            if op["power"] not in ("on", "off", "toggle"):
                raise ToolError(422, "power must be on, off or toggle")
            clean["power"] = op["power"]
        if op.get("brightness") is not None:
            b = op["brightness"]
            if not isinstance(b, int) or isinstance(b, bool) or not 1 <= b <= 100:
                raise ToolError(422, "brightness must be 1-100")
            clean["brightness"] = b
        for k, allowed in (("color", LIGHT_COLORS), ("temperature", LIGHT_TEMPS)):
            if op.get(k) is not None:
                if op[k] not in allowed:
                    raise ToolError(422, f"unknown {k}")
                clean[k] = op[k]
        data = await self._json_tool("change light", f"{LIGHTS_CMD} apply", input=json.dumps(clean), timeout=20)
        self.mon.add_event("info", "tool", f"Light {dev}: " + ", ".join(f"{k}={v}" for k, v in clean.items() if k != "device"))
        return data

    # -- friends (lato-friends on the server; the bot re-reads friends.json live) ----------------
    async def friends(self) -> dict[str, Any]:
        return await self._json_tool("read friends", "lato-friends json")

    async def friends_apply(self, op: str, user_id: str, name: str = "") -> dict[str, Any]:
        if op not in ("add", "remove", "trust", "untrust"):
            raise ToolError(422, "op must be add, remove, trust or untrust")
        if not _USER_ID.fullmatch(user_id or ""):
            raise ToolError(422, "that isn't a Discord user ID (17-20 digits)")
        name = check_text(name or "", limit=128, max_chars=32, what="name", allow_empty=True).strip()
        data = await self._json_tool(f"{op} friend", "lato-friends apply",
                                     input=json.dumps({"op": op, "id": user_id, "name": name}))
        done = {"add": "added", "remove": "removed", "trust": "marked trusted", "untrust": "no longer trusted"}[op]
        self.mon.add_event("info", "tool", f"Friend {done}: {name or user_id}")
        return data

    # -- play time (lato-playtime on the server reads her records as owner: no sudo) -----------------
    async def playtime(self) -> dict[str, Any]:
        return await self._json_tool("read play time", "lato-playtime --json")

    # -- what she watched with people (lato-watched reads her records as owner: no sudo) -------------------
    async def watched(self) -> dict[str, Any]:
        return await self._json_tool("read what she watched", "lato-watched --json")

    # -- inside her (lato-state: schedule, mood, votes; no sudo) --------------------------------------
    async def state(self) -> dict[str, Any]:
        return await self._json_tool("read her state", "lato-state json")

    async def state_cancel(self, job_id: int) -> dict[str, Any]:
        if isinstance(job_id, bool) or not isinstance(job_id, int) or not 1 <= job_id < 10**9:
            raise ToolError(422, "which job?")
        data = await self._json_tool("cancel job", f"lato-state cancel {job_id}")
        self.mon.add_event("info", "tool", f"Scheduled job #{job_id} cancelled")
        return data

    async def playtime_optout(self, user_id: str, out: bool) -> dict[str, Any]:
        if not _USER_ID.fullmatch(user_id or ""):
            raise ToolError(422, "that isn't a Discord user ID (17-20 digits)")
        data = await self._json_tool("change play-time tracking", f"lato-playtime optout {user_id} {'on' if out else 'off'}")
        self.mon.add_event("info", "tool", f"Play-time tracking {'off' if out else 'on'} for {user_id}")
        return data

    async def say(self, text: str, channel: str | None = None) -> dict[str, Any]:
        text = check_text(text, limit=8000, max_chars=2000, what="message")  # Discord's limit is 2000 characters
        cmd = "sudo -n lato-say"
        if channel:
            if not _CHANNEL.fullmatch(channel):
                raise ToolError(422, "channel must be a numeric Discord channel ID")
            cmd += f" -c {shlex.quote(channel)}"
        res = await self._run("post as LatoChan", cmd + ' "$(cat)"', input=text, timeout=30)
        self.mon.add_event("info", "tool", f"Posted as LatoChan: {text[:120]}")
        return {"output": res.stdout.strip()}

    # -- models -----------------------------------------------------------------------------------
    async def models(self) -> list[dict[str, Any]]:
        try:
            return await self.ollama.tags()
        except LinkDown as exc:
            raise ToolError(503, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ToolError(502, f"couldn't list models: {exc}") from exc

    async def model_load(self, name: str) -> dict[str, Any]:
        try:
            valid_model(name)
            self.mon.add_event("info", "tool", f"Loading {name} into VRAM…")
            t0 = time.monotonic()
            await self.ollama.load(name, num_ctx=self.cfg.server.num_ctx)
        except ValueError as exc:
            raise ToolError(422, str(exc)) from exc
        except LinkDown as exc:
            raise ToolError(503, str(exc)) from exc
        except (OllamaError, Exception) as exc:  # noqa: BLE001
            self.mon.add_event("error", "tool", f"load {name} failed: {exc}")
            raise ToolError(502, str(exc)) from exc
        secs = time.monotonic() - t0
        self.mon.add_event("info", "tool", f"{name} loaded in {secs:.1f}s")
        return {"ok": True, "seconds": round(secs, 1)}

    async def set_live_model(self, name: str) -> dict[str, Any]:
        """Switch LatoChan's brain (LLM_MODEL in /etc/latochan.env) and restart her. Ollama models only: on llama.cpp
        the Brain card picks a profile instead."""
        try:
            valid_model(name)
        except ValueError as exc:
            raise ToolError(422, str(exc)) from exc
        if self.mon.on_engine():
            raise ToolError(409, "she's on llama.cpp: pick a profile in Tools → Brain (or switch her back to Ollama there first)")
        self.mon.add_event("warn", "tool", f"Switching LatoChan to {name} (she restarts)…")
        res = await self._run("switch model", f"sudo -n {MODEL_HELPER} {shlex.quote(name)}", timeout=60)
        self.mon.settings = {**self.mon.settings, "live_model": name}
        self.mon.add_event("info", "tool", f"LatoChan now runs on {name}")
        return {"ok": True, "output": res.stdout.strip()}

    async def model_unload(self, name: str) -> dict[str, Any]:
        try:
            await self.ollama.unload(valid_model(name))
        except ValueError as exc:
            raise ToolError(422, str(exc)) from exc
        except LinkDown as exc:
            raise ToolError(503, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ToolError(502, str(exc)) from exc
        self.mon.add_event("warn", "tool", f"{name} unloaded from VRAM")
        return {"ok": True}


class ChatService:
    """Direct model access for the CLI tab: streams tokens and reports speed."""

    def __init__(self, tools: Tools, mon: Monitor, cfg: AppConfig) -> None:
        self.tools, self.mon, self.cfg = tools, mon, cfg

    async def stream(self, *, messages: list[dict[str, str]], model: str | None, persona: bool,
                     think: bool, temperature: float | None, max_tokens: int) -> AsyncIterator[dict[str, Any]]:
        on_engine = self.mon.on_engine()     # llama.cpp: one model, the one she runs (the model picker doesn't apply)
        model = (self.mon.engine.get("model") or "engine") if on_engine else (model or self.cfg.server.default_model)
        try:
            valid_model(model)
        except ValueError:
            yield {"type": "error", "message": "invalid model name"}
            return
        system: list[dict[str, str]] = []
        if persona:
            try:
                system = [{"role": "system", "content": await self.tools.persona_text()}]
            except ToolError as exc:
                yield {"type": "error", "message": f"couldn't read persona: {exc.message}"}
                return
        options: dict[str, Any] = {"num_ctx": self.cfg.server.num_ctx, "num_predict": max_tokens}
        if temperature is not None:
            options["temperature"] = temperature
        payload = {"model": model, "messages": system + messages, "think": think,
                   "keep_alive": "24h", "options": options}
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        self.mon.add_event("info", "cli", f"CLI → {model}: {last_user[:200]}")
        yield {"type": "start", "model": model}
        t0 = time.monotonic()
        try:
            client = self.tools.engine_client if on_engine else self.tools.ollama
            async for chunk in client.chat_stream(payload):
                msg = chunk.get("message") or {}
                if msg.get("thinking"):
                    yield {"type": "thinking", "text": msg["thinking"]}
                if msg.get("content"):
                    yield {"type": "token", "text": msg["content"]}
                if chunk.get("done"):
                    stats = _chat_stats(chunk, time.monotonic() - t0)
                    self.mon.record_cli_generation(stats)
                    self.mon.add_event("info", "cli", f"CLI ← {stats['gen_tokens']} tok @ "
                                       f"{stats['gen_tps'] or 0:.1f} tok/s ({stats['wall_s']:.1f}s)", stats)
                    yield {"type": "done", "stats": stats}
        except LinkDown as exc:
            yield {"type": "error", "message": f"server not reachable: {exc}"}
        except OllamaError as exc:
            self.mon.add_event("error", "cli", f"CLI chat failed: {exc}")
            yield {"type": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            self.mon.add_event("error", "cli", f"CLI chat failed: {type(exc).__name__}: {exc}")
            yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}


def _chat_stats(chunk: dict[str, Any], wall_s: float) -> dict[str, Any]:
    def secs(key: str) -> float:
        return (chunk.get(key) or 0) / 1e9

    gen_tok, pr_tok = chunk.get("eval_count") or 0, chunk.get("prompt_eval_count") or 0
    gen_s, pr_s = secs("eval_duration"), secs("prompt_eval_duration")
    return {
        "gen_tokens": gen_tok, "prompt_tokens": pr_tok,
        "gen_tps": round(gen_tok / gen_s, 2) if gen_s else None,
        "prompt_tps": round(pr_tok / pr_s, 2) if pr_s else None,
        "load_s": round(secs("load_duration"), 2), "total_s": round(secs("total_duration"), 2),
        "wall_s": round(wall_s, 2), "done_reason": chunk.get("done_reason"),
    }
