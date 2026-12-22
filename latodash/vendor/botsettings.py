#!/usr/bin/env python3
"""LatoChan live settings: one schema shared by the gateway, `lato-config` and the LatoDash web UI.

* Stdlib only, so the same file runs in the bot's venv and in the system python used by `lato-config`.
* The settings file is /var/lib/latochan/settings.json (owner latochan, group latodash, mode 664).
  Writers (latodash via lato-config / LatoDash, and the bot itself) edit it IN PLACE under flock, because a
  rename would give the new file to whoever wrote it and lock the other side out.
* Readers never trust the file: every value is coerced and clamped against SCHEMA, unknown keys are
  ignored, a torn or unreadable file keeps the last good values, a missing key falls back to its default.

CLI (used by lato-config; prints JSON where noted):
    botsettings.py show                  human summary
    botsettings.py json                  {"values": {...}, "schema": [...]}
    botsettings.py get KEY
    botsettings.py set KEY VALUE         VALUE: on/off/toggle for switches, a number or a choice otherwise
    botsettings.py apply                 JSON object {"key": value, ...} on stdin; all-or-nothing; prints the new values
    botsettings.py reset [KEY ...]       back to defaults (all keys if none given)
"""
from __future__ import annotations

try:
    import fcntl
except ImportError:  # Windows: only LatoDash (demo + tests) loads this file there, one process, so no lock is needed
    class _NoFlock:
        LOCK_SH = LOCK_EX = LOCK_UN = 0

        @staticmethod
        def flock(_fd, _op) -> None:
            return None

    fcntl = _NoFlock()  # type: ignore[assignment]
import json
import os
import sys
import time

VERSION = "2.1.0"
DEFAULT_PATH = "/var/lib/latochan/settings.json"

# kind: bool | int | float | choice.  group order below is the order the dashboard shows them in.
GROUPS = [
    ("brain", "Brain", "Where her answers come from."),
    ("model", "Voice & memory", "How the local model writes. Changes apply to her next message."),
    ("sleep", "Sleep & wake", "When she is up and when she dozes off."),
    ("gifs", "GIFs", "How often she posts a gif. Links live in the GIFs tab."),
    ("replies", "Chatter",
     "How she answers chat that isn't aimed at her (your messages in the main channel, friends' chat while she's "
     "awake). When someone pings her, replies to her, says her name or asks a question, she always answers."),
    ("timing", "Chat timing", "How patiently she waits."),
    ("features", "Abilities", "Things she can do. Turn off what you don't want."),
    ("mood", "Personality", "A gentle push on top of her persona file."),
]


def _s(key, group, label, kind, default, help="", **kw):
    d = {"key": key, "group": group, "label": label, "kind": kind, "default": default, "help": help}
    d.update(kw)
    return d


