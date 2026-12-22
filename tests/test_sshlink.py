"""SSHLink plumbing with stub connections (no network): channels and connections are always closed."""
import asyncio
from pathlib import Path

import asyncssh
import pytest

from latodash.config import SSHConfig
from latodash.sshlink import LinkDown, LinkState, SSHLink

CFG = SSHConfig(host="h", user="u", key_file=Path("k"), known_hosts=Path("kh"))


class Done:
    exit_status, stdout, stderr = 0, "hello\n", ""


class FakeProc:
    def __init__(self, hang=False):
        self.hang, self.closed = hang, False

    async def wait(self, check=False):
        if self.hang:
            await asyncio.sleep(3600)
        return Done()

    def close(self):
        self.closed = True


class FakeConn:
    def __init__(self, hang=False, open_error=None, forward_error=None):
        self.procs, self.hang, self.open_error, self.forward_error = [], hang, open_error, forward_error
        self.closed = False
        self._closed = asyncio.Event()

    async def create_process(self, command, input=None):
        if self.open_error:
            raise self.open_error
        proc = FakeProc(self.hang)
        self.procs.append((command, input, proc))
        return proc

    async def forward_local_port(self, *args):
        if self.forward_error:
            raise self.forward_error

        class Listener:
            def get_port(self):
                return 40000
        return Listener()

    async def wait_closed(self):
        await self._closed.wait()

    def close(self):
        self.closed = True
        self._closed.set()


def connected(conn):
    link = SSHLink(CFG)
    link._conn = conn
    link._ready.set()
    return link


def test_run_returns_result_and_closes_channel():
    async def go():
        conn = FakeConn()
        res = await connected(conn).run("echo hi", input="x")
        return conn, res
    conn, res = asyncio.run(go())
    assert res.ok and res.stdout == "hello\n"
    (cmd, stdin, proc), = conn.procs
    assert cmd == "echo hi" and stdin == "x" and proc.closed


def test_run_timeout_closes_the_channel():
    async def go():
        conn = FakeConn(hang=True)
        with pytest.raises(TimeoutError, match="timed out after"):
            await connected(conn).run("sleep 99", timeout=0.05)
        return conn
    conn = asyncio.run(go())
    assert conn.procs[0][2].closed


def test_run_channel_error_is_link_down():
    async def go():
        conn = FakeConn(open_error=asyncssh.ChannelOpenError(4, "too many sessions"))
        with pytest.raises(LinkDown):
            await connected(conn).run("true")
    asyncio.run(go())


async def _until(cond, limit=2.0):
    for _ in range(int(limit / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition never became true")


def test_failed_port_forward_closes_the_new_connection():
    async def go():
        conn = FakeConn(forward_error=OSError("port forward refused"))
        link = SSHLink(CFG)

        async def connect():
            return conn
        link._connect = connect
        await link.start()
        await _until(lambda: link.state == LinkState.ERROR)
        await link.stop()
        return conn, link
    conn, link = asyncio.run(go())
    assert conn.closed and link.state == LinkState.STOPPED


def test_stop_closes_the_live_connection():
    async def go():
        conn = FakeConn()
        link = SSHLink(CFG)

        async def connect():
            return conn
        link._connect = connect
        await link.start()
        await _until(lambda: link.state == LinkState.CONNECTED)
        assert link.local_ollama_port == 40000
        await link.stop()
        return conn, link
    conn, link = asyncio.run(go())
    assert conn.closed and link._conn is None and link.state == LinkState.STOPPED


def test_engine_port_is_forwarded_too():
    async def go():
        conn = FakeConn()
        link = SSHLink(CFG, engine_port=8095)

        async def connect():
            return conn
        link._connect = connect
        await link.start()
        await _until(lambda: link.state == LinkState.CONNECTED)
        url = link.engine_base_url
        await link.stop()
        return url, link
    url, link = asyncio.run(go())
    assert url == "http://127.0.0.1:40000" and link.local_engine_port is None
