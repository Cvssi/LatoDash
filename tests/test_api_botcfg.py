"""Settings + gifs endpoints, end to end through the demo runtime (real botsettings/gifstore rules, temp storage)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latodash import __version__
from latodash.app import create_app
from latodash.config import AppConfig, SSHConfig
from latodash.demo import demo_runtime

LATOCHAN = Path(__file__).resolve().parents[1] / "latodash" / "vendor"
H = {"X-LatoDash": "1"}

pytestmark = pytest.mark.skipif(not (LATOCHAN / "botsettings.py").exists(), reason="latochan folder not next to the dashboard")


@pytest.fixture()
def client():
    cfg = AppConfig(ssh=SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh")),
                    listen_port=8765, latochan_dir=LATOCHAN)
    with TestClient(create_app(cfg, demo_runtime(cfg)), base_url="http://127.0.0.1:8765") as c:
        yield c


def test_version():
    assert __version__ == "1.7.1"


def test_settings_roundtrip(client):
    doc = client.get("/api/bot-settings", headers=H).json()
    assert doc["values"]["thinking"] is False and any(s["key"] == "gif_chance" for s in doc["schema"])   # off by default since 2.8.0
    r = client.put("/api/bot-settings", headers=H, json={"values": {"thinking": True, "gif_chance": 40, "swearing": "off"}})
    assert r.status_code == 200 and r.json()["values"]["thinking"] is True
    assert client.get("/api/bot-settings", headers=H).json()["values"]["gif_chance"] == 40
    snap = client.get("/api/snapshot", headers=H).json()
    assert snap["state"]["settings"]["thinking"] is True    # what drives the LOCAL ONLY chip (it just got switched on)
    r = client.post("/api/bot-settings/reset", headers=H, json={"keys": ["gif_chance"]})
    assert r.json()["values"]["gif_chance"] == 100 and r.json()["values"]["thinking"] is True   # only gif_chance was reset


@pytest.mark.parametrize("values", [{"gif_chance": 101}, {"swearing": "loud"}, {"thinking": "maybe"}, {"nope": 1}])
def test_settings_validation_is_422(client, values):
    r = client.put("/api/bot-settings", headers=H, json={"values": values})
    assert r.status_code == 422 and r.json()["error"]


def test_thinking_button_and_settings_agree(client):
    assert client.post("/api/tools/thinking", headers=H, json={"mode": "on"}).json()["thinking"] is True
    assert client.get("/api/bot-settings", headers=H).json()["values"]["thinking"] is True


def test_gifs_add_remove_replace(client):
    link = "https://media.example.com/new/one.gif"
    r = client.post("/api/gifs", headers=H, json={"op": "add", "moods": {"love": [link, link, "http://nope"]}})
    body = r.json()
    assert r.status_code == 200 and body["added"] == 1 and body["moods"]["love"] == [link] and body["skipped"] == ["http://nope"]
    r = client.post("/api/gifs", headers=H, json={"op": "remove", "moods": {"love": [link]}})
    assert r.json()["moods"]["love"] == [] and r.json()["removed"] == 1
    r = client.post("/api/gifs", headers=H, json={"op": "replace", "moods": {"sleepy": ["https://a.example.com/z.gif"]}})
    assert r.json()["moods"]["sleepy"] == ["https://a.example.com/z.gif"]
    assert client.get("/api/gifs", headers=H).json()["moods"]["sleepy"] == ["https://a.example.com/z.gif"]


def test_gifs_bad_requests(client):
    for body in [{"op": "add", "moods": {"../x": ["https://a.example.com/z.gif"]}}, {"op": "boom", "moods": {"happy": []}},
                 {"op": "add", "moods": {}}]:
        assert client.post("/api/gifs", headers=H, json=body).status_code == 422


def test_requires_header(client):
    assert client.put("/api/bot-settings", json={"values": {"thinking": False}}).status_code == 403
    assert client.post("/api/gifs", json={"op": "add", "moods": {"happy": []}}).status_code == 403


def test_every_tools_card_loads_in_the_demo(client):
    """A page whose card has no demo data answers 500, and that's the first thing somebody trying LatoDash sees."""
    paths = [r.path for r in client.app.routes if "GET" in (getattr(r, "methods", None) or ()) and r.path.startswith("/api/") and "{" not in r.path]
    assert "/api/tools/engine" in paths
    broken = {}
    for path in paths:
        try:
            status = client.get(path, headers={"X-LatoDash": "1"}).status_code
        except Exception as e:      # the test client passes a crash on instead of answering 500
            status = repr(e)
        if not isinstance(status, int) or status >= 500:
            broken[path] = status
    assert not broken
