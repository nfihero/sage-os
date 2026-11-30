"""Quick Brief document summarizer tests (D51): single-pass, map-reduce, scanned PDF detection,
1-click Bookshelf saving with exact undo, and secret screening."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.knowledge.summarize import STYLES, inspect_file, strip_thinking

H = {"X-Sage-OS": "1"}


def _make_blank_pdf(path: Path) -> Path:
    """Create a valid 1-page PDF with no text layer (simulates an image-only scan)."""
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with open(path, "wb") as f:
        w.write(f)
    return path


def _make_app(tmp_path: Path, mock_handler=None):
    cfg = Config(
        data_dir=tmp_path / "data",
        library=tmp_path / "Library",
        hermes_home=tmp_path / "hermes",
        claude_enabled=False,
        hermes_profiles=[],
        engine_enabled=False,
        model_providers=[{"id": "mock", "label": "Mock Local", "base_url": "http://mock.local/v1", "kind": "local", "models": ["mock-4b"]}],
    )
    app = create_app(cfg, start_adapters=False)
    if mock_handler is not None:
        transport = httpx.MockTransport(mock_handler)
        orig_client = httpx.AsyncClient

        class MockClient(orig_client):
            def __init__(self, *a, **kw):
                kw["transport"] = transport
                super().__init__(*a, **kw)

        return app, MockClient
    return app, None


def _wait_done(client: TestClient, bid: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/briefs/{bid}")
        assert r.status_code == 200
        job = r.json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.03)
    raise AssertionError(f"brief {bid} did not finish in {timeout}s")


def test_strip_thinking():
    raw = "<think>internal chain of thought</think>\n## Summary\nRevenue grew 18% [p. 2]."
    assert strip_thinking(raw) == "## Summary\nRevenue grew 18% [p. 2]."
    assert strip_thinking("<thought>pondering</thought>Answer") == "Answer"


def test_scanned_pdf_detection_and_upload(tmp_path):
    pdf = _make_blank_pdf(tmp_path / "scan.pdf")
    info = inspect_file(pdf)
    assert info["pages"] == 1
    assert info["scanned"] is True

    app, _ = _make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.post("/api/bookshelf/files?name=scan.pdf", content=pdf.read_bytes(), headers=H)
        assert r.status_code == 200
        body = r.json()
        assert body["saved"] == "scan.pdf"
        assert body["source"] == "library"
        assert body["path"] == "scan.pdf"
        assert body["pages"] == 1
        assert body["scanned"] is True

        br = c.post("/api/briefs", json={"source": "library", "path": "scan.pdf", "style": "executive",
                                         "provider": "mock", "model": "mock-4b"}, headers=H)
        assert br.status_code == 422
        assert "scan" in br.json()["detail"].lower()


def test_single_pass_brief_save_and_exact_undo(tmp_path, monkeypatch):
    seen_prompts: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json
        payload = json.loads(req.content)
        seen_prompts.append(payload["messages"][-1]["content"])
        reply = (
            "<think>checking figures</think>\n"
            "## Executive Summary\nAcme Corp posted Q3 revenue of $42.5M (+18% YoY).\n\n"
            "## Key Financial Metrics\n- Revenue: $42.5M\n- Gross Margin: 64.2%\n"
        )
        return httpx.Response(200, json={
            "choices": [{"message": {"content": reply}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 45},
        })

    app, mock_cls = _make_app(tmp_path, handler)
    monkeypatch.setattr("sage_os_hub.knowledge.summarize.httpx.AsyncClient", mock_cls)

    with TestClient(app, base_url="http://127.0.0.1") as c:
        # Upload a finance memo directly (works even before background source sync completes)
        doc_bytes = b"# Acme Q3 Earnings\nRevenue was $42.5M (+18% YoY). Gross margin reached 64.2%.\n"
        up = c.post("/api/bookshelf/files?name=acme_q3.md", content=doc_bytes, headers=H)
        assert up.status_code == 200
        assert up.json()["scanned"] is False

        start = c.post("/api/briefs", json={"source": "library", "path": "acme_q3.md", "style": "financial",
                                            "provider": "mock", "model": "mock-4b"}, headers=H)
        assert start.status_code == 200
        bid = start.json()["id"]
        job = _wait_done(c, bid)
        assert job["status"] == "done"
        assert job["chunks_total"] == 1
        assert "<think>" not in job["markdown"]
        assert "$42.5M" in job["markdown"]
        assert len(seen_prompts) == 1
        assert "Financial / Filing" in seen_prompts[0]

        # 1-click Save to Bookshelf
        saved = c.post(f"/api/briefs/{bid}/save", headers=H)
        assert saved.status_code == 200
        sv = saved.json()
        assert sv["uid"] and sv["batch_id"] and sv["path"].startswith("Summaries/")
        note_file = tmp_path / "Library" / "Notes" / sv["path"]
        assert note_file.is_file()
        raw_note = note_file.read_text(encoding="utf-8")
        assert "source: library/acme_q3.md" in raw_note
        assert "$42.5M" in raw_note

        # Calling save again is idempotent
        again = c.post(f"/api/briefs/{bid}/save", headers=H)
        assert again.status_code == 200 and again.json().get("already_saved") is True

        # Exact undo removes the saved note cleanly and clears saved_uid so the user can re-save
        undone = c.post(f"/api/vault/batches/{sv['batch_id']}/undo", headers=H)
        assert undone.status_code == 200
        assert not note_file.exists()
        after_undo = c.get(f"/api/briefs/{bid}").json()
        assert after_undo["saved_uid"] is None and after_undo["saved_batch"] is None

        resaved = c.post(f"/api/briefs/{bid}/save", headers=H)
        assert resaved.status_code == 200 and not resaved.json().get("already_saved")
        assert (tmp_path / "Library" / "Notes" / resaved.json()["path"]).is_file()


def test_map_reduce_long_document(tmp_path, monkeypatch):
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json
        payload = json.loads(req.content)
        prompt = payload["messages"][-1]["content"]
        calls.append(prompt)
        if "Synthesize them into ONE cohesive" in prompt:
            out = "## Overview\nCombined study guide covering WACC and CAPM.\n\n## Formulas, Rules & Methods\n- WACC = E/V * Re + D/V * Rd * (1 - T)\n"
        else:
            out = "- Key formula: WACC = E/V * Re + D/V * Rd * (1 - T)"
        return httpx.Response(200, json={"choices": [{"message": {"content": out}, "finish_reason": "stop"}]})

    app, mock_cls = _make_app(tmp_path, handler)
    monkeypatch.setattr("sage_os_hub.knowledge.summarize.httpx.AsyncClient", mock_cls)

    # Build a multi-section document exceeding SINGLE_PASS_CHARS (~24k chars across 3 chapters)
    long_doc = "\n\n".join(
        f"# Chapter {i}: Corporate Valuation Part {i}\n" + (f"WACC and discounted cash flow analysis section {i}. " * 160)
        for i in range(1, 4)
    ).encode("utf-8")

    with TestClient(app, base_url="http://127.0.0.1") as c:
        up = c.post("/api/bookshelf/files?name=valuation_notes.md", content=long_doc, headers=H)
        assert up.status_code == 200

        start = c.post("/api/briefs", json={"source": "library", "path": "valuation_notes.md", "style": "study",
                                            "provider": "mock", "model": "mock-4b"}, headers=H)
        assert start.status_code == 200
        bid = start.json()["id"]
        job = _wait_done(c, bid)
        assert job["status"] == "done"
        assert job["chunks_total"] >= 2
        assert job["chunks_done"] == job["chunks_total"]
        # At least N map calls + 1 reduce call
        assert len(calls) == job["chunks_total"] + 1
        assert "WACC" in job["markdown"]


def test_save_screens_secrets(tmp_path, monkeypatch):
    def handler(req: httpx.Request) -> httpx.Response:
        # Fake AWS key pattern that screen.py flags
        reply = "## Summary\nLeaked key AKIAIOSFODNN7EXAMPLE in doc."
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}, "finish_reason": "stop"}]})

    app, mock_cls = _make_app(tmp_path, handler)
    monkeypatch.setattr("sage_os_hub.knowledge.summarize.httpx.AsyncClient", mock_cls)

    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.post("/api/bookshelf/files?name=creds.md", content=b"Some config text here for testing.", headers=H)
        start = c.post("/api/briefs", json={"source": "library", "path": "creds.md", "style": "executive",
                                            "provider": "mock", "model": "mock-4b"}, headers=H)
        bid = start.json()["id"]
        job = _wait_done(c, bid)
        assert job["status"] == "done"

        sv = c.post(f"/api/briefs/{bid}/save", headers=H)
        assert sv.status_code == 409
        assert not (tmp_path / "Library" / "Notes" / "Summaries").exists()


def test_styles_endpoint_and_missing_doc(tmp_path):
    app, _ = _make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        r = c.get("/api/briefs")
        assert r.status_code == 200
        assert set(r.json()["styles"]) == set(STYLES)

        miss = c.post("/api/briefs", json={"source": "library", "path": "nope.pdf", "style": "executive",
                                           "provider": "mock", "model": "mock-4b"}, headers=H)
        assert miss.status_code == 404
