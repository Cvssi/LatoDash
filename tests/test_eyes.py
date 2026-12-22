"""Her eyes on this PC (latodash/eyes.py): the connection over a real socket, the picture model faked."""
import asyncio
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from latodash import eyes as eyes_module
from latodash import window
from latodash.app import create_app
from latodash.config import AppConfig, EyesConfig, SSHConfig
from latodash.demo import demo_runtime
from latodash.eyes import Eyes, EyesError, Reader, find_server
from latodash.titles import Title


@pytest.fixture(autouse=True)
def nothing_on_screen(monkeypatch):
    """Not what happens to be open on the PC that runs the tests."""
    monkeypatch.setattr(window, "watching", lambda shared, folder: None)


class FakeReader:
    def __init__(self, problem="", fails=False):
        self.text = "a cat, big word: ŁATO"
        self.problem, self.fails, self.seen, self.unloaded, self.closed = problem, fails, [], 0, False

    async def check(self):
        return self.problem

    async def describe(self, picture, moments=1, game="", show=False):
        self.seen.append(picture)
        self.moments, self.game_hint, self.show_hint = moments, game, show
        if self.fails:
            raise EyesError("the picture model failed (ReadTimeout)")
        return self.text

    async def story(self, notes):
        return f"story of {notes}"

    def stop(self):
        self.unloaded += 1

    async def close(self):
        self.closed = True


class Bot:
    """The bot's end of the socket, on a local port: asks for `asks` in turn and keeps the answers."""

    def __init__(self, asks, wants=True):
        self.told, self.wants, self.show = [], wants, False
        self.asks, self.answers, self.hello, self.done = asks, [], None, asyncio.Event()

    async def serve(self, reader, writer):
        self.hello = json.loads(await reader.readline())
        for n, (job, data) in enumerate(self.asks, 1):
            writer.write(json.dumps({"id": n, "job": job, "moments": 4, "note": "Osu!", "size": len(data)}).encode() + b"\n" + data)
            head = json.loads(await reader.readline())
            self.answers.append((head["id"], head["ok"], (await reader.readexactly(head["size"])).decode()))
        self.done.set()
        while line := await reader.readline():   # until the PC hangs up
            head = json.loads(line)
            self.told.append((head["tell"], (await reader.readexactly(head["size"])).decode()))
            if self.wants is not None:
                writer.write(json.dumps({"told": self.wants, "note": "Minecraft", "show": self.show, "size": 0}).encode() + b"\n")
        writer.close()

    async def link(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]

        async def open_unix_connection(path, encoding):
            assert path.endswith("/mod/link/door.sock") and encoding is None
            return await asyncio.open_connection("127.0.0.1", port)

        async def wait_connected():
            return SimpleNamespace(open_unix_connection=open_unix_connection)
        return SimpleNamespace(wait_connected=wait_connected)


def play(tmp_path, asks, reader, switch_off=True):
    async def go():
        bot = Bot(asks)
        eyes = Eyes(await bot.link(), EyesConfig(), tmp_path / "eyes.json", reader)
        task = asyncio.create_task(eyes.run())
        await asyncio.sleep(0.05)
        assert bot.hello is None                 # off until the owner switches it on
        await eyes.switch(True)
        await asyncio.wait_for(bot.done.wait(), 5)
        status = eyes.status()
        await eyes.switch(False)
        await asyncio.sleep(0.05)
        off = eyes.status()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bot.server.close()
        return bot, status, off
    return asyncio.run(go())


def test_she_asks_and_gets_a_line_of_text(tmp_path):
    big, reader = b"\n\xff\x00" * 100_000, FakeReader()         # a real picture's size, with newlines in it
    bot, status, off = play(tmp_path, [("describe", big), ("describe", b"x"), ("story", "- a Łato".encode())], reader)
    assert bot.hello["jobs"] == ["describe", "story", "worth", "game", "scene"]
    assert bot.answers == [(1, True, "a cat, big word: ŁATO"), (2, True, "a cat, big word: ŁATO"), (3, True, "story of - a Łato")]
    assert reader.seen == [big, b"x"] and (reader.moments, reader.game_hint) == (4, "Osu!")
    assert status["state"] == "ready" and status["pictures"] == 2
    assert off["state"] == "off" and reader.unloaded == 1 and reader.closed
    assert json.loads((tmp_path / "eyes.json").read_text()) == {"on": False}


