"""Which episode is it, from the name of a file or a window (latodash/window.py): "KonoSuba S03E07.mkv - VLC media player".

A browser shows anything, so its title only counts with an episode number in it, and never on a site that's about shows
instead of playing them. A known site or player without a readable title still says that something is on."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

VIDEO = (".mkv", ".mp4", ".avi", ".webm", ".m4v", ".mov", ".ts", ".wmv", ".ogm")
# " - VLC media player" and the like at the end of a window's title
ENDS = re.compile(r"\s+[-–—|]\s+(vlc media player|mpv|mpc-[hb][ce].*|media player classic.*|potplayer|media player|(?:movies|films) & tv|"
                  r"kodi|plex|stremio|google chrome|mozilla firefox(?: private browsing)?|"
                  r"(?:personal|work|profile \d+)?\s*[-–—]?\s*microsoft\W*edge|brave|opera|vivaldi|zen browser)$", re.I)
NOT_A_SHOW = re.compile(r"\b(youtube|twitch|reddit|google|wiki(pedia)?|fandom|myanimelist|anilist|imdb|tvmaze|discord|letterboxd|"
                        r"rotten tomatoes|search|review|reaction|explained|discussion|news|amazon\.\w+|show lato|latodash)\b", re.I)
SITES = re.compile(r"\s*[-–—|]?\s*\b(netflix|crunchyroll|disney\+|disney plus|prime video|hulu|hidive|plex|jellyfin|bbc iplayer|max|"
                   r"paramount\+|apple tv\+?)"
                   r"(?=\W*$)", re.I)
EPISODE = [re.compile(p, re.I) for p in (
    r"\bs(?P<s>\d{1,2})[ ._-]?ep?(?P<e>\d{1,4})\b",
    r"\b(?P<s>\d{1,2})x(?P<e>\d{2,3})\b",
    r"\bseason[ ._-]*(?P<s>\d{1,2})\W+(?:episode|ep)\W*(?P<e>\d{1,4})\b",
    r"\b(?:episode|ep|folge|odcinek)[ ._-]*(?P<e>\d{1,4})\b",
    r"第\s*(?P<e>\d{1,4})\s*[話话集]")]
FILE_EPISODE = re.compile(r"(?:\s-\s|\s#|\bE)(?P<e>\d{1,4})(?:v\d)?(?=\s*(?:$|[-\[(]))|\s(?P<e0>0\d)$")       # "Frieren - 07 [1080p]"
SEASON = re.compile(r"\b(?:season[ ._-]*(\d{1,2})|(\d{1,2})(?:st|nd|rd|th)[ ._-]+season|s(\d{1,2}))\b", re.I)
JUNK = re.compile(r"\b(480p|720p|1080p|2160p|4k|x26[45]|h\.?26[45]|hevc|web[- ]?(dl|rip)|blu-?ray|bd(rip)?|hdtv|dual[- ]audio|multi|remux|"
                  r"proper|repack|uncensored)\b.*$", re.I)
WATCH_WORDS = re.compile(r"^\s*(watch(ing)?|stream)\b\s*[:|-]?\s*|"
                         r"\s*\b(english (sub(bed)?|dub(bed)?)|sub(bed)?|dub(bed)?|online|free|full)\b", re.I)


@dataclass(frozen=True)
class Title:
    """name "" = a show or a film is on, but its title doesn't say which."""
    name: str = ""
    season: int | None = None
    episode: int | None = None
    file: bool = False

    def data(self) -> dict[str, object]:
        return asdict(self)


def clean(text: str) -> str:
    text = re.sub(r"\[[^\]]*\]|\((?:19|20)\d\d\)|\([^)]*(?:\d{3,4}p|x26|sub|dub|bd|web)[^)]*\)|\{[^}]*\}", " ", text, flags=re.I)
    if " " not in text.strip():                  # Some.Show.Name
        text = re.sub(r"[._]+", " ", text)
    text = JUNK.sub("", text.replace("_", " "))
    return " ".join(text.split()).strip(" -–—|:,.•·")


def parse(text: str, file: bool) -> Title | None:
    """The name before the number. A file without a number is a film."""
    flat = re.sub(r"\[[^\]]*\]", " ", text)
    if file and " " not in flat.strip():
        flat = re.sub(r"[._]+", " ", flat)
    flat = flat.strip()
    found = next((m for p in EPISODE if (m := p.search(flat))), None) or (FILE_EPISODE.search(flat) if file else None)
    if found is None:
        name = clean(flat)
        return Title(name, file=True) if file and re.search(r"[^\W\d]{2}", name) else None
    parts = found.groupdict()
    season, episode = parts.get("s"), parts.get("e") or parts.get("e0")
    name = clean(flat[:found.start()])
    if not re.search(r"\w{2}", name):            # "Episode 7 - Frieren"
        name = clean(re.split(r"\s[-–—|]\s", flat[found.end():].strip(" -–—|:"))[0])
    if season is None and (m := SEASON.search(name)):
        season = next(g for g in m.groups() if g)
        name = clean(name[:m.start()] + " " + name[m.end():])
    return Title(name[:120], int(season) if season else None, int(episode or 0), file)


def from_file(name: str) -> Title | None:
    return parse(re.sub(r"\.\w{2,4}$", "", name), True)


def from_player(title: str) -> Title:
    """A media player's window. Its title may be the file, a title from inside the file, or just the player's own name."""
    text = ENDS.sub("", title)
    if text.lower().endswith(VIDEO):
        return from_file(text) or Title()
    return parse(text, False) or Title()


def from_browser(title: str) -> Title | None:
    """None = nothing says that this is a show."""
    text = re.sub(r"^\(\d+\)\s*", "", ENDS.sub("", re.sub(r"\s+and \d+ more pages?", "", title)))
    if NOT_A_SHOW.search(text):
        return None
    site = SITES.search(text)
    found = parse(WATCH_WORDS.sub(" ", SITES.sub("", text)), False)
    return found or (Title() if site else None)