SCHEMA = [
    _s("thinking", "brain", "Thinking mode", "bool", False,
       "She reasons before answering. Smarter, but 30-90 s slower per reply."),
    _s("thinking_when", "brain", "Think about", "choice", "direct", "direct = only pings, her name, DMs and questions to her; "
       "always = every reply. She never stops to think while people are waiting for her.", choices=["direct", "always"]),
    _s("think_tokens_group", "brain", "Thinking room in group chats", "int", 1024,
       "Most tokens for thinking plus the answer in server channels (DMs keep 2048). If she thinks past it she answers "
       "without the thought. Lower = no minute-long replies when a thought runs away.", min=256, max=2048, step=128,
       unit="tokens"),
    _s("alt_replies", "brain", "Alt replies (reads the room)", "bool", False,
       "She sorts each message into joking, venting or serious first, then plays along, helps or gets careful. Thinks before every "
       "reply (needs Thinking mode on) and leaves more chatter on read to make up for it. You get a DM if she reads a friend as "
       "seriously not okay. Off = exactly as before."),
    _s("alt_skip", "brain", "Alt replies: chatter left on read", "int", 75,
       "Of chat that isn't a ping, a reply to her, her name or an answer to what she just said. The rest goes by the Chatter "
       "shares. While she's behind she leaves all of it.", min=0, max=100, step=5, unit="%"),
    _s("alt_think_tokens", "brain", "Alt replies: longest think", "int", 800,
       "Cuts her thinking off here (llama.cpp only; the answer comes after it).", min=200, max=1400, step=100, unit="tokens"),

    _s("vision_device", "model", "Image reader runs on", "choice", "gpu",
       "gpu = faster pictures. cpu = frees ~1.1 GB of graphics memory for her model, pictures take a few seconds longer. "
       "Only used once she runs on llama.cpp: on Ollama the image reader always loads on the cards. "
       "Qwen4 on one card always uses cpu, whatever this says (no room).",
       choices=["gpu", "cpu"]),
    _s("voice_guard", "model", "Keep her replies short (voice guard)", "bool", True,
       "Code holds her texting voice: a one-line reminder on each message, blank lines out, at most two lines in chat, "
       "and one rewrite when a reply is too long, a list or a lecture. Asking her to explain lifts the limit. "
       "(Qwen models ignore 'keep it short' in the persona; Orion didn't.)"),
    _s("warm_short", "model", "Short but warm (trial)", "bool", False,
       "Short replies keep some warmth (no bare 'fine' / 'ok.'), tiredness makes her sleepy "
       "and playful instead of stubborn, being woken is sleepy not grumpy, and at most two personality notes stack "
       "on one message. Off = as before."),
    _s("temperature", "model", "Creativity", "float", 0.8, "Lower = steadier, higher = wilder.", min=0.1, max=1.5, step=0.05),
    _s("top_p", "model", "Word variety (top-p)", "float", 0.9, "Lower = safer word choices.", min=0.3, max=1.0, step=0.05),
    _s("max_reply_tokens", "model", "Max reply length", "int", 300, "Rough cap on one reply (about 0.75 words per token).",
       min=60, max=1000, step=20, unit="tokens"),
    _s("history_turns", "model", "Conversation memory", "int", 12, "How many back-and-forths she keeps in mind per channel.",
       min=2, max=24, step=1, unit="turns"),
    _s("memory_enabled", "model", "Personal notes", "bool", True, "Reads and writes her per-person notes ([[REMEMBER]])."),

    _s("sleep_mode", "sleep", "Sleep mode", "bool", True, "Off = always awake and answering."),
    _s("awake_min_minutes", "sleep", "Stays awake at least", "float", 3, "After being woken.", min=0.5, max=60, step=0.5, unit="min"),
    _s("awake_max_minutes", "sleep", "Stays awake at most", "float", 10, "After being woken.", min=0.5, max=120, step=0.5, unit="min"),
    _s("wake_sleepy", "sleep", "Sleepy when woken", "bool", True,
       "She opens with a short grumpy/sleepy bit (-_- zzz) when someone wakes her. Off = she just answers."),
    _s("wake_sleepy_chance", "sleep", "How often she's sleepy", "int", 100, "Of the times she's woken up.",
       min=0, max=100, step=5, unit="%"),
    _s("friends_can_wake", "sleep", "Friends can wake her", "bool", True, "Off = only you can wake her."),
    _s("chimes_enabled", "sleep", "Wakes on her own", "bool", True, "She sometimes peeks at the chat and says something."),
    _s("chime_min_hours", "sleep", "Check-in at least every", "float", 2, "", min=0.25, max=24, step=0.25, unit="h"),
    _s("chime_max_hours", "sleep", "Check-in at most every", "float", 5, "", min=0.25, max=48, step=0.25, unit="h"),
    _s("chime_wait_seconds", "sleep", "Waits for an answer", "int", 60, "Back to sleep if nobody replies to a check-in.",
       min=10, max=900, step=10, unit="s"),
    _s("quiet_hours_enabled", "sleep", "Quiet hours", "bool", False, "No unprompted check-ins during these hours (UK time)."),
    _s("quiet_from_hour", "sleep", "Quiet from", "int", 0, "", min=0, max=23, step=1, unit="o'clock"),
    _s("quiet_to_hour", "sleep", "Quiet until", "int", 8, "", min=0, max=23, step=1, unit="o'clock"),

    _s("gifs_enabled", "gifs", "Post gifs", "bool", True, "Master switch."),
    _s("gif_chance", "gifs", "Chance she posts the gif she picked", "int", 100, "When she picks a gif herself, the odds it actually goes out.",
       min=0, max=100, step=5, unit="%"),
    _s("wake_gif_chance", "gifs", "Chance of a waking-up gif", "int", 30, "When someone wakes her.", min=0, max=100, step=5, unit="%"),
    _s("gif_only", "gifs", "Gif mode (gifs only)", "bool", False,
       "Every reply is just a gif, no words (needs links in the GIFs tab). Ignores the cooldown. Great for a laugh."),
    _s("gif_reply_chance", "gifs", "Replies that come with a gif", "int", 0,
       "Odds a reply includes a gif even if she wouldn't have picked one. 0 = only when she feels like it.",
       min=0, max=100, step=5, unit="%"),
    _s("gif_only_chance", "gifs", "Gif replies with no words", "int", 0,
       "Of the replies that get a gif, how many are the gif alone.", min=0, max=100, step=5, unit="%"),
    _s("gif_cooldown_seconds", "gifs", "Minimum gap between gifs", "int", 0, "Per channel, except when you talk to her or gif mode is on. 0 = no limit.",
       min=0, max=3600, step=15, unit="s"),
    _s("gif_captions", "gifs", "Looks at her gifs", "bool", True,
       "While she sleeps she looks at one gif a minute and notes what's in it, once per link. Then she knows what she sent."),

    _s("debounce_seconds", "timing", "Waits for you to finish", "float", 6, "Quiet time before she answers a burst of messages.",
       min=1, max=30, step=0.5, unit="s"),
    _s("max_wait_seconds", "timing", "Longest she will wait", "int", 60, "", min=10, max=180, step=5, unit="s"),
    _s("stale_chatter_seconds", "timing", "Skip old chatter after", "int", 60, "Chat that isn't aimed at her and waited longer than this "
       "while she was busy is left on read. Pings, her name and questions always get an answer.", min=10, max=600, step=10, unit="s"),
    _s("typing_min_seconds", "timing", "Types for at least", "float", 5, "Her replies never show up faster than this, and longer ones take "
       "longer, so it feels like she's typing. Time spent thinking counts. 0 = as fast as she can.", min=0, max=12, step=0.5, unit="s"),
    _s("other_cooldown_seconds", "timing", "Gap between replies to one person", "int", 6, "Anti-spam for everyone except you.",
       min=0, max=120, step=1, unit="s"),
    _s("chatter_reply_chance", "replies", "Notices friends' chatter", "int", 100,
       "While awake, how much of friends' chat she even looks at. The rest she doesn't see at all.",
       min=0, max=100, step=5, unit="%"),
    _s("away_servers", "replies", "In other servers she answers", "choice", "mentions",
       "mentions = only when someone pings her, replies to her or says her name (no chatter, no follow-ups). "
       "chatter = like in your server. Her daily posts (reminders, morning, check-ins) always stay in your main channel.",
       choices=["mentions", "chatter"]),
    _s("stay_out", "replies", "Stays out of other people's chats", "bool", True,
       "Something said to someone else (a ping, a reply to them, their name) gets no words from her, at most a reaction. A bare \"ty\" or "
       "\"lol\" after her answer ends it there. Her name or a ping always gets an answer."),
    # The four mix_* shares are one "pie" (LatoDash shows them as a single control that always adds up to 100).
    # The bot scales them to 100 if they don't add up; shares she can't do right now (gifs or reactions off) go to reply.
    _s("mix_ignore", "replies", "Leaves it on read", "int", 0, "No reply at all.", min=0, max=100, step=5, unit="%"),
    _s("mix_react", "replies", "Just reacts", "int", 0, "An emoji reaction, no words.", min=0, max=100, step=5, unit="%"),
    _s("mix_gif", "replies", "Just a gif", "int", 0, "A reaction gif, no words.", min=0, max=100, step=5, unit="%"),
    _s("mix_reply", "replies", "Replies", "int", 100, "A normal reply (she can still decide to skip).",
       min=0, max=100, step=5, unit="%"),

    _s("vision_enabled", "features", "Looks at pictures", "bool", True, "Images and gif frames sent to her."),
    _s("server_powers", "features", "Server actions", "bool", True,
       "Reactions, VC, pins, timeouts and the other action tags. Off = she can only talk."),

    _s("sass", "mood", "Sass", "int", 5, "5 = as written in her persona.", min=0, max=10, step=1),
    _s("stubborn", "mood", "Stubbornness", "int", 5,
       "How often she refuses or won't play along when asked to do something. 5 = as written in her persona; "
       "higher = she pushes back, bargains or says no more often. She still helps with anything important.",
       min=0, max=10, step=1),
    _s("meanness", "mood", "Meanness", "int", 5,
       "How much bite her teasing has. 5 = as written in her persona; higher = blunter, colder roasts with no 'jk'. "
       "Never about real insecurities, and she drops it when someone is genuinely struggling.", min=0, max=10, step=1),
    _s("emoticons", "mood", "Text emoticons", "int", 3,
       "How often she keeps a text emoticon (^^, -_-, :P, xD...). 0 = never, 10 = as many as she writes. "
       "Filler ones like ^^ are cut more, expressive ones like xD or -_- kept more. At most one per message, never the same one "
       "twice within 4 messages. Enforced in code, not just asked.",
       min=0, max=10, step=1),
    _s("emoji", "mood", "Emoji", "int", 2,
       "How often she keeps a unicode emoji in her text (\U0001F602, \U0001F480, \U0001F644...). 0 = never: the first one she "
       "wrote becomes a reaction on your message instead. 10 = as many as she writes. At most one per message, never the "
       "same one twice within 4 messages. Server emotes and reactions aren't affected. Enforced in code: she copies her "
       "own past emoji from the chat history whatever the prompt says.",
       min=0, max=10, step=1),
    _s("swearing", "mood", "Swearing", "choice", "rare", "", choices=["off", "rare", "more"]),
]


