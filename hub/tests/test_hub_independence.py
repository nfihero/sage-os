"""D52: Independent engine & hub tests — llama.cpp numeric version selection & update check,
recursive local GGUF + split-shard + Ollama discovery, user model folders, clean Hermes session
filtering, bulk chat archiving, and K9 Save Chat to Bookshelf with exact undo."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from sage_os_hub import engine as eng
from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.engine import LocalEngine, _build_num, _newest_binary, scan_ollama_models
from test_engine import H, LAPTOP, NVIDIA, chat, wait_idle  # noqa: F401


def test_newest_binary_uses_numeric_build_order_not_alphabetical(tmp_path):
    for tag in ("b5123", "b9000", "b10964"):
        p = tmp_path / "bin" / tag / eng.EXE
        p.parent.mkdir(parents=True)
        p.write_bytes(b"bin")
    best = _newest_binary(tmp_path / "bin")
    assert best is not None and best.parent.name == "b10964"
    assert _build_num("b10964") == 10964
    assert _build_num("llamacpp-cuda-10964-win32-x64") == 10964


def test_binary_info_prefers_newer_managed_over_pinned_and_checks_updates(tmp_path, monkeypatch):
    old_pinned = tmp_path / "hermes" / "llamacpp-cuda-5000" / eng.EXE
    old_pinned.parent.mkdir(parents=True)
    old_pinned.write_bytes(b"old")

    e = LocalEngine(tmp_path / "engine", binary=str(old_pinned))
    monkeypatch.setattr(e, "hardware", lambda refresh=False: LAPTOP)

    # Before managed install: pinned binary is used and flagged as pinned
    info = e.binary_info()
    assert info["pinned"] is True and info["version"] == "b5000" and info["build"] == 5000

    # GitHub reports a newer build b6200 -> update_available is True
    rels = [{"tag_name": "b6200", "assets": [{"name": "llama-b6200-bin-win-vulkan-x64.zip", "browser_download_url": "u", "size": 1}]}]
    monkeypatch.setattr(eng.httpx, "get", lambda *a, **k: httpx.Response(200, json=rels))
    upd = e.check_update(force=True)
    assert upd["latest"] == "b6200" and upd["update_available"] is True

    # Once managed b6200 is installed in bin/, it automatically wins over the older pinned binary
    managed = tmp_path / "engine" / "bin" / "b6200" / eng.EXE
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"new")
    info2 = e.binary_info()
    assert info2["pinned"] is False and info2["version"] == "b6200" and Path(info2["path"]) == managed
    upd2 = e.check_update(force=False)
    assert upd2["update_available"] is False


def test_recursive_gguf_discovery_split_shards_and_user_folders(tmp_path, monkeypatch):
    root = tmp_path / "external_models"
    nested = root / "lmstudio" / "qwen"
    nested.mkdir(parents=True)
    (nested / "qwen3-8b.gguf").write_bytes(b"GGUF" + b"a" * 1000)
    (nested / "mmproj-model-f16.gguf").write_bytes(b"GGUF" + b"b" * 500)       # skipped
    # 3-shard split GGUF: should appear ONCE with summed size
    for i in (1, 2, 3):
        (nested / f"llama-70b-q4-{i:05d}-of-00003.gguf").write_bytes(b"GGUF" + b"c" * 2000)

    e = LocalEngine(tmp_path / "engine")
    monkeypatch.setattr(e, "hardware", lambda refresh=False: NVIDIA)
    assert e.local_models() == []

    e.add_model_dir(root)
    assert str(root.resolve()) in e.user_model_dirs()
    found = {m["label"]: m for m in e.local_models()}
    assert "qwen3-8b" in found
    assert "mmproj-model-f16" not in found
    assert "llama-70b-q4" in found
    assert found["llama-70b-q4"]["size"] == 3 * 2004
    assert found["llama-70b-q4"]["path"].endswith("-00001-of-00003.gguf")

    # Removing the folder clears them again
    e.remove_model_dir(str(root.resolve()))
    assert e.local_models() == []


def test_ollama_manifest_blob_discovery(tmp_path):
    ollama = tmp_path / "ollama"
    blobs = ollama / "blobs"
    mf = ollama / "manifests" / "registry.ollama.ai" / "library" / "gemma4" / "latest"
    evil_mf = ollama / "manifests" / "registry.ollama.ai" / "library" / "evil" / "latest"
    blobs.mkdir(parents=True)
    mf.parent.mkdir(parents=True)
    evil_mf.parent.mkdir(parents=True)
    blob = blobs / "sha256-abcdef123456"
    blob.write_bytes(b"GGUF" + b"z" * 4096)
    mf.write_text(json.dumps({
        "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:abcdef123456", "size": 4100}]
    }), encoding="utf-8")
    # Crafted path-traversal digest must be ignored
    evil_mf.write_text(json.dumps({
        "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:../../etc/passwd", "size": 100}]
    }), encoding="utf-8")

    found = scan_ollama_models(ollama_root=ollama, hw=NVIDIA)
    assert len(found) == 1
    assert found[0]["id"] == "ollama-file:gemma4:latest"
    assert found[0]["source"] == "Ollama"
    assert found[0]["path"] == str(blob)


def test_duplicate_gguf_names_get_unique_ids_and_root_dir_is_refused(tmp_path, monkeypatch):
    import pytest
    root = tmp_path / "models"
    (root / "repo_a").mkdir(parents=True)
    (root / "repo_b").mkdir(parents=True)
    (root / "repo_a" / "Q4_K_M.gguf").write_bytes(b"GGUF" + b"a" * 512)
    (root / "repo_b" / "Q4_K_M.gguf").write_bytes(b"GGUF" + b"b" * 1024)

    e = LocalEngine(tmp_path / "engine")
    monkeypatch.setattr(e, "hardware", lambda refresh=False: NVIDIA)
    with pytest.raises(eng.EngineError):
        e.add_model_dir(Path(tmp_path.anchor))

    e.add_model_dir(root)
    found = e.local_models()
    assert len(found) == 2
    ids = [m["id"] for m in found]
    assert len(set(ids)) == 2
    for m in found:
        assert e.resolve_model(m["id"]) == Path(m["path"])


def test_engine_model_dir_api_routes(tmp_path):
    models_dir = tmp_path / "my_ggufs"
    models_dir.mkdir()
    (models_dir / "custom-4b.gguf").write_bytes(b"GGUF" + b"x" * 1024)

    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", claude_enabled=False, hermes_profiles=[])
    app = create_app(cfg, start_adapters=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.post("/api/engine/model-dirs", json={"path": str(models_dir)}, headers=H)
        assert r.status_code == 200
        body = r.json()
        assert any(m["label"] == "custom-4b" for m in body["local"])
        assert str(models_dir.resolve()) in body["model_dirs"]

        r2 = c.post("/api/engine/model-dirs/remove", json={"path": str(models_dir.resolve())}, headers=H)
        assert r2.status_code == 200
        assert not any(m["label"] == "custom-4b" for m in r2.json()["local"])


class _FakeHermes:
    async def shutdown(self):
        return None


def test_hermes_external_sessions_not_auto_adopted_and_bulk_archive(chat):
    hub, client, rounds = chat
    # Simulate Hermes state.db sessions appearing in panels["sessions"] (including background/cron runs)
    hub.agents["hermes:default"] = _FakeHermes()
    hub.panels["sessions"] = [{
        "profile": "default", "label": "Hermes",
        "sessions": [
            {"id": "h_cron", "source": "cron", "title": "Nightly job", "started_at": 1000},
            {"id": "h_sub", "source": "api", "parent_session_id": "p1", "title": "Subagent", "started_at": 1001},
            {"id": "h_ext", "source": "desktop", "title": "External Hermes chat", "started_at": 1002},
        ],
    }]
    # None of the external Hermes sessions should silently pollute Sage OS's chat rail
    assert client.get("/api/threads").json() == []

    # Create two real Sage OS threads and bulk archive them
    t1 = client.post("/api/threads", json={"agent": "chat", "provider": "engine", "model": "qwen"}, headers=H).json()
    t2 = client.post("/api/threads", json={"agent": "chat", "provider": "engine", "model": "qwen"}, headers=H).json()
    assert len(client.get("/api/threads").json()) == 2

    res = client.post("/api/threads/archive-many", json={"ids": [t1["id"], t2["id"]], "archived": True}, headers=H)
    assert res.status_code == 200 and res.json()["updated"] == 2
    assert client.get("/api/threads").json() == []
    assert len(client.get("/api/threads", params={"archived": True}).json()) == 2


def test_save_chat_to_bookshelf_with_exact_undo_and_secret_screening(chat):
    hub, client, rounds = chat
    t = client.post("/api/threads", json={"agent": "chat", "provider": "engine", "model": "qwen"}, headers=H).json()
    client.post(f"/api/threads/{t['id']}/send", json={"text": "What is enterprise value in my DCF notes?"}, headers=H)
    wait_idle(hub, t["parts"][0]["sid"])

    # Save without LLM distillation (tests clean fallback path + journaled write + exact undo)
    saved = client.post(f"/api/threads/{t['id']}/save-to-bookshelf", json={"distill": False}, headers=H)
    assert saved.status_code == 200, saved.text
    sv = saved.json()
    assert sv["uid"] and sv["batch_id"] and sv["path"].startswith("Chats/")
    note_file = hub.vault.root / sv["path"]
    assert note_file.is_file()
    txt = note_file.read_text(encoding="utf-8")
    assert "Enterprise value" in txt

    # Exact undo restores vault byte-for-byte
    undo = client.post(f"/api/vault/batches/{sv['batch_id']}/undo", headers=H)
    assert undo.status_code == 200
    assert not note_file.exists()

    # Secret screening blocks saving a chat containing an API key (HTTP 409)
    t_sec = client.post("/api/threads", json={"agent": "chat", "provider": "engine", "model": "qwen"}, headers=H).json()
    client.post(f"/api/threads/{t_sec['id']}/send",
                json={"text": "My OpenAI key is sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890abcd"}, headers=H)
    wait_idle(hub, t_sec["parts"][0]["sid"])
    blocked = client.post(f"/api/threads/{t_sec['id']}/save-to-bookshelf", json={"distill": False}, headers=H)
    assert blocked.status_code == 409