def test_a_failed_picture_or_an_unknown_job_keeps_the_connection(tmp_path):
    bot, status, _ = play(tmp_path, [("describe", b"x"), ("format_c", b"")], FakeReader(fails=True))
    assert [a[1] for a in bot.answers] == [False, False]
    assert status["pictures"] == 0 and "failed" in status["problem"]


def test_the_choice_is_remembered_and_a_missing_model_is_said(tmp_path):
    async def go():
        eyes = Eyes(None, EyesConfig(), tmp_path / "eyes.json", FakeReader(problem="the picture model isn't on this PC yet"))
        await eyes.switch(True)
        task = asyncio.create_task(eyes.run())
        await asyncio.sleep(0.05)
        status = eyes.status()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return status
    status = asyncio.run(go())
    assert status["state"] == "problem" and "isn't on this PC" in status["problem"]
    assert Eyes(None, EyesConfig(), tmp_path / "eyes.json", FakeReader()).on is True


def show(tmp_path, steps, wants=True, reader=None):
    """The page's side, with her connected: `steps` gets the Eyes, the Bot is returned."""
    async def go():
        bot = Bot([], wants)
        eyes = Eyes(await bot.link(), EyesConfig(), tmp_path / "eyes.json", reader or FakeReader())
        await eyes.switch(True)
        task = asyncio.create_task(eyes.run())
        await asyncio.wait_for(bot.done.wait(), 5)
        result = await steps(eyes)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        bot.server.close()
        return bot, result
    return asyncio.run(go())


def test_owners_own_screen_goes_to_her_as_text_only(tmp_path):
    async def steps(eyes):
        return await eyes.look(b"jpeg"), await eyes.stopped()
    bot, (seen, stopped) = show(tmp_path, steps)
    assert seen == {"text": "a cat, big word: ŁATO", "heard": True, "show": False} and stopped is True
    assert bot.told == [("ready", "?"), ("picture", "a cat, big word: ŁATO"), ("state", "stopped")]


def test_the_page_hears_when_she_isnt_watching_or_isnt_there(tmp_path, monkeypatch):
    monkeypatch.setattr(eyes_module, "HEARD_S", 0.05)

    async def look(eyes):
        return (await eyes.look(b"jpeg"))["heard"]
    assert show(tmp_path, look, wants=False)[1] is False
    assert show(tmp_path, look, wants=None)[1] is None          # connected, but no answer

    async def alone():
        eyes = Eyes(None, EyesConfig(), tmp_path / "eyes.json", FakeReader())
        await eyes.switch(True)
        result = await eyes.look(b"jpeg")
        await eyes.switch(False)
        with pytest.raises(EyesError, match="off"):
            await eyes.look(b"jpeg")
        return result, eyes.reader.seen
    result, seen = asyncio.run(alone())
    assert result["heard"] is None and seen == [b"jpeg"]         # switched off: not even looked at


def test_two_things_told_at_once_keep_their_own_answers(tmp_path):
    async def steps(eyes):
        return await asyncio.gather(eyes.tell("ready", "?"), eyes.tell("state", "stopped"))
    start = time.monotonic()
    assert show(tmp_path, steps)[1] == [True, True] and time.monotonic() - start < 2


