"""Tests for v0.39.0 (D55): Personal Agents & Task Swarms Studio, 2027 Internship Scout & Applier,
SSRF-safe ATS board parsing, Inbox application approval cards, and Bookshelf filing."""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.connectors.models import ModelProvider
from sage_os_hub.knowledge.sources import SourceSpec
from sage_os_hub.swarms import parse_board_spec, parse_manual_jobs

H = {"X-Sage-OS": "1"}


def test_parse_board_spec_ssrf_safe():
    assert parse_board_spec("greenhouse:stripe") == ("greenhouse", "stripe")
    assert parse_board_spec("https://boards.greenhouse.io/databricks") == ("greenhouse", "databricks")
    assert parse_board_spec("https://jobs.lever.co/palantir") == ("lever", "palantir")
    assert parse_board_spec("https://jobs.ashbyhq.com/ramp") == ("ashby", "ramp")
    # Reject arbitrary hosts, traversal, and invalid ATS names
    assert parse_board_spec("http://127.0.0.1:8787/admin") is None
    assert parse_board_spec("https://evil.example.com/jobs") is None
    assert parse_board_spec("greenhouse:../etc/passwd") is None
    assert parse_board_spec("workday:goldman") is None


def test_parse_manual_jobs():
    jobs = parse_manual_jobs("Goldman Sachs | 2027 Summer Finance Intern | https://careers.gs.com/1 | Corporate finance")
    assert len(jobs) == 1
    assert jobs[0]["company"] == "Goldman Sachs"
    assert jobs[0]["role"] == "2027 Summer Finance Intern"
    assert jobs[0]["url"] == "https://careers.gs.com/1"


def test_swarm_crud_and_local_first_guard(tmp_path: Path):
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=False)
    app = create_app(cfg)
    hub = app.state.hub
    hub.providers["openai"] = ModelProvider("openai", "ChatGPT", "http://127.0.0.1:9999/v1", "cloud", "key", lambda: "sk-test")

    with TestClient(app, base_url="http://127.0.0.1:8787") as client:
        r = client.get("/api/swarms")
        assert r.status_code == 200
        ids = [s["id"] for s in r.json()["swarms"]]
        assert "tpl_internship_2027" in ids
        assert "tpl_filing_deepdive" in ids

        # Create & delete a custom swarm
        c = client.post("/api/swarms", json={
            "name": "Equity Pitch Swarm",
            "description": "Checks 10-K numbers and builds a bull/bear thesis.",
            "template": "custom",
            "agents": [{"name": "Analyst", "role": "Numbers", "prompt": "Extract revenue and EBITDA."}],
        }, headers=H)
        assert c.status_code == 200
        sid = c.json()["id"]
        assert client.post(f"/api/swarms/{sid}/delete", headers=H).status_code == 200
        # Built-in cannot be deleted
        assert client.post("/api/swarms/tpl_internship_2027/delete", headers=H).status_code == 400

        # Local-first guard: running without a model never silently routes to cloud OpenAI
        with patch.object(hub.providers["openai"], "models", return_value=[{"id": "gpt-4o-mini"}]):
            run_r = client.post("/api/swarms/tpl_internship_2027/run", json={"input": {}}, headers=H)
            assert run_r.status_code == 400
            assert "No model is chosen" in run_r.json()["detail"]


