"""Tests for v0.37.0 (D53): duplicate-model dedup, one-click local chat, live thinking stream, and engine logs."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from sage_os_hub.app import Hub, create_app
from sage_os_hub.config import Config
from sage_os_hub.connectors.chat import ChatConnector
from sage_os_hub.connectors.models import ModelProvider
from sage_os_hub.engine import EXE, LocalEngine


def _write_gguf(path: Path, body: bytes = b"GGUF" + b"\x00" * 1024) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def test_duplicate_model_copied_across_hf_snapshots_appears_once(tmp_path: Path):
    """Two identical copies (e.g. Windows HF cache snapshots or HF + manual folder) must only appear once."""
    snap1 = tmp_path / "hf" / "models--Qwen--Qwen4" / "snapshots" / "aaa111"
    snap2 = tmp_path / "hf" / "models--Qwen--Qwen4" / "snapshots" / "bbb222"
    manual = tmp_path / "manual"
    blob = b"GGUF\x03\x00\x00\x00qwen4-weights-header" + b"\x11" * 4096
    _write_gguf(snap1 / "Qwen4-8B-Q4_K_M.gguf", blob)
    _write_gguf(snap2 / "Qwen4-8B-Q4_K_M.gguf", blob)
    _write_gguf(manual / "Qwen4-8B-Q4_K_M.gguf", blob)

    eng = LocalEngine(tmp_path / "engine", model_dirs=[tmp_path / "hf", manual])
    found = eng.local_models()
    labels = [m["label"] for m in found]
    assert labels.count("Qwen4-8B-Q4_K_M") == 1


def test_hardlinked_model_appears_once(tmp_path: Path):
    """Hardlinks pointing to the same inode in two folders must deduplicate."""
    d1 = tmp_path / "a"
    d2 = tmp_path / "b"
    f1 = _write_gguf(d1 / "Qwen4-Q4_K_M.gguf", b"GGUF" + b"\x22" * 2048)
    d2.mkdir(parents=True, exist_ok=True)
    os.link(f1, d2 / "Qwen4-Q4_K_M-copy.gguf")

    eng = LocalEngine(tmp_path / "engine", model_dirs=[d1, d2])
    found = eng.local_models()
    assert len(found) == 1


def test_four_digit_and_underscore_shards_grouped(tmp_path: Path):
    """Split GGUFs with 4-digit or underscore shard patterns group into one card."""
    d = tmp_path / "shards"
    _write_gguf(d / "Qwen4_0001-of-0002.gguf", b"GGUF" + b"\x01" * 1000)
    _write_gguf(d / "Qwen4_0002-of-0002.gguf", b"GGUF" + b"\x02" * 1500)

    eng = LocalEngine(tmp_path / "engine", model_dirs=[d])
    found = eng.local_models()
    assert len(found) == 1
    assert found[0]["label"] == "Qwen4"
    assert found[0]["size"] == 1004 + 1504


def test_tail_log_reads_last_lines_and_handles_missing(tmp_path: Path):
    eng = LocalEngine(tmp_path / "engine")
    assert eng.tail_log(50) == {"lines": [], "running": False, "model": None}

    (tmp_path / "engine").mkdir(parents=True, exist_ok=True)
    log_path = tmp_path / "engine" / "server.log"
    log_path.write_text("\n".join(f"line {i}" for i in range(1, 301)) + "\n", encoding="utf-8")
    res = eng.tail_log(5)
    assert res["lines"] == ["line 296", "line 297", "line 298", "line 299", "line 300"]
    assert res["running"] is False


def test_ais_includes_on_disk_local_models_and_thread_autostarts_engine(tmp_path: Path):
    """On-disk local models appear in /api/ais and POST /api/threads auto-starts the engine."""
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=False, chat_enabled=True)
    app = create_app(cfg)
    hub = app.state.hub
    # Place a fake llama-server binary and a local GGUF model
    bdir = hub.engine.bin_dir / "b9999"
    bdir.mkdir(parents=True, exist_ok=True)
    fake_bin = bdir / EXE
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    _write_gguf(hub.engine.models_dir / "Qwen4-Mini.gguf", b"GGUF" + b"\x00" * 2048)
    started_models: list[str] = []

    def fake_start(model_id: str, small: bool = False):
        started_models.append(model_id)
        hub.engine.serving = {"id": model_id, "path": str(hub.engine.models_dir / "Qwen4-Mini.gguf"), "started": 1.0, "ready": False}
        return hub.engine.serving

    with patch.object(hub.engine, "start", side_effect=fake_start):
        with TestClient(app, base_url="http://127.0.0.1:8787") as client:
            r = client.get("/api/ais")
            assert r.status_code == 200
            ais = r.json()["ais"]
            local = [a for a in ais if a["provider"] == "engine" and a["model"] == "file:Qwen4-Mini"]
            assert len(local) == 1
            assert local[0]["loaded"] is False

            # One-click create thread auto-starts the model
            r2 = client.post(
                "/api/threads",
                json={"agent": "chat", "provider": "engine", "model": "file:Qwen4-Mini"},
                headers={"X-Sage-OS": "1"},
            )
            assert r2.status_code == 200
            assert started_models == ["file:Qwen4-Mini"]

            # Engine logs endpoint works
            r3 = client.get("/api/engine/logs?lines=20")
            assert r3.status_code == 200
            assert "lines" in r3.json()


def test_thinking_stream_publishes_reasoning_and_think_tags(tmp_path: Path):
    """Both reasoning_content and <think>...</think> stream as thinking_delta and populate spent['thought']."""
    frames: list[dict] = []

    class _FakeHub:
        def publish(self, frame: dict):
            frames.append(frame)

    sse = "\n".join([
        'data: {"choices":[{"delta":{"reasoning_content":"Step 1: check notes. "}}]}',
        'data: {"choices":[{"delta":{"content":"<think>Step 2: verify.</think>Final answer."},"finish_reason":"stop"}]}',
        "data: [DONE]",
        "",
    ]).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    conn = ChatConnector(_FakeHub())
    provider = ModelProvider(id="local", label="Local", base_url="http://127.0.0.1:9999/v1", kind="local")
    spent = {"in": 0, "out": 0, "estimated": False}

    async def run():
        conn.tasks["s1"] = asyncio.current_task()
        with patch("sage_os_hub.connectors.chat.httpx.AsyncClient", side_effect=patched_client):
            return await conn._complete(provider, "qwen4", [{"role": "user", "content": "hi"}], None, spent)

    text, calls = asyncio.run(run())
    assert text == "Final answer."
    assert calls == []
    assert "Step 1: check notes." in spent["thought"]
    assert "Step 2: verify." in spent["thought"]
    think_frames = [f for f in frames if f.get("op") == "thinking_delta"]
    assert "".join(f["text"] for f in think_frames) == "Step 1: check notes. Step 2: verify."
