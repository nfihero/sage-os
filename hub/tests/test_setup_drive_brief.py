"""Tests for v0.38.0 (D54): clean smoke checks, local-first Quick Brief guard, Google Drive folder picker & Inbox ingestion."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.connectors.models import ModelProvider
from sage_os_hub.knowledge.sources import SourceSpec


H = {"X-Sage-OS": "1"}


def test_optional_claude_and_hermes_do_not_fail_smoke(tmp_path: Path):
    """A fresh Mac/Windows install without Claude Code or Hermes must have zero smoke errors."""
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=True)
    app = create_app(cfg)
    hub = app.state.hub
    if "claude" in hub.agents:
        hub.agents["claude"].cli = None
    bad = [r for r in hub.run_smoke() if not r["ok"]]
    assert bad == []


def test_quick_brief_never_silently_falls_back_to_cloud(tmp_path: Path):
    """When no local model is running and a cloud provider (OpenAI) is configured, POST /api/briefs without
    an explicit provider must return 400 instead of silently calling ChatGPT."""
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=False)
    app = create_app(cfg)
    hub = app.state.hub
    # Add a fake cloud provider (OpenAI) and a real document in library
    hub.providers["openai"] = ModelProvider("openai", "ChatGPT", "http://127.0.0.1:9999/v1", "cloud", "key", lambda: "sk-test")
    src_dir = tmp_path / "docs"
    src_dir.mkdir()
    (src_dir / "memo.txt").write_text("Q3 operating cash flow rose 14% to $412M.", encoding="utf-8")
    hub.sources.specs["docs"] = SourceSpec("docs", src_dir)
    hub.sources.sync("docs")

    async def fake_provider_models():
        return [{"id": "openai", "label": "ChatGPT", "kind": "cloud", "models": [{"id": "gpt-4o-mini"}]}]

    with TestClient(app, base_url="http://127.0.0.1:8787") as client:
        # Patch provider_models via provider.models so openai looks available
        with patch.object(hub.providers["openai"], "models", return_value=[{"id": "gpt-4o-mini"}]):
            r = client.post("/api/briefs", json={"source": "docs", "path": "memo.txt", "style": "executive"}, headers=H)
            assert r.status_code == 400
            assert "No model is chosen" in r.json()["detail"]


def test_google_folders_persists_readonly_source_and_sync_triggers_local_inbox_brief(tmp_path: Path):
    """Selecting Drive folders saves a read-only gdrive source; syncing a new file with a running local model
    queues a local Quick Brief with propose_to_inbox=True."""
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=False)
    app = create_app(cfg)
    hub = app.state.hub

    res = hub.set_google_folders(["My Drive/Finance", "../evil", "My Drive/Classes"])
    assert res == {"source": "gdrive", "include": ["Finance", "Classes"]}
    assert "gdrive" in hub.sources.specs
    assert hub.sources.specs["gdrive"].api is True
    assert hub.sources.specs["gdrive"].google is True
    assert "Finance" in cfg.local_config.read_text(encoding="utf-8")

    # Simulate a google source sync finding a new indexed file while a local model is serving & ready
    src_dir = tmp_path / "drive_local"
    src_dir.mkdir()
    (src_dir / "filing.txt").write_text("Revenue grew 18% YoY in FY26.", encoding="utf-8")
    hub.sources.specs["drive_sim"] = SourceSpec("drive_sim", src_dir, google=True, api=False)
    hub.engine.serving = {"id": "qwen-3-5-4b", "path": "fake.gguf", "started": 1.0, "ready": True}

    queued: list[tuple] = []

    def fake_create(source, rel, style, provider, model, propose_to_inbox=False):
        queued.append((source, rel, style, provider, model, propose_to_inbox))
        return {"id": "br_test"}

    with patch.object(hub.briefs, "create", side_effect=fake_create):
        stats = asyncio.run(hub.sync_source("drive_sim"))
    assert stats["changed_files"] == ["filing.txt"]
    assert queued == [("drive_sim", "filing.txt", "executive", "engine", "qwen-3-5-4b", True)]
