"""Talks to Ollama on the server through the SSH port forward. Used by the CLI chat and model tools.
EngineClient does the CLI chat with her llama.cpp engine (Ollama migration) and hands back Ollama-shaped chunks."""
from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .sshlink import SSHLink

MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


class OllamaError(RuntimeError):
    pass


def valid_model(name: str) -> str:
    if not isinstance(name, str) or not MODEL_NAME.fullmatch(name):
        raise ValueError("invalid model name")
    return name


class OllamaClient:
    def __init__(self, link: SSHLink) -> None:
        self._link = link

    def _client(self, timeout: float | None) -> httpx.AsyncClient:
        # trust_env=False: never route the forwarded loopback port through a system proxy
        return httpx.AsyncClient(base_url=self._link.ollama_base_url, timeout=timeout, trust_env=False)

    async def _post(self, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        async with self._client(timeout) as c:
            r = await c.post(path, json=body)
            if r.status_code >= 400:
                raise OllamaError(f"ollama {path} HTTP {r.status_code}: {r.text[:300]}")
            return r.json() if r.content else {}

    async def tags(self) -> list[dict[str, Any]]:
        async with self._client(10) as c:
            r = await c.get("/api/tags")
            r.raise_for_status()
            return r.json().get("models", [])

    async def load(self, model: str, keep_alive: str = "24h", num_ctx: int | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": valid_model(model), "keep_alive": keep_alive}
        if num_ctx:
            body["options"] = {"num_ctx": num_ctx}  # same ctx as the bot so Ollama doesn't reload later
        return await self._post("/api/generate", body, timeout=300)

    async def unload(self, model: str) -> dict[str, Any]:
        return await self._post("/api/generate", {"model": valid_model(model), "keep_alive": 0}, timeout=60)

    async def chat_stream(self, payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """Yield Ollama's streamed chat chunks (dicts). Raises OllamaError on HTTP errors."""
        payload = {**payload, "stream": True}
        async with self._client(httpx.Timeout(connect=10, read=600, write=30, pool=10)) as c:
            async with c.stream("POST", "/api/chat", json=payload) as r:
                if r.status_code >= 400:
                    body = (await r.aread()).decode("utf-8", "replace")
                    raise OllamaError(f"ollama HTTP {r.status_code}: {body[:300]}")
                async for line in r.aiter_lines():
                    if line.strip():
                        chunk = json.loads(line)
                        if "error" in chunk:
                            raise OllamaError(str(chunk["error"]))
                        yield chunk


class EngineClient:
    """Her llama.cpp engine (OpenAI API) through the second port forward. chat_stream() yields the same chunk shape as
    OllamaClient.chat_stream ({"message": {"content", "thinking"}, "done", eval_count...}), so the CLI tab doesn't care."""

    def __init__(self, link: SSHLink) -> None:
        self._link = link

    @staticmethod
    def body(payload: dict[str, Any]) -> dict[str, Any]:
        """An Ollama /api/chat payload -> the engine's request (same messages, thinking switch, length, temperature)."""
        o = payload.get("options") or {}
        out: dict[str, Any] = {"messages": payload.get("messages") or [], "stream": True, "cache_prompt": True,
                               "chat_template_kwargs": {"enable_thinking": bool(payload.get("think"))}}
        if o.get("num_predict"):
            out["max_tokens"] = o["num_predict"]
        if o.get("temperature") is not None:
            out["temperature"] = o["temperature"]
        return out

    @staticmethod
    def final_chunk(timings: dict[str, Any], finish: str | None) -> dict[str, Any]:
        ms = 1e6   # Ollama reports nanoseconds
        return {"done": True, "done_reason": finish or "stop",
                "eval_count": timings.get("predicted_n") or 0, "eval_duration": (timings.get("predicted_ms") or 0) * ms,
                "prompt_eval_count": timings.get("prompt_n") or 0,
                "prompt_eval_duration": (timings.get("prompt_ms") or 0) * ms,
                "total_duration": ((timings.get("prompt_ms") or 0) + (timings.get("predicted_ms") or 0)) * ms,
                "cached": timings.get("cache_n")}

    async def chat_stream(self, payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        timeout = httpx.Timeout(connect=10, read=600, write=30, pool=10)
        async with httpx.AsyncClient(base_url=self._link.engine_base_url, timeout=timeout, trust_env=False) as c:
            async with c.stream("POST", "/v1/chat/completions", json=self.body(payload)) as r:
                if r.status_code >= 400:
                    body = (await r.aread()).decode("utf-8", "replace")
                    raise OllamaError(f"engine HTTP {r.status_code}: {body[:300]}")
                timings: dict[str, Any] = {}
                finish = None
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if "error" in chunk:
                        raise OllamaError(str(chunk["error"]))
                    timings = chunk.get("timings") or timings
                    for ch in chunk.get("choices") or []:
                        d = ch.get("delta") or {}
                        finish = ch.get("finish_reason") or finish
                        msg = {k: v for k, v in (("content", d.get("content")),
                                                  ("thinking", d.get("reasoning_content"))) if v}
                        if msg:
                            yield {"message": msg, "done": False}
                yield self.final_chunk(timings, finish)