# ---------------------------------------------------------------- module settings
# Each feature module may have modules/<name>/settings.py with:
#   GROUP = {"id": "...", "label": "...", "help": "..."}     (optional: its own card in the dashboard)
#   SETTINGS = [{"key": ..., "label": ..., "kind": ..., "default": ..., "help": ..., "group": ...}, ...]
# Settings without a "group" go in the module's GROUP; master switches (mod_<name>) use group "modules".
# Stdlib only, plain data: they're loaded here by whatever python runs lato-config.
MODULES_GROUP = ("modules", "Modules", "Whole features on or off. Each one is described in MODULES.md.")


def _load_module_settings():
    import importlib.util
    from pathlib import Path
    base = Path(__file__).resolve().parent / "modules"
    groups, specs = [], []
    if not base.is_dir():
        return groups, specs
    for f in sorted(base.glob("*/settings.py")):
        name = f.parent.name
        try:
            spec = importlib.util.spec_from_file_location(f"_lato_settings_{name}", f)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            g = getattr(m, "GROUP", None)
            if g:
                groups.append((g["id"], g["label"], g.get("help", "")))
            for s in getattr(m, "SETTINGS", []):
                d = dict(s)
                d.setdefault("group", g["id"] if g else MODULES_GROUP[0])
                d.setdefault("help", "")
                d["module"] = name
                specs.append(d)
        except Exception as e:   # a broken module must never break lato-config or the bot
            print(f"warning: ignoring {f}: {e}", file=sys.stderr)
    specs.sort(key=lambda d: d["group"] != MODULES_GROUP[0])   # all on/off switches together, then each module's card
    return groups, specs