def test_internship_swarm_drafts_inbox_card_and_files_on_approval(tmp_path: Path):
    """End-to-end: resume & transcript -> Internship Scout swarm -> filled-out Inbox card -> Approve -> Bookshelf note + Tracker."""
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes", hermes_profiles=[], claude_enabled=False)
    app = create_app(cfg)
    hub = app.state.hub

    # Seed candidate resume & transcript in Sources
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "resume.txt").write_text("Alex Rivera - B.S. Finance (Class of 2028), GPA 3.85. Valuation, DCF, Excel, Python.", encoding="utf-8")
    (docs / "transcript.txt").write_text("Coursework: Corporate Finance A, Financial Accounting A, Investments A-.", encoding="utf-8")
    hub.sources.specs["docs"] = SourceSpec("docs", docs)
    hub.sources.sync("docs")

    # Configure a local mock provider
    hub.providers["local_mock"] = ModelProvider("local_mock", "Local Mock", "http://127.0.0.1:9999/v1", "local", "", lambda: None)

    replies = [
        (json.dumps({
            "full_name": "Alex Rivera",
            "university": "State University",
            "major": "Finance",
            "gpa": "3.85",
            "graduation": "May 2028",
            "key_skills": ["DCF", "Financial Modeling", "Python"],
            "coursework": ["Corporate Finance", "Financial Accounting"],
        }), "Extracted candidate details from resume.txt and transcript.txt."),
        (json.dumps([
            {"idx": 0, "fit_score": 92, "fit_reason": "Strong 3.85 Finance GPA and DCF/Corporate Finance coursework match the role."}
        ]), "Ranked Goldman Sachs 2027 Summer Finance Intern highest."),
        (json.dumps({
            "fields": {
                "Full Name": "Alex Rivera",
                "University": "State University",
                "Major": "Finance",
                "GPA": "3.85",
                "Expected Graduation": "May 2028",
                "Why This Company": "Excited to apply DCF and corporate finance coursework on the treasury team.",
            },
            "cover_letter": "Dear Hiring Team,\n\nAs a Finance student (3.85 GPA) with Corporate Finance and Financial Accounting coursework, I am excited to apply for the 2027 Summer Finance Intern role.",
        }), "Drafted tailored application packet."),
    ]
    mock_complete = AsyncMock(side_effect=replies)

    with patch.object(hub.swarms, "_complete", mock_complete):
        with TestClient(app, base_url="http://127.0.0.1:8787") as client:
            r = client.post(
                "/api/swarms/tpl_internship_2027/run",
                json={
                    "provider": "local_mock",
                    "model": "qwen-3-5-4b",
                    "input": {
                        "offline_only": True,
                        "manual_jobs": "Goldman Sachs | 2027 Summer Finance Intern | https://careers.gs.com/2027 | Corporate finance & DCF modeling",
                        "max_apps": 1,
                    },
                },
                headers=H,
            )
            assert r.status_code == 200, r.text
            rid = r.json()["id"]

            # Wait for background swarm run to finish
            deadline = time.time() + 10
            run = None
            while time.time() < deadline:
                run = client.get(f"/api/swarms/runs/{rid}").json()
                if run["status"] != "running":
                    break
                time.sleep(0.05)
            assert run and run["status"] == "done", run
            assert len(run["results"]["applications"]) == 1

            # Verify filled-out application card appeared in Inbox
            inbox_items = [it for it in hub.inbox.items() if it["source"] == "swarm"]
            assert len(inbox_items) == 1
            card = inbox_items[0]
            assert card["context"]["company"] == "Goldman Sachs"
            assert card["context"]["fields"]["GPA"] == "3.85"
            assert "Finance student" in card["context"]["cover_letter"]

            # Approve in Inbox -> files into Bookshelf Applications/ and updates tracker
            dec = client.post(f"/api/inbox/{card['id']}", json={"choice": "approve", "note": "Looks great"}, headers=H)
            assert dec.status_code == 200, dec.text

            snap = client.get("/api/swarms").json()
            app_row = snap["applications"][0]
            assert app_row["status"] == "approved"
            assert app_row["note_uid"] is not None
            notes = list((hub.vault.root / "Applications").glob("*.md"))
            assert len(notes) == 1
            assert "Goldman Sachs" in notes[0].read_text(encoding="utf-8")

            # Mark submitted -> confirmed in Tracker
            s1 = client.post(f"/api/swarms/applications/{app_row['id']}/status", json={"status": "submitted"}, headers=H)
            assert s1.status_code == 200 and s1.json()["status"] == "submitted"
            s2 = client.post(f"/api/swarms/applications/{app_row['id']}/status", json={"status": "confirmed"}, headers=H)
            assert s2.status_code == 200 and s2.json()["status"] == "confirmed"
