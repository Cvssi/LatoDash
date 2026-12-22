"""Which episode is on, from names of files and windows (latodash/titles.py, window.watching)."""
import sys
from pathlib import Path

import pytest

from latodash import titles, window
from latodash.titles import Title


@pytest.mark.parametrize("name, season, episode, file", [
    ("KONOSUBA -God's blessing on this wonderful world! 3", None, 7, "KONOSUBA -God's blessing on this wonderful world! 3 - Episode 7.mp4"),
    ("Sousou no Frieren", None, 7, "[SubsPlease] Sousou no Frieren - 07 (1080p) [ABCD1234].mkv"),
    ("Some Show", 2, 5, "Some.Show.S02E05.1080p.WEB-DL.x264-GRP.mkv"),
    ("Mob Psycho 100", None, 3, "Mob Psycho 100 - 03.mkv"),
    ("Mob Psycho 100", None, None, "Mob Psycho 100.mkv"),
    ("Breaking Bad", 1, 2, "Breaking Bad - 1x02 - Cat's in the Bag.mkv"),
    ("Oshi no Ko", 2, 3, "[Group] Oshi no Ko 2nd Season - 03v2 [1080p].mkv"),
    ("Frieren", None, 7, "Frieren 07.mkv"),
    ("Your Name", None, None, "Your Name (2016) [1080p].mkv"),
    ("葬送のフリーレン", None, 7, "葬送のフリーレン 第7話.mkv"),
])
def test_files(name, season, episode, file):
    assert titles.from_file(file) == Title(name, season, episode, True)


def test_a_player_without_a_useful_title():
    assert titles.from_player("KonoSuba S03E07.mkv - VLC media player") == Title("KonoSuba", 3, 7, True)
    for title in ("Encoded by Someone - VLC media player", "Media Player", ""):
        assert titles.from_player(title) == Title()


@pytest.mark.parametrize("title, found", [
    ("Watch Frieren: Beyond Journey's End Episode 7 English Sub - Crunchyroll - Google Chrome", Title("Frieren: Beyond Journey's End", None, 7)),
    ("KonoSuba Season 3 Episode 8 - AnimeSite - Google Chrome", Title("KonoSuba", 3, 8)),
    ("Netflix - Google Chrome", Title()),
    ("E7 - Fairy Tale | Watch on Crunchyroll and 3 more pages - Personal - Microsoft\u200b Edge", Title()),
    ("Frieren episode 7 discussion : anime - Google Chrome", None),
    ("Frieren Episode 7 Reaction - YouTube - Google Chrome", None),
    ("Inbox (4) - Mozilla Firefox", None),
    ("show lato - Google Chrome", None),
])
def test_browsers(title, found):
    assert titles.from_browser(title) == found


def test_which_window_counts(monkeypatch, tmp_path):
    opened = Title("KonoSuba", None, 7, True)
    monkeypatch.setattr(window, "open_show", lambda folder: opened)
    for exe, title, label, found in (
            ("vlc", "Frieren - 07.mkv - VLC media player", "window:5:0", Title("Frieren", None, 7, True)),
            ("vlc", "Encoded by Someone - VLC media player", "window:5:0", opened),
            ("ApplicationFrameHost", "Media Player", "window:5:0", opened),
            ("ApplicationFrameHost", "Calculator", "window:5:0", None),
            ("chrome", "Inbox - Google Chrome", "window:5:0", None),
            ("chrome", "Inbox - Google Chrome", "screen:0:0", opened),        # it plays on, the owner does something else
            ("hollow_knight", "Hollow Knight", "screen:0:0", None)):          # paused behind a game
        monkeypatch.setattr(window, "program", lambda _, p=(exe, title): p)
        assert window.watching(label, tmp_path) == found, (exe, title, label)
    monkeypatch.setattr(window, "program", lambda _: ("vlc", "Frieren - 07.mkv - VLC media player"))
    assert window.game("window:5:0") == ""


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows which file is open")
def test_the_open_file_in_the_shows_folder(tmp_path):
    (tmp_path / "sub").mkdir()
    files = [tmp_path / "Frieren - 07.mkv", tmp_path / "sub" / "Frieren - 08.mkv", tmp_path / "notes.txt"]
    for f in files:
        f.write_bytes(b"x")
    assert window.open_show(tmp_path) is None
    with files[1].open("rb"):
        assert window.open_show(tmp_path) == Title("Frieren", None, 8, True)
        with files[0].open("rb"):
            assert window.open_show(tmp_path) is None            # two: can't tell
    assert [f.read_bytes() for f in files] == [b"x"] * 3
    assert window.open_show(Path("Z:/not there")) is None
