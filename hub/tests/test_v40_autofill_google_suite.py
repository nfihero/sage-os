"""Tests for v0.40.0 (D56): Default-browser auto-fill, Google Suite OAuth + Gmail confirmation watcher,
Workday Fortune 500 boards, saved candidate profile, and Drive/Bookshelf agent skills."""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from sage_os_hub.app import create_app
from sage_os_hub.browser_fill import normalize_applicant_fields, validate_public_url
from sage_os_hub.config import Config
from sage_os_hub.knowledge import gdrive, gmail
from sage_os_hub.swarms import parse_board_spec

H = {"X-Sage-OS": "1"}


def _make_app(tmp_path: Path):
    cfg = Config(data_dir=tmp_path / "data", hermes_home=tmp_path / "hermes")
    app = create_app(cfg, start_adapters=False)
    return app, TestClient(app, base_url="http://127.0.0.1:8787")


def test_browser_autofill_url_guard_and_field_normalization():
    assert validate_public_url("https://boards.greenhouse.io/stripe/jobs/123") == "https://boards.greenhouse.io/stripe/jobs/123"
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "http://127.0.0.1:8787/api", "http://localhost/x", "http://10.0.0.5/admin"):
        with pytest.raises(ValueError):
            validate_public_url(bad)
    norm = normalize_applicant_fields(
        {"Full Name": "Alex Rivera", "Email": "alex@example.edu", "Phone": "[Confirm]"},
        cover_letter="Dear Hiring Team...",
    )
    assert norm["First Name"] == "Alex" and norm["Last Name"] == "Rivera"
    assert norm["Email"] == "alex@example.edu" and "Phone" not in norm
    assert norm["Cover Letter"].startswith("Dear Hiring Team")


def test_workday_board_spec_parsing_is_ssrf_safe():
    assert parse_board_spec("workday:blackrock:wd1:BlackRock_Professional") == ("workday", "blackrock:wd1:BlackRock_Professional")
    assert parse_board_spec("https://mastercard.wd1.myworkdayjobs.com/en-US/CorporateCareers") == ("workday", "mastercard:wd1:CorporateCareers")
    assert parse_board_spec("workday:evil:wd99:site") is None
    assert parse_board_spec("https://127.0.0.1/myworkdayjobs.com/site") is None