_mg, _ms = _load_module_settings()
if _ms:
    GROUPS.append(MODULES_GROUP)
    GROUPS.extend(g for g in _mg if g[0] not in {x[0] for x in GROUPS})
    SCHEMA.extend(s for s in _ms if s["key"] not in {x["key"] for x in SCHEMA})

BY_KEY = {s["key"]: s for s in SCHEMA}
DEFAULTS = {s["key"]: s["default"] for s in SCHEMA}
_TRUE = {"on", "true", "1", "yes", "y"}
_FALSE = {"off", "false", "0", "no", "n"}


class SettingError(ValueError):
    pass


def _snap(v, spec):
    lo, hi = spec["min"], spec["max"]
    v = min(max(v, lo), hi)
    if spec["kind"] == "float":
        step = spec.get("step") or 0
        if step:
            v = round(round(v / step) * step, 6)
        return min(max(v, lo), hi)
    return int(round(v))


def coerce(key, value, strict=False):
    """Return a clean value for key. strict=True raises SettingError instead of falling back to the default."""
    spec = BY_KEY.get(key)
    if spec is None:
        raise SettingError(f"unknown setting: {key}")
    kind = spec["kind"]
    try:
        if kind == "bool":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().lower() in _TRUE | _FALSE:
                return value.strip().lower() in _TRUE
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value in (0, 1):
                return bool(value)
            raise ValueError("expected on/off")
        if kind in ("int", "float"):
            if isinstance(value, bool):
                raise ValueError("expected a number")
            num = float(value)
            if num != num or num in (float("inf"), float("-inf")):
                raise ValueError("expected a finite number")
            if strict and not (spec["min"] <= num <= spec["max"]):
                raise ValueError(f"must be between {spec['min']} and {spec['max']}")
            return _snap(num, spec)
        if kind == "choice":
            v = str(value).strip().lower()
            if v not in spec["choices"]:
                raise ValueError("must be one of " + ", ".join(spec["choices"]))
            return v
    except (TypeError, ValueError) as e:
        if strict:
            raise SettingError(f"{key}: {e}") from None
        return spec["default"]
    raise SettingError(f"{key}: bad schema")  # pragma: no cover


