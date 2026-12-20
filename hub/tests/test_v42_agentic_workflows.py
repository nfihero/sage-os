"""v0.42.0 (D58) tests: AI-Guided Workflow Designer, real multi-step tool-calling swarms,
SSRF-safe public web fetch guardrails, and recurring local schedules."""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.swarms import _validate_public_https_url

H = {"X-Sage-OS": "1"}


def _make_app(tmp_path: Path, handler=None, with_provider: bool = True):
    cfg = Config(
        data_dir=tmp_path / "data",
        library=tmp_path / "Library",
        hermes_home=tmp_path / "hermes",
        claude_enabled=False,
        hermes_profiles=[],
        engine_enabled=False,
        model_providers=(
            [{"id": "mock", "label": "Mock Local", "base_url": "http://mock.local/v1", "kind": "local", "models": ["mock-4b"]}]
            if with_provider else []
        ),
    )
    app = create_app(cfg, start_adapters=False)
    if handler is None:
        return app, None
    transport = httpx.MockTransport(handler)
    orig = httpx.AsyncClient

    class MockClient(orig):
        def __init__(self, *a, **kw):
            kw["transport"] = transport
            super().__init__(*a, **kw)

    return app, MockClient


def test_ai_workflow_designer_questions_then_plan_and_fallback(tmp_path, monkeypatch):
    turn_idx = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        turn_idx["n"] += 1
        n = turn_idx["n"]
        if n == 1:
            content = json.dumps({
                "mode": "questions",
                "questions": ["Which sector or tickers should it monitor?", "Daily or weekly cadence?"],
                "draft_note": "Two quick details so I can set the right schedule and prompts.",
            })
        elif n == 2:
            content = json.dumps({
                "mode": "plan",
                "summary": "A 2-agent semiconductor earnings tracker running weekly.",
                "swarm": {
                    "name": "Weekly Semi Earnings Brief",
                    "description": "Reads uploaded 10-Q/10-K filings and Bookshelf notes to draft a weekly semiconductor memo.",
                    "folder": "Research/Semis",
                    "tools": ["bookshelf", "files"],
                    "schedule": "weekly",
                    "default_goal": "Summarize latest semiconductor filings and key margin drivers.",
                    "agents": [
                        {"name": "Filing Scout", "role": "Searches files & extracts metrics", "prompt": "Search files for semiconductor revenue and margin figures."},
                        {"name": "Memo Writer", "role": "Drafts cited weekly memo", "prompt": "Synthesize findings into a clean weekly memo with citations."},
                    ],
                },
            })
        else:
            # Simulate a tiny 3B model that outputs messy plain prose instead of JSON
            content = "Sure! I think you should search your notes and summarize them weekly."
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    app, mock_cls = _make_app(tmp_path, handler)
    monkeypatch.setattr("sage_os_hub.swarms.httpx.AsyncClient", mock_cls)

    with TestClient(app, base_url="http://127.0.0.1") as c:
        # Turn 1: brief vague goal -> clarifying questions
        r1 = c.post("/api/swarms/design", json={"goal": "Track earnings", "provider": "mock", "model": "mock-4b"}, headers=H)
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["mode"] == "questions"
        assert len(d1["questions"]) == 2

        # Turn 2: answer questions -> structured workflow blueprint
        r2 = c.post(
            "/api/swarms/design",
            json={
                "goal": "Track earnings",
                "conversation": [
                    {"role": "assistant", "content": "Which sector and cadence?"},
                    {"role": "user", "content": "Semiconductors, weekly every Monday."},
                ],
                "provider": "mock",
                "model": "mock-4b",
            },
            headers=H,
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["mode"] == "plan"
        assert d2["swarm"]["name"] == "Weekly Semi Earnings Brief"
        assert d2["swarm"]["schedule"] == "weekly"
        assert d2["swarm"]["folder"] == "Research/Semis"
        assert len(d2["swarm"]["agents"]) == 2

        # Turn 3: messy micro-model prose -> deterministic fallback still returns runnable workflow
        r3 = c.post("/api/swarms/design", json={"goal": "Build a weekly valuation checklist from my finance PDFs", "provider": "mock", "model": "mock-4b"}, headers=H)
        assert r3.status_code == 200, r3.text
        d3 = r3.json()
        assert d3["mode"] == "plan"
        assert d3["swarm"]["schedule"] == "weekly"
        assert len(d3["swarm"]["agents"]) == 2


def test_tool_calling_swarm_executes_tools_and_proposes_to_inbox(tmp_path, monkeypatch):
    call_num = {"n": 0}
    seen_tool_results: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        call_num["n"] += 1
        payload = json.loads(req.content)
        msgs = payload["messages"]
        if len(msgs) >= 4:
            seen_tool_results.append(msgs[-1]["content"])

        if call_num["n"] == 1:
            # Agent 1 Turn 1: call search_files
            reply = json.dumps({"tool": "search_files", "args": {"query": "EBITDA"}})
        elif call_num["n"] == 2:
            # Agent 1 Turn 2: call read_file on the discovered file
            reply = json.dumps({"tool": "read_file", "args": {"source": "library", "path": "acme_q4.md"}})
        elif call_num["n"] == 3:
            # Agent 1 Final answer
            reply = "Extracted from acme_q4.md: Q4 EBITDA was $19.4M (29.5% margin) on $65.8M revenue."
        else:
            # Agent 2 Final answer -> proposed to Bookshelf Inbox
            reply = "# Acme Q4 Memo\n\n- **Revenue:** $65.8M (`library/acme_q4.md`)\n- **EBITDA:** $19.4M (29.5% margin)\n"
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    app, mock_cls = _make_app(tmp_path, handler)
    monkeypatch.setattr("sage_os_hub.swarms.httpx.AsyncClient", mock_cls)

    with TestClient(app, base_url="http://127.0.0.1") as c:
        up = c.post(
            "/api/bookshelf/files?name=acme_q4.md",
            content=b"# Acme Q4 Earnings\nRevenue reached $65.8M and adjusted EBITDA hit $19.4M (29.5% margin).\n",
            headers=H,
        )
        assert up.status_code == 200

        sw = c.post(
            "/api/swarms",
            json={
                "name": "Q4 Filing Checker",
                "description": "Searches Bookshelf files using tools and writes a cited brief.",
                "template": "custom",
                "config": {"folder": "Research", "tools": ["bookshelf", "files"]},
                "agents": [
                    {"name": "Evidence Agent", "role": "Searches & reads files", "prompt": "Find exact EBITDA figures."},
                    {"name": "Brief Writer", "role": "Writes cited summary", "prompt": "Write a crisp cited markdown brief."},
                ],
            },
            headers=H,
        )
        assert sw.status_code == 200, sw.text
        sid = sw.json()["id"]

        run_r = c.post(
            f"/api/swarms/{sid}/run",
            json={"provider": "mock", "model": "mock-4b", "input": {"goal": "Summarize Acme Q4 EBITDA"}},
            headers=H,
        )
        assert run_r.status_code == 200, run_r.text
        rid = run_r.json()["id"]

        deadline = time.time() + 10
        run = run_r.json()
        while time.time() < deadline and run["status"] == "running":
            time.sleep(0.05)
            run = c.get(f"/api/swarms/runs/{rid}").json()

        assert run["status"] == "done", run
        step0 = run["steps"][0]
        assert len(step0["tool_calls"]) == 2
        assert step0["tool_calls"][0]["tool"] == "search_files"
        assert step0["tool_calls"][0]["ok"] is True
        assert step0["tool_calls"][1]["tool"] == "read_file"
        assert step0["tool_calls"][1]["ok"] is True
        assert any("$19.4M" in res for res in seen_tool_results)
        assert run["results"]["proposal_id"] is not None


def test_ssrf_guard_blocks_private_and_non_https_urls():
    bad_urls = [
        "http://example.com",
        "file:///etc/passwd",
        "https://localhost:8787/api/ais",
        "https://127.0.0.1/secret",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/internal",
        "https://192.168.1.1/router",
        "https://user:pass@example.com/",
        "https://myprinter.local/status",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError):
            _validate_public_https_url(bad)


def test_recurring_local_schedules_due_logic_and_endpoint(tmp_path):
    app, _ = _make_app(tmp_path, with_provider=True)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        sw = c.post(
            "/api/swarms",
            json={
                "name": "Morning Finance Digest",
                "description": "Daily morning review",
                "template": "custom",
                "agents": [{"name": "Analyst", "role": "Briefs", "prompt": "Write morning brief."}],
            },
            headers=H,
        ).json()
        sid = sw["id"]

        # Schedule daily at 08:00
        upd = c.post(
            f"/api/swarms/{sid}/schedule",
            json={"schedule": "daily", "hour": 8, "default_goal": "Morning check", "provider": "mock", "model": "mock-4b"},
            headers=H,
        )
        assert upd.status_code == 200
        assert upd.json()["config"]["schedule"] == "daily"
        assert upd.json()["config"]["schedule_hour"] == 8

        engine = app.state.hub.swarms
        t_730 = dt.datetime(2026, 12, 21, 7, 30).timestamp()    # Monday 07:30 -> before 08:00
        t_900 = dt.datetime(2026, 12, 21, 9, 0).timestamp()     # Monday 09:00 -> due
        t_1100 = dt.datetime(2026, 12, 21, 11, 0).timestamp()   # Monday 11:00 -> already ran today
        t_next = dt.datetime(2026, 12, 22, 8, 15).timestamp()   # Tuesday 08:15 -> due again

        assert [s["id"] for s in engine.due_scheduled_swarms(t_730)] == []
        assert [s["id"] for s in engine.due_scheduled_swarms(t_900)] == [sid]
        engine.mark_scheduled_run(sid, t_900)
        assert [s["id"] for s in engine.due_scheduled_swarms(t_1100)] == []
        assert [s["id"] for s in engine.due_scheduled_swarms(t_next)] == [sid]

        # Weekly on Wednesday (weekday=2) at 09:00
        c.post(f"/api/swarms/{sid}/schedule", json={"schedule": "weekly", "hour": 9, "day_of_week": 2}, headers=H)
        t_tue = dt.datetime(2026, 12, 22, 10, 0).timestamp()    # Tuesday -> not due
        t_wed = dt.datetime(2026, 12, 23, 9, 30).timestamp()    # Wednesday -> not due yet (< 6 days from Monday mark)
        t_next_wed = dt.datetime(2026, 12, 30, 9, 30).timestamp()
        assert [s["id"] for s in engine.due_scheduled_swarms(t_tue)] == []
        assert [s["id"] for s in engine.due_scheduled_swarms(t_wed)] == []
        assert [s["id"] for s in engine.due_scheduled_swarms(t_next_wed)] == [sid]