def test_nobody_watching_leaves_the_card_alone(tmp_path):
    async def steps(eyes):
        first, second = await eyes.look(b"1"), await eyes.look(b"2")
        await eyes.stopped()
        await eyes.look(b"3")                    # a new share: one look again
        return first["text"], second, eyes.reader.seen
    first, second, seen = show(tmp_path, steps, wants=False)[1]
    assert first and second == {"text": "", "heard": False} and seen == [b"1", b"3"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_model_goes_when_latodash_is_killed():
    code = ("import subprocess, sys, time; from latodash.eyes import end_with_us; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "print(p.pid if end_with_us(p) else 0, flush=True); time.sleep(60)")
    dash = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, cwd=Path(__file__).parents[1])
    pid = int(dash.stdout.readline())
    assert pid
    dash.kill()
    dash.wait()
    for _ in range(50):
        if str(pid) not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout:
            return
        time.sleep(0.1)
    pytest.fail("still running")


def test_a_picture_that_was_being_read_when_the_page_stopped_is_dropped(tmp_path):
    class Slow(FakeReader):
        async def describe(self, picture, moments=1, game="", show=False):
            await asyncio.sleep(0.05)
            return "too late"

    async def steps(eyes):
        late = asyncio.create_task(eyes.look(b"jpeg"))
        await asyncio.sleep(0.01)
        await eyes.stopped()
        return await late
    bot, result = show(tmp_path, steps, reader=Slow())
    assert result["heard"] is False and bot.told == [("ready", "?"), ("state", "stopped")]


def test_the_game_that_is_on_goes_along_with_the_picture(tmp_path, monkeypatch):
    running = ["Hollow Knight"]
    monkeypatch.setattr(window, "game", lambda shared: running[0] if shared == "window:5:0" else "")

    async def steps(eyes):
        await eyes.look(b"jpeg", moments=4, shared="window:5:0")
        both = eyes.reader.moments, eyes.reader.game_hint
        running[0] = "Minecraft"
        await eyes.look(b"jpeg", shared="window:5:0")
        return both, eyes.reader.game_hint
    # "Minecraft" is what the bot said with its "told"; the other one is running here
    assert show(tmp_path, steps)[1] == ((4, "Minecraft or Hollow Knight"), "Minecraft")


def test_which_program_is_shared(monkeypatch):
    for seen, name in ((("javaw", "Minecraft 1.21  - Singleplayer"), "Minecraft 1.21 - Singleplayer"), (("chrome", "my bank"), ""),
                       (("Discord", "#general"), ""), (("osu!", ""), "osu!"), (("", "x"), "")):
        monkeypatch.setattr(window, "program", lambda label, seen=seen: seen)
        assert window.game("window:5:0") == name


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_asking_windows_for_the_program_never_breaks():
    assert window.program("window:999999999999:0") == ("", "") == window.program("window:what")
    assert len(window.program("screen:0:0")) == 2 and len(window.program("window:18446744073709551616000:0")) == 2


def test_pictures_are_only_saved_when_owner_ticked_the_box(tmp_path, monkeypatch):
    folder = tmp_path / "stream-pictures"

    async def without(eyes):
        await eyes.look(b"jpeg")
    show(tmp_path, without)
    assert not folder.exists()

    async def ticked(eyes):
        await eyes.look(b"jpeg", keep=True)
    show(tmp_path, ticked)
    (picture,), (text,) = folder.glob("*.jpg"), folder.glob("*.txt")
    assert picture.read_bytes() == b"jpeg" and "ŁATO" in text.read_text(encoding="utf-8") and picture.stem == text.stem
    monkeypatch.setattr("latodash.eyes.KEEP_MAX", 1)
    picture.rename(folder / "older.jpg")
    show(tmp_path, ticked)
    assert [p.name for p in folder.glob("*.jpg")] == ["older.jpg"]


def test_the_page_says_whether_to_save(monkeypatch):
    cfg, asked = AppConfig(ssh=SSHConfig(host="h", user="u", key_file="k", known_hosts="kh")), []
    runtime = demo_runtime(cfg)

    async def look(picture, keep=False, moments=1, shared=""):
        asked.append((keep, moments))
        return {"text": "", "heard": True}
    monkeypatch.setattr(runtime.eyes, "look", look)
    with TestClient(create_app(cfg, runtime), base_url=f"http://127.0.0.1:{cfg.listen_port}") as c:
        for more in ({}, {"X-Keep": "0", "X-Moments": "4"}, {"X-Keep": "1", "X-Moments": "1"}):
            c.post("/api/eyes/picture", content=JPEG, headers={"X-LatoDash": "1", **more})
    assert asked == [(False, 1), (False, 4), (True, 1)]


JPEG = b"\xff\xd8\xff" + b"0" * 5000


def test_the_page_and_its_two_calls():
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file="k", known_hosts="kh"))
    port = f"http://127.0.0.1:{cfg.listen_port}"
    with TestClient(create_app(cfg, demo_runtime(cfg)), base_url=port) as c:
        assert "show lato" in c.get("/show/").text and c.get("/show/show.js").status_code == 200
        assert c.post("/api/eyes/picture", content=JPEG).status_code == 403                 # another site's page
        c.headers["X-LatoDash"] = "1"
        assert c.post("/api/eyes/picture", content=JPEG).status_code == 409                 # her eyes are off
        c.post("/api/eyes", json={"on": True})
        assert c.post("/api/eyes/picture", content=JPEG).json()["heard"] is True
        assert c.post("/api/eyes/picture", content=b"<html>").status_code == 415
        assert c.post("/api/eyes/picture", content=JPEG + b"0" * 4_000_000).status_code == 413
        assert c.post("/api/eyes/subtitles", content=JPEG).json()["show"] is False
        assert c.post("/api/eyes/subtitles", content=b"<html>").status_code == 415
        assert "Cat Detectives" in c.get("/api/watched").text
        assert c.post("/api/eyes/stopped").json() == {"heard": True}
        assert c.post("/api/eyes/stuck/black").json() == {"heard": True}
        assert c.post("/api/eyes/stuck/other").status_code == 422