def clean(raw) -> dict:
    """Full, valid settings dict from whatever was in the file."""
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        for k in DEFAULTS:
            if k in raw:
                out[k] = coerce(k, raw[k])
    return out


def _read_raw(path):
    with open(path, "rb") as f:
        fcntl.flock(f, fcntl.LOCK_SH)
        try:
            data = f.read()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    obj = json.loads(data.decode("utf-8") or "{}")
    if not isinstance(obj, dict):
        raise ValueError("settings file is not an object")
    return obj


def read_raw(path=None) -> dict:
    """Raw dict from disk (unknown keys kept); {} when the file is missing. Raises if it is corrupt."""
    path = path or os.environ.get("SETTINGS_PATH", DEFAULT_PATH)
    try:
        return _read_raw(path)
    except FileNotFoundError:
        return {}


def write_patch(patch: dict, path=None) -> dict:
    """Validate patch (strictly), merge it into the file in place under an exclusive lock, return the clean values."""
    path = path or os.environ.get("SETTINGS_PATH", DEFAULT_PATH)
    checked = {k: coerce(k, v, strict=True) for k, v in patch.items()}
    # O_BINARY (Windows only, 0 elsewhere): text mode would turn \n into \r\n and the truncate below would cut the JSON
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o664)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        raw = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            raw += chunk
        try:
            cur = json.loads(raw.decode("utf-8")) if raw.strip() else {}
            if not isinstance(cur, dict):
                cur = {}
        except ValueError:
            cur = {}  # corrupt file: start again from defaults rather than refusing to save
        cur.update(checked)
        data = (json.dumps(cur, indent=1, sort_keys=True) + "\n").encode("utf-8")
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, data)
        os.ftruncate(fd, len(data))
        os.fsync(fd)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    return clean(cur)