def test_google_suite_client_upload_gmail_scope_and_folders_property(tmp_path, monkeypatch):
    app, client = _make_app(tmp_path)
    with client:
        # Initially unconfigured (ensure env vars don't interfere)
        monkeypatch.delenv("SAGE_OS_GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("SAGE_OS_GOOGLE_CLIENT_SECRET", raising=False)
        st = client.get("/api/google").json()
        assert st["configured"] is False

        # Reject invalid JSON / missing googleusercontent client_id
        assert client.post("/api/google/client", json={"json_text": "not valid json here at all"}, headers=H).status_code == 400
        assert client.post("/api/google/client", json={"json_text": json.dumps({"installed": {"client_id": "bad", "client_secret": "sec"}})}, headers=H).status_code == 400

        # Valid Desktop OAuth JSON saves cleanly and never returns client_secret
        good = json.dumps({"installed": {"client_id": "12345.apps.googleusercontent.com", "client_secret": "GOCSPX-secret-val"}})
        r = client.post("/api/google/client", json={"json_text": good}, headers=H)
        assert r.status_code == 200
        assert r.json()["configured"] is True and r.json()["client_source"] == "local"
        assert "GOCSPX-secret-val" not in r.text

        # Default connect requests Drive + Gmail read-only scopes
        url = client.post("/api/google/connect", json={"include_gmail": True}, headers=H).json()["url"]
        q = parse_qs(urlparse(url).query)
        scopes = q["scope"][0].split()
        assert gdrive.SCOPE in scopes and gdrive.SCOPE_GMAIL in scopes

        # Finish OAuth -> connected property works on /api/google/folders (regression for bool-not-callable bug)
        def fake_post(u, data=None, timeout=None):
            return httpx.Response(200, json={
                "access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600,
                "scope": f"{gdrive.SCOPE} {gdrive.SCOPE_GMAIL}",
            })

        def fake_get(u, params=None, headers=None, timeout=None):
            if u.endswith("/about"):
                return httpx.Response(200, json={"user": {"emailAddress": "student@example.edu"}})
            if u.endswith("/files"):
                return httpx.Response(200, json={"files": [{"id": "F_SKILLS", "name": "Skills"}]})
            return httpx.Response(404)

        monkeypatch.setattr(gdrive.httpx, "post", fake_post)
        monkeypatch.setattr(gdrive.httpx, "get", fake_get)
        cb = client.get(f"/api/google/callback?state={q['state'][0]}&code=AUTH_CODE")
        assert cb.status_code == 200 and "Drive & Gmail" in cb.text
        st2 = client.get("/api/google").json()
        assert st2["connected"] is True and st2["gmail_connected"] is True

        fl = client.get("/api/google/folders")
        assert fl.status_code == 200
        assert fl.json()["folders"] == [{"id": "F_SKILLS", "name": "Skills", "path": "My Drive/Skills"}]


def test_gmail_watcher_flags_confirmation_and_updates_tracker(tmp_path, monkeypatch):
    app, client = _make_app(tmp_path)
    with client:
        hub = app.state.hub
        # Seed a tracked submitted application for Stripe
        now = time.time()
        with hub.store.lock:
            hub.store.db.execute(
                "INSERT INTO job_applications(id, run_id, company, role, location, url, fit_score, fit_reason, "
                "fields_json, cover_letter, status, note_uid, batch_id, created, updated) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("app_stripe_1", "run_1", "Stripe", "2027 Summer Finance Intern", "NYC",
                 "https://boards.greenhouse.io/stripe/jobs/1", 92, "Strong match",
                 json.dumps({"Full Name": "Alex Rivera"}), "Cover letter", "submitted", None, None, now, now),
            )
            hub.store.db.commit()

        # Pretend Google Suite with Gmail read-only is connected
        monkeypatch.setattr(type(hub.drive), "gmail_connected", property(lambda self: True))
        monkeypatch.setattr(hub.drive, "access_token", lambda: "FAKE_TOKEN")

        def mock_gmail(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/users/me/messages"):
                return httpx.Response(200, json={"messages": [{"id": "MSG_1", "threadId": "THR_1"}]})
            if request.url.path.endswith("/users/me/messages/MSG_1"):
                return httpx.Response(200, json={
                    "id": "MSG_1", "threadId": "THR_1", "internalDate": str(int(now * 1000)),
                    "snippet": "Thank you for applying to Stripe! We received your application for 2027 Summer Finance Intern.",
                    "payload": {"headers": [
                        {"name": "Subject", "value": "Thank you for applying to Stripe"},
                        {"name": "From", "value": "Stripe Recruiting <jobs@stripe.com>"},
                    ]},
                })
            return httpx.Response(404)

        real_client = httpx.Client
        monkeypatch.setattr(gmail.httpx, "Client", lambda **kw: real_client(**{**kw, "transport": httpx.MockTransport(mock_gmail)}))

        r = client.post("/api/google/gmail/sync", headers=H)
        assert r.status_code == 200
        body = r.json()
        assert len(body["new_matches"]) == 1
        assert body["new_matches"][0]["kind"] == "confirmed"
        # Application status advanced to confirmed & Inbox alert card created
        assert hub.swarms.get_application("app_stripe_1")["status"] == "confirmed"
        assert any(it["source"] == "gmail" and "Stripe" in it["title"] for it in hub.inbox.items())
        # Second sync deduplicates
        r2 = client.post("/api/google/gmail/sync", headers=H).json()
        assert r2["new_matches"] == []


def test_profile_drive_skills_and_approval_gated_autofill(tmp_path, monkeypatch):
    app, client = _make_app(tmp_path)
    with client:
        hub = app.state.hub
        # Save candidate profile
        pr = client.post("/api/swarms/profile", json={"profile": {
            "full_name": "Alex Rivera", "email": "alex@example.edu", "gpa": "3.9",
        }}, headers=H)
        assert pr.status_code == 200 and pr.json()["full_name"] == "Alex Rivera"
        assert client.get("/api/swarms/profile").json()["email"] == "alex@example.edu"

        # Put a skill markdown file in Library/Files/Skills/SKILL.md -> discovered automatically
        skill_dir = hub.cfg.library / "Files" / "Skills" / "finance-pitch"
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text("# Finance Pitch Skill\nAlways include EV/EBITDA comps.", encoding="utf-8")
        sk = client.get("/api/swarms/skills").json()["skills"]
        assert any(s["title"] == "finance-pitch" for s in sk)

        # Insert pending application -> autofill MUST refuse before Inbox approval
        now = time.time()
        with hub.store.lock:
            hub.store.db.execute(
                "INSERT INTO job_applications(id, run_id, company, role, location, url, fit_score, fit_reason, "
                "fields_json, cover_letter, status, note_uid, batch_id, created, updated) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("app_pending", "run_1", "BlackRock", "2027 Summer Analyst", "NYC",
                 "https://blackrock.wd1.myworkdayjobs.com/BlackRock_Professional/job/1", 90, "Fit",
                 json.dumps({"Full Name": "[Confirm]"}), "Letter", "pending_approval", None, None, now, now),
            )
            hub.store.db.commit()

        assert client.post("/api/swarms/applications/app_pending/autofill", headers=H).status_code == 400

        # Approve application -> autofill calls BrowserAutoFiller with merged profile fields
        hub.swarms.update_application_status("app_pending", "approved")
        called = {}

        async def fake_fill(**kw):
            called.update(kw)
            return {"ok": True, "mode": "cdp_autofill", "browser": "Google Chrome", "url": kw["url"],
                    "filled": ["Full Name", "Email"], "skipped": [], "resume_attached": False, "message": "Filled 2 fields."}

        monkeypatch.setattr(hub.browser_filler, "fill_application", fake_fill)
        af = client.post("/api/swarms/applications/app_pending/autofill", headers=H)
        assert af.status_code == 200 and af.json()["browser"] == "Google Chrome"
        assert called["fields"]["Full Name"] == "Alex Rivera" and called["fields"]["Email"] == "alex@example.edu"