def home_with(tmp_path, model=True, vision=True, server=True):
    hub = tmp_path / ".cache/huggingface/hub/models--x--y/snapshots/abc"
    hub.mkdir(parents=True)
    if model:
        (hub / EyesConfig.model).write_bytes(b"")
    if vision:
        (hub / "mmproj-F16.gguf").write_bytes(b"")
    for v in ("2.9.0", "2.86.1", "2.73.0") if server else ():
        d = tmp_path / f".lmstudio/extensions/backends/llama.cpp-win-x86_64-vulkan-avx2-{v}"
        d.mkdir(parents=True)
        (d / "llama-server.exe").write_bytes(b"")
    return tmp_path


@pytest.mark.parametrize("missing, says", [({}, ""), ({"model": False}, "isn't on this PC: Qwen3.5"), ({"vision": False}, "mmproj"),
                                           ({"server": False}, "LM Studio")])
def test_it_says_which_file_is_missing(tmp_path, missing, says):
    found = asyncio.run(Reader(EyesConfig(), home=home_with(tmp_path, **missing)).check())
    assert found == "" if not says else says in found


def test_how_the_model_is_started(tmp_path):
    home = home_with(tmp_path)
    assert "2.86.1" in str(find_server(home))                    # the newest: 86 > 9
    cmd = Reader(EyesConfig(leave_free_gb=6, keep_minutes=2), home=home).command(5000)
    pairs = dict(zip(cmd, cmd[1:], strict=False))
    assert pairs["--host"] == "127.0.0.1" and pairs["--port"] == "5000"          # this PC only
    assert pairs["--fit-target"] == "6144" and pairs["--sleep-idle-seconds"] == "120" and pairs["--cache-ram"] == "0"
    assert pairs["--load-mode"] == "none"                        # no second copy of the model in the PC's memory


class Proc:
    def __init__(self, code=None):
        self.code, self.stopped = code, False

    def poll(self):
        return 0 if self.stopped else self.code

    def terminate(self):
        self.stopped = True


def reader_with(tmp_path, monkeypatch, chat=None, code=None):
    started, seen = [], []

    def popen(cmd, env, **kw):
        started.append((cmd, env, Proc(code)))
        return started[-1][2]

    def answer(request):
        seen.append(request)
        if request.url.path == "/health":
            return httpx.Response(503 if len(seen) == 1 else 200)                 # still loading, then ready
        return chat or httpx.Response(200, json={"choices": [{"message": {"content": "  a boss\nfight  "}}]})
    monkeypatch.setattr(eyes_module.subprocess, "Popen", popen)
    monkeypatch.setattr(eyes_module, "end_with_us", lambda proc: 0)
    return Reader(EyesConfig(), httpx.AsyncClient(transport=httpx.MockTransport(answer)), home_with(tmp_path)), started, seen