class Live:
    """What the gateway uses: S("key") is cheap, re-reads the file at most every `ttl` seconds."""

    def __init__(self, path=None, ttl=2.0):
        self.path = path or os.environ.get("SETTINGS_PATH", DEFAULT_PATH)
        self.ttl = ttl
        self._vals = dict(DEFAULTS)
        self._at = -1e9

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now - self._at < self.ttl:
            return
        self._at = now
        for attempt in range(2):
            try:
                self._vals = clean(_read_raw(self.path))
                return
            except FileNotFoundError:
                self._vals = dict(DEFAULTS)
                return
            except (OSError, ValueError):
                if attempt == 0:
                    time.sleep(0.05)   # probably caught a write half way: look again once, else keep the last good values

    def get(self, key):
        self.refresh()
        return self._vals[key]

    __call__ = get

    def set(self, key, value):
        write_patch({key: value}, self.path)
        self.refresh(force=True)

    def all(self):
        self.refresh()
        return dict(self._vals)


# ---------------------------------------------------------------- CLI
def _fmt(spec, v):
    if spec["kind"] == "bool":
        return "ON" if v else "off"
    return f"{v}{(' ' + spec['unit']) if spec.get('unit') else ''}"


def _show(values):
    gname = {g[0]: g[1] for g in GROUPS}
    last = None
    for s in SCHEMA:
        if s["group"] != last:
            last = s["group"]
            print(f"\n[{gname[last]}]")
        print(f"  {s['key']:<24} {_fmt(s, values[s['key']])}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "show"
    path = os.environ.get("SETTINGS_PATH", DEFAULT_PATH)
    try:
        raw = read_raw(path)
    except (OSError, ValueError) as e:
        print(f"warning: can't read {path} ({e}); showing defaults", file=sys.stderr)
        raw = {}
    values = clean(raw)
    if cmd == "show":
        # keep the two summary lines the old tool printed first
        print("thinking:", "ON" if values["thinking"] else "off")
        _show(values)
    elif cmd == "json":
        print(json.dumps({"version": VERSION, "values": values, "defaults": DEFAULTS,
                          "groups": [{"id": g[0], "label": g[1], "help": g[2]} for g in GROUPS], "schema": SCHEMA}))
    elif cmd == "get":
        if len(argv) < 3 or argv[2] not in BY_KEY:
            sys.exit("usage: get KEY")
        print(json.dumps(values[argv[2]]))
    elif cmd == "set":
        if len(argv) < 4:
            sys.exit("usage: set KEY VALUE")
        key, val = argv[2], argv[3]
        if key not in BY_KEY:
            sys.exit(f"unknown setting: {key}")
        if val == "toggle":
            if BY_KEY[key]["kind"] != "bool":
                sys.exit("toggle only works on on/off settings")
            val = not values[key]
        try:
            new = write_patch({key: val}, path)
        except SettingError as e:
            sys.exit(str(e))
        spec = BY_KEY[key]
        if key == "thinking":   # the dashboard parses these exact words
            print("thinking: " + ("[ON]  (slower: about 30-90 s per reply)" if new[key] else "[OFF]"))
        else:
            print(f"{key}: {_fmt(spec, new[key])}")
    elif cmd == "apply":
        try:
            patch = json.loads(sys.stdin.read(65536) or "{}")
            if not isinstance(patch, dict):
                raise ValueError("expected a JSON object")
            new = write_patch(patch, path)
        except (ValueError, SettingError) as e:
            sys.exit(f"rejected: {e}")
        print(json.dumps({"values": new}))
    elif cmd == "reset":
        keys = argv[2:] or list(DEFAULTS)
        bad = [k for k in keys if k not in BY_KEY]
        if bad:
            sys.exit("unknown setting: " + ", ".join(bad))
        new = write_patch({k: DEFAULTS[k] for k in keys}, path)
        print(json.dumps({"values": new}))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
