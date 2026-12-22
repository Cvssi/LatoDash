"""Which program is on the owner's stream, as a hint for the picture model (latodash/eyes.py), and which episode. Windows only.

The page passes on what the browser calls the shared thing. Chrome and Edge say "window:<handle>:0", so the program is known;
for a whole screen it's the window in front. Never a fact: a launcher, an overlay or a chat window may be in front, so the model
is told "probably" and the picture wins. The name stays on this PC and is never logged.

An episode's name goes to her: watching() reads it from the window's title, or from the file that a player has open in the
folder for shows ([eyes] shows). Windows' own player doesn't put the file in its title, so the folder is the surer way."""
from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path, PureWindowsPath

from . import titles

SHARED = re.compile(r"window:(\d{1,19}):")
# what's in these isn't named by their title: a browser shows anything, the rest is never the game
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "zen"}
PLAYERS = {"vlc", "mpv", "mpvnet", "mpc-hc", "mpc-hc64", "mpc-be", "mpc-be64", "potplayer", "potplayermini", "potplayermini64", "kodi",
           "plex", "plexhtpc", "stremio", "stremio-shell-ng", "wmplayer",
           "microsoft.media.player", "video.ui", "smplayer", "jellyfinmediaplayer"}
STORE_PLAYERS = {"media player", "movies & tv", "films & tv"}      # Windows' own: they run inside "applicationframehost"
NOT_A_GAME = BROWSERS | PLAYERS | {"discord", "explorer", "searchhost", "lockapp",
              "applicationframehost", "shellexperiencehost", "startmenuexperiencehost", "steam", "steamwebhelper", "epicgameslauncher",
              "obs64", "windowsterminal", "cmd", "powershell", "code", "python", "pythonw", "taskmgr", "spotify"}


def program(label: str = "") -> tuple[str, str]:
    """(program, window title) of the shared window, or of the one in front. ("", "") = can't tell."""
    if sys.platform != "win32":
        return "", ""
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.GetForegroundWindow.restype = kernel.OpenProcess.restype = ctypes.c_void_p
    shared = SHARED.match(label)
    if shared:
        window = ctypes.c_void_p(int(shared[1]))
    elif label.startswith("window:"):
        return "", ""
    else:
        window = ctypes.c_void_p(user.GetForegroundWindow())
    pid, title, path = ctypes.c_ulong(), ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(1024)
    user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    if not pid.value:                            # closed meanwhile
        return "", ""
    user.GetWindowTextW(window, title, 256)
    process = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid.value))      # PROCESS_QUERY_LIMITED_INFORMATION
    if process:
        size = ctypes.c_ulong(1024)
        kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        kernel.CloseHandle(process)
    return PureWindowsPath(path.value).stem, title.value


def game(label: str = "") -> str:
    """The name to pass on, "" if there's nothing useful."""
    exe, title = program(label)
    if not exe or exe.lower() in NOT_A_GAME:
        return ""
    return " ".join(title.split())[:60] or exe[:60]


def in_use(path: Path) -> bool:
    """Another program has it open. Asks for the file without sharing it, which Windows refuses then; nothing is changed."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)      # GENERIC_READ, share nothing, OPEN_EXISTING
    if handle in (None, ctypes.c_void_p(-1).value):
        return ctypes.get_last_error() == 32     # ERROR_SHARING_VIOLATION
    kernel.CloseHandle(ctypes.c_void_p(handle))
    return False


def open_show(folder: Path) -> titles.Title | None:
    """The one video in the folder for shows that's open right now. Two open: can't tell."""
    if sys.platform != "win32" or not folder.is_dir():
        return None
    try:
        files = [p for p in folder.rglob("*") if p.suffix.lower() in titles.VIDEO][:2000]
        playing = [p for p in files if in_use(p)]
    except OSError:
        return None
    return titles.from_file(playing[0].name) if len(playing) == 1 else None


def watching(label: str, folder: Path) -> titles.Title | None:
    """The show or film on the shared window (or the one in front), None = it isn't one."""
    exe, title = program(label)
    exe = exe.lower()
    player = exe in PLAYERS or (exe == "applicationframehost" and title.strip().lower() in STORE_PLAYERS)
    if player:
        found = titles.from_player(title)
        return found if found.name and found.episode is not None else open_show(folder) or found
    found = titles.from_browser(title) if exe in BROWSERS else None
    if found is None and exe in NOT_A_GAME and not label.startswith("window:"):
        return open_show(folder)                 # the whole screen, and the owner is typing in Discord while it plays
    return found