def test_describe_starts_the_model_once(tmp_path, monkeypatch):
    reader, started, seen = reader_with(tmp_path, monkeypatch)

    async def go():
        return await asyncio.gather(reader.describe(b"jpeg"), reader.describe(b"two"))
    assert asyncio.run(go()) == ["a boss fight"] * 2
    assert len(started) == 1
    cmd, env, proc = started[0]
    assert env["LLAMA_API_KEY"] not in " ".join(cmd) and len(env["LLAMA_API_KEY"]) > 20
    assert seen[-1].headers["authorization"] == f"Bearer {env['LLAMA_API_KEY']}" and seen[-1].url.host == "127.0.0.1"
    body = json.loads(seen[-1].content)
    assert body["messages"][0]["content"][0]["image_url"]["url"] == "data:image/jpeg;base64,dHdv"
    assert body["cache_prompt"] is False
    reader.stop()
    assert proc.stopped and reader.proc is None


def test_four_moments_and_a_story_get_their_own_question(tmp_path, monkeypatch):
    stuck = httpx.Response(200, json={"choices": [{"message": {"content": "80 health and 1" + "0" * 80 + " ore......"}}]})
    reader, _, seen = reader_with(tmp_path, monkeypatch, chat=stuck)

    async def go():
        return [await reader.describe(b"x", 4), await reader.describe(b"x"), await reader.story("- a cat")]
    assert asyncio.run(go())[0] == "80 health and 1000 ore......"             # stuck on one digit
    four, one, story = (json.loads(r.content)["messages"][0]["content"] for r in seen if r.url.path != "/health")
    assert "four moments" in four[1]["text"] and "four moments" not in one[1]["text"]
    assert story.startswith("These are notes") and story.endswith("Notes:\n- a cat")


def test_worth_a_comment_and_which_game(tmp_path, monkeypatch):
    def tops(**p):
        return httpx.Response(200, json={"choices": [{"message": {"content": "Yes"}, "logprobs": {"content": [
            {"top_logprobs": [{"token": t, "logprob": math.log(x)} for t, x in p.items()]}]}}]})
    for answer, want in ((tops(Yes=0.6, yes=0.1, No=0.1, the=0.2), "0.88"), (tops(No=0.9), "0.00")):
        assert asyncio.run(reader_with(tmp_path / want, monkeypatch, chat=answer)[0].worth("- a cat")) == want
    for n, bad in enumerate((tops(the=1.0), httpx.Response(200, json={"choices": [{"message": {"content": "Yes"}}]}))):
        with pytest.raises(EyesError, match="yes or no"):
            asyncio.run(reader_with(tmp_path / f"bad{n}", monkeypatch, chat=bad)[0].worth("- a cat"))
    for n, (said, want) in enumerate((("Hollow Knight: Silksong.", "Hollow Knight: Silksong"), ("No", ""), ("x" * 70, "xxx"))):
        answer = httpx.Response(200, json={"choices": [{"message": {"content": said}}]})
        assert asyncio.run(reader_with(tmp_path / f"g{n}", monkeypatch, chat=answer)[0].game("it's silksong")) == want


def test_the_games_name_is_only_a_hint(tmp_path, monkeypatch):
    reader, _, seen = reader_with(tmp_path, monkeypatch, chat=httpx.Response(200, json={"choices": [{"message": {"content": "a cat"}}]}))

    async def go():
        await reader.describe(b"x", 1, "Osu!")
    asyncio.run(go())
    asked = json.loads(seen[-1].content)["messages"][0]["content"][1]["text"]
    assert "probably Osu!" in asked and "something else" in asked


def test_describe_says_what_went_wrong(tmp_path, monkeypatch):
    for n, bad in enumerate((httpx.Response(500), httpx.Response(200, json={}), httpx.Response(200, json={"choices": []}),
                             httpx.Response(200, json={"choices": [{"message": {"content": " "}}]}))):
        with pytest.raises(EyesError):
            asyncio.run(reader_with(tmp_path / str(n), monkeypatch, chat=bad)[0].describe(b"x"))
    with pytest.raises(EyesError, match="doesn't start"):
        asyncio.run(reader_with(tmp_path / "dead", monkeypatch, code=1)[0].describe(b"x"))


EP7 = {"name": "Frieren", "season": None, "episode": 7, "file": True}


def on_screen(monkeypatch, *titles):
    """What the window says at each look, the last one from then on."""
    left = list(titles)
    monkeypatch.setattr(window, "watching", lambda shared, folder: left.pop(0) if len(left) > 1 else left[0])


def titled(bot):
    return [json.loads(text) for kind, text in bot.told if kind == "title"]


