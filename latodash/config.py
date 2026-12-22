"""Configuration: a TOML file next to the launcher, with safe defaults for everything.

Relative paths in the file are resolved against the folder that holds the config file,
so the dashboard folder can be moved or copied without editing paths.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised only on Python 3.10
    import tomli as tomllib

from .wol import parse_mac


class ConfigError(ValueError):
    """Raised when the config file is missing a required value or has a bad one."""


@dataclass(frozen=True)
class SSHConfig:
    host: str
    user: str
    key_file: Path
    known_hosts: Path
    port: int = 22
    connect_timeout: float = 8.0
    keepalive_interval: float = 15.0


@dataclass(frozen=True)
class ServerConfig:
    bot_unit: str = "latochan.service"
    ollama_unit: str = "ollama.service"
    engine_unit: str = "lato-llm.service"     # llama.cpp, her model (Ollama migration, latochan/deploy/engine)
    embed_unit: str = "lato-embed.service"    # llama.cpp embedder for memory search (processor only)
    engine_port: int = 8095
    extra_units: tuple[str, ...] = (
        "gpu-watchdog.service",
        "gpu-fan-nvidia.service",
        "gpu-power-limit.service",       # oneshot: "done" when it ran fine, an alert only if it failed
        "lato-reminders.timer",
        "comfyui.service",               # holds VRAM while running; off (disabled) is normal, no alert
        "lato-preload.service",          # loads her model ~1 min after boot when switched on (Tools); runs once
    )
    preload_unit: str = "lato-preload.service"
    # services besides Ollama that hold VRAM and can be switched off from Tools (or with LatoChan)
    gpu_units: tuple[str, ...] = ("comfyui.service",)
    ollama_host: str = "127.0.0.1"
    ollama_port: int = 11434
    persona_path: str = "/opt/latochan/persona.md"
    default_model: str = "latochan-orion"
    num_ctx: int = 8192
    main_channel_id: str = "100000000000001800"
    backfill_hours: int = 24

    @property
    def units(self) -> tuple[str, ...]:
        return (self.bot_unit, self.ollama_unit, self.engine_unit, self.embed_unit, *self.extra_units)

    @property
    def vram_units(self) -> tuple[str, ...]:
        """Everything that holds VRAM and may be switched off: Ollama first, then the extras."""
        return (self.ollama_unit, self.engine_unit,
                *(u for u in self.gpu_units if u not in (self.ollama_unit, self.engine_unit)))


@dataclass(frozen=True)
class WakeConfig:
    """Wake-on-LAN: lets the dashboard power the server on from this PC (see latodash/wol.py)."""
    mac: str = ""            # the server's network card, e.g. "AA:BB:CC:DD:EE:FF"; empty = Wake button disabled
    broadcast: str = ""      # empty = the server's /24 broadcast address (a.b.c.255) plus 255.255.255.255
    port: int = 9


@dataclass(frozen=True)
class Thresholds:
    gpu_junction_warn: float = 95.0
    gpu_junction_crit: float = 100.0
    gpu_edge_warn: float = 85.0      # NVIDIA has no hotspot sensor: alert on core temperature instead
    gpu_edge_crit: float = 92.0
    reply_pending_warn_s: float = 120.0
    reply_pending_crit_s: float = 300.0
    generation_stall_s: float = 180.0
    telemetry_stale_s: float = 12.0
    ollama_slow_ms: float = 3000.0
    disk_warn_pct: float = 90.0
    mem_avail_warn_pct: float = 8.0


@dataclass(frozen=True)
class EyesConfig:
    """Her eyes on this PC (latodash/eyes.py): the picture model, run here by llama.cpp. This PC only: no cloud, ever."""
    model: str = "Qwen3.5-4B-UD-Q4_K_XL.gguf"      # a file in the Hugging Face downloads, or a full path
    server: str = ""                         # llama-server.exe; "" = the newest one LM Studio downloaded
    leave_free_gb: float = 1.0               # graphics memory it leaves alone; more = room for a game, but slower looks
    shows: str = "~/Desktop/shows"           # the folder with episodes: the file that's open in there is what's on
    keep_minutes: int = 5                    # the model leaves the graphics card after this long without a picture


@dataclass(frozen=True)
class AppConfig:
    ssh: SSHConfig
    server: ServerConfig = field(default_factory=ServerConfig)
    thresholds: Thresholds = field(default_factory=Thresholds)
    wake: WakeConfig = field(default_factory=WakeConfig)
    eyes: EyesConfig = field(default_factory=EyesConfig)
    listen_host: str = "127.0.0.1"
    listen_port: int = 8765
    open_browser: bool = True
    latochan_dir: Path | None = None  # PC folder that keeps local copies of persona/memory
    sample_interval: float = 2.0


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"[{name}] must be a table")
    return value


def _path(base: Path, value: Any, name: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{name} must be a non-empty path string")
    p = Path(value).expanduser()
    return p if p.is_absolute() else (base / p).resolve()


def _pick(src: dict[str, Any], cls: type, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """Keep only keys the dataclass knows about, and complain about unknown ones."""
    known = set(cls.__dataclass_fields__) - set(skip)
    unknown = set(src) - known - set(skip)
    if unknown:
        raise ConfigError(f"unknown setting(s) for {cls.__name__}: {', '.join(sorted(unknown))}")
    return {k: v for k, v in src.items() if k in known}


def load_config(path: Path) -> AppConfig:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    base = path.resolve().parent
    with path.open("rb") as fh:
        data = tomllib.load(fh)

    ssh_raw = _section(data, "ssh")
    for key in ("host", "user", "key_file", "known_hosts"):
        if key not in ssh_raw:
            raise ConfigError(f"[ssh] {key} is required")
    ssh_kwargs = _pick(ssh_raw, SSHConfig, skip=("key_file", "known_hosts"))
    ssh = SSHConfig(
        key_file=_path(base, ssh_raw["key_file"], "ssh.key_file"),
        known_hosts=_path(base, ssh_raw["known_hosts"], "ssh.known_hosts"),
        **ssh_kwargs,
    )

    server_raw = _section(data, "server")
    if "extra_units" in server_raw:
        server_raw = {**server_raw, "extra_units": tuple(server_raw["extra_units"])}
    if "gpu_units" in server_raw:
        server_raw = {**server_raw, "gpu_units": tuple(server_raw["gpu_units"])}
    server = ServerConfig(**_pick(server_raw, ServerConfig))
    thresholds = Thresholds(**_pick(_section(data, "thresholds"), Thresholds))
    wake = WakeConfig(**_pick(_section(data, "wake"), WakeConfig))
    if wake.mac:
        try:
            parse_mac(wake.mac)
        except ValueError as exc:
            raise ConfigError(f"[wake] mac: {exc}") from exc

    eyes = EyesConfig(**_pick(_section(data, "eyes"), EyesConfig))

    app_raw = _section(data, "app")
    latochan_dir = app_raw.get("latochan_dir")
    app_kwargs = _pick(app_raw, AppConfig, skip=("ssh", "server", "thresholds", "wake", "eyes", "latochan_dir"))
    cfg = AppConfig(
        ssh=ssh,
        server=server,
        thresholds=thresholds,
        wake=wake,
        eyes=eyes,
        latochan_dir=_path(base, latochan_dir, "app.latochan_dir") if latochan_dir else None,
        **app_kwargs,
    )
    if cfg.listen_host not in ("127.0.0.1", "localhost", "::1"):
        raise ConfigError("app.listen_host must be a loopback address; the dashboard can restart services")
    return cfg