def test_claude_default_workspace_never_fails_on_missing_hermes_folder(tmp_path):
    """Fresh Macs/PCs without ~/hermes-workspace can start a Claude Code chat immediately (v0.40.1)."""
    cfg = Config(data_dir=tmp_path / "fresh_data", hermes_home=tmp_path / "no_hermes", claude_enabled=True)
    assert all("hermes-workspace" not in w or Path(w).is_dir() for w in cfg.claude_workspaces)
    app = create_app(cfg, start_adapters=False)
    with TestClient(app, base_url="http://127.0.0.1:8787"):
        hub = app.state.hub
        row = hub.agents["claude"].create("First Claude chat", None, None)
        assert row["cwd"] and Path(row["cwd"]).is_dir()


def test_sources_files_listing_and_direct_job_url_inspector(tmp_path, monkeypatch):
    app, client = _make_app(tmp_path)
    with client:
        # Upload a resume and recommendation letter -> visible immediately in /api/sources/files and total_files
        r1 = client.post("/api/bookshelf/files?name=Resume.txt", content=b"Alex Rivera\nBS Finance\nBuilt SQL pipeline", headers=H)
        r2 = client.post("/api/bookshelf/files?name=Recommendation_Letter.txt", content=b"Strongly recommend Alex for data analytics.", headers=H)
        assert r1.status_code == 200 and r2.status_code == 200
        files = client.get("/api/sources/files").json()["files"]
        names = {f["title"] for f in files}
        assert "Resume.txt" in names and "Recommendation_Letter.txt" in names
        assert client.get("/api/sources").json()["total_files"] >= 2

        # _load_attached_docs reads full text and auto-detects resume path
        hub = app.state.hub
        txt, res_path = hub.swarms._load_attached_docs([
            {"source": "library", "path": "Resume.txt"},
            {"source": "library", "path": "Recommendation_Letter.txt"},
        ])
        assert "Built SQL pipeline" in txt and "Strongly recommend Alex" in txt
        assert res_path and res_path.endswith("Resume.txt")

        # Inspect direct Stripe job URL -> resolves Greenhouse job 8194291 + custom questions, excluding EEO
        from sage_os_hub import swarms as swarms_mod

        def mock_gh(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/boards/stripe/jobs/8194291":
                return httpx.Response(200, json={
                    "title": "Data Analyst, Intern",
                    "location": {"name": "New York, Seattle"},
                    "content": "<p>Analyze payments data using SQL and Python.</p>",
                    "questions": [
                        {"label": "When do you expect to complete your degree?", "required": True, "fields": [{"type": "input_text"}]},
                        {"label": "Tell us about a past data-related project", "required": True, "fields": [{"type": "textarea"}]},
                        {"label": "Gender identity", "required": False, "fields": [{"type": "multi_value_single_select"}]},
                    ],
                })
            return httpx.Response(404)

        real_client = httpx.Client
        monkeypatch.setattr(swarms_mod.httpx, "Client", lambda **kw: real_client(**{**kw, "transport": httpx.MockTransport(mock_gh)}))
        insp = client.post("/api/swarms/inspect-job", json={"url": "https://stripe.com/careers/apply/data-analyst-intern/8194291"}, headers=H)
        assert insp.status_code == 200
        j = insp.json()
        assert j["company"] == "Stripe" and j["role"] == "Data Analyst, Intern" and j["resolved"] is True
        labels = [q["label"] for q in j["questions"]]
        assert "Tell us about a past data-related project" in labels
        assert "Gender identity" not in labels