def test_she_hears_once_which_episode_is_on(tmp_path, monkeypatch):
    ep7, ep8 = Title("Frieren", None, 7, True), Title("Frieren", None, 8, True)
    on_screen(monkeypatch, None, ep7, ep7, Title(), ep8, None)

    async def steps(eyes):
        for _ in range(6):
            await eyes.look(JPEG, shared="window:5:0")
        eyes.titled -= 200                       # nothing in the window for minutes
        await eyes.look(JPEG, shared="window:5:0")
        await eyes.look(JPEG, shared="window:5:0")
    bot, _ = show(tmp_path, steps)
    assert titled(bot) == [EP7, {**EP7, "episode": 8}, {"off": True}]


def test_a_whole_screen_needs_the_same_title_twice(tmp_path, monkeypatch):
    on_screen(monkeypatch, Title("Clip", None, 1), Title("Frieren", None, 7, True))

    async def steps(eyes):
        for _ in range(4):
            await eyes.look(JPEG, shared="screen:0:0")
        await eyes.stopped()
        await eyes.look(JPEG, shared="screen:0:0")
        await eyes.look(JPEG, shared="screen:0:0")               # a new share: she's told again
    bot, _ = show(tmp_path, steps)
    assert titled(bot) == [EP7, EP7]


def test_a_title_isnt_told_when_she_isnt_watching(tmp_path, monkeypatch):
    on_screen(monkeypatch, Title("Frieren", None, 7, True))
    bot, _ = show(tmp_path, lambda eyes: eyes.look(JPEG, shared="window:5:0"), wants=False)
    assert titled(bot) == []


def test_new_subtitles_reach_her_once(tmp_path, monkeypatch):
    on_screen(monkeypatch, None)
    reader = FakeReader()
    strips = [["ANIMAX", "Hey, no judgement here!"], ["ANIMAX", "Hey, no judgement here", "The two of you", "can have the place"],
              ["ANIMAX", "The two of you can have the place", "Oh."], []]

    async def subtitles(picture):
        return strips.pop(0)
    reader.subtitles = subtitles

    async def steps(eyes):
        assert (await eyes.subtitles(JPEG)) == {"lines": [], "heard": False, "show": False}     # no show: the model isn't asked
        eyes.show = True
        for _ in range(4):
            answer = await eyes.subtitles(JPEG)
            eyes.show = True                     # the fake bot answers "no show"
        return answer
    bot, last = show(tmp_path, steps, reader=reader)
    assert [t for k, t in bot.told if k == "subtitle"] == ["ANIMAX / Hey, no judgement here!", "The two of you / can have the place", "Oh."]
    assert last["lines"] == []


def test_the_page_is_told_that_a_show_is_on(tmp_path, monkeypatch):
    on_screen(monkeypatch, None)

    async def steps(eyes):
        first = await eyes.look(JPEG)
        bots[0].show = True
        return first, await eyes.look(JPEG), eyes.reader.show_hint
    bots, real = [], Bot.__init__

    def init(self, *a):
        real(self, *a)
        bots.append(self)
    monkeypatch.setattr(Bot, "__init__", init)
    _, (first, second, hint) = show(tmp_path, steps)
    assert (first["show"], second["show"], hint) == (False, True, True)


def test_the_questions_about_a_show(tmp_path, monkeypatch):
    chat = httpx.Response(200, json={"choices": [{"message": {"content": "- Hey, no judgement here!\n\nOh.\nNo subtitles at all: answer none.\nnone"}}]})
    reader, _, seen = reader_with(tmp_path, monkeypatch, chat)

    async def go():
        lines = await reader.subtitles(JPEG)
        await reader.describe(JPEG, 4, "Frieren, episode 7", True)
        await reader.scene("- a duel")
        await reader.close()
        return lines
    assert asyncio.run(go()) == ["Hey, no judgement here!", "Oh."]
    asked = [json.loads(r.content) for r in seen if r.url.path != "/health"]
    text = [b["messages"][0]["content"] for b in asked]
    assert "Copy the subtitles" in text[0][1]["text"] and asked[0]["temperature"] == 0
    assert "a scene from Frieren, episode 7" in text[1][1]["text"] and text[2].endswith("- a duel")
