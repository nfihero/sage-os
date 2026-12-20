"""Read-only Gmail Confirmation & Interview Watcher (DECISIONS D56).

Reuses the user's Google OAuth keychain token (gmail.readonly scope) to check ONLY for
application confirmations, online assessments, and interview invites matching companies
in the user's Application Tracker (`job_applications`).

Strict privacy guarantees:
  * Strictly read-only (`gmail.readonly`); never sends, drafts, modifies, or deletes mail.
  * Never downloads or indexes your full inbox — queries only targeted company names from
    your active `job_applications` rows over the last 60 days.
  * Matched message metadata is stored in a device-local table (`gmail_matches`, LOCAL in
    sync/manifest.py) and surfaces a clean Inbox alert card with a direct Gmail thread link.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from typing import Any

import httpx

from .gdrive import DriveError, GoogleDrive

log = logging.getLogger("sage_os.gmail")

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"

INTERVIEW_RE = re.compile(
    r"\b(interview|phone screen|hirevue|superday|first round|final round|schedule a call|coding challenge|online assessment|hackerrank|codesignal|pymetrics)\b",
    re.I,
)
CONFIRM_RE = re.compile(
    r"\b(thank you for applying|application received|we received your application|application confirmation|thanks for applying|successfully submitted|application to)\b",
    re.I,
)
REJECT_RE = re.compile(
    r"\b(not moving forward|other candidates|decided not to proceed|unable to offer|not selected|unfortunately)\b",
    re.I,
)


def classify_email(subject: str, snippet: str) -> str | None:
    """Classify an application-related email -> 'interview' | 'confirmed' | 'rejected' | None."""
    hay = f"{subject} {snippet}"
    if INTERVIEW_RE.search(hay):
        return "interview"
    if CONFIRM_RE.search(hay):
        return "confirmed"
    if REJECT_RE.search(hay):
        return "rejected"
    return None


def _header(headers: list[dict], name: str) -> str:
    low = name.lower()
    for h in headers or []:
        if str(h.get("name") or "").lower() == low:
            return str(h.get("value") or "").strip()
    return ""


class GmailWatcher:
    """Targeted read-only Gmail watcher for job application confirmations & interviews."""

    def __init__(self, drive: GoogleDrive, db: sqlite3.Connection, lock: threading.RLock, hub):
        self.drive = drive
        self.db = db
        self.lock = lock
        self.hub = hub
        self._last_sync: float | None = None
        self._last_error: str | None = None
        self._init_schema()

    def _init_schema(self) -> None:
        with self.lock:
            self.db.execute(
                """
                CREATE TABLE IF NOT EXISTS gmail_matches (
                    message_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    app_id TEXT NOT NULL,
                    company TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    snippet TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL,
                    received_ts REAL NOT NULL,
                    created REAL NOT NULL
                )
                """
            )
            self.db.commit()

    def matches_for_app(self, app_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT message_id, thread_id, app_id, company, subject, sender, snippet, kind, received_ts, created "
                "FROM gmail_matches WHERE app_id = ? ORDER BY received_ts DESC LIMIT 10",
                (app_id,),
            ).fetchall()
        return [
            {
                "message_id": r[0], "thread_id": r[1], "app_id": r[2], "company": r[3],
                "subject": r[4], "sender": r[5], "snippet": r[6], "kind": r[7],
                "received_ts": r[8], "created": r[9],
                "url": f"https://mail.google.com/mail/u/0/#inbox/{r[1]}",
            }
            for r in rows
        ]

    def all_matches(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT message_id, thread_id, app_id, company, subject, sender, snippet, kind, received_ts, created "
                "FROM gmail_matches ORDER BY received_ts DESC LIMIT 50"
            ).fetchall()
        return [
            {
                "message_id": r[0], "thread_id": r[1], "app_id": r[2], "company": r[3],
                "subject": r[4], "sender": r[5], "snippet": r[6], "kind": r[7],
                "received_ts": r[8], "created": r[9],
                "url": f"https://mail.google.com/mail/u/0/#inbox/{r[1]}",
            }
            for r in rows
        ]

    @property
    def enabled(self) -> bool:
        return bool(self.drive.gmail_connected)

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "last_sync": self._last_sync,
            "last_error": self._last_error,
            "matches": len(self.all_matches()),
        }

    def search_messages(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Read-only Gmail metadata search for tool-calling personal agents (D58). Never writes or sends mail."""
        if not self.drive.gmail_connected:
            raise DriveError("Gmail read-only access isn't enabled yet.")
        q = (query or "").strip()[:300]
        if not q:
            return []
        token = self.drive.access_token()
        headers = {"Authorization": f"Bearer {token}"}
        out: list[dict[str, Any]] = []
        lim = max(1, min(10, int(limit)))
        with httpx.Client(timeout=httpx.Timeout(10.0, read=15.0), headers=headers) as client:
            r = client.get(f"{GMAIL_API}/messages", params={"q": q, "maxResults": lim})
            if r.status_code != 200:
                return []
            for ref in (r.json().get("messages") or [])[:lim]:
                mid = str(ref.get("id") or "")
                if not mid:
                    continue
                mr = client.get(
                    f"{GMAIL_API}/messages/{mid}",
                    params={"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]},
                )
                if mr.status_code != 200:
                    continue
                data = mr.json()
                hdrs = (data.get("payload") or {}).get("headers") or []
                tid = str(data.get("threadId") or mid)
                out.append({
                    "id": mid,
                    "subject": _header(hdrs, "Subject")[:240],
                    "sender": _header(hdrs, "From")[:200],
                    "date": _header(hdrs, "Date")[:100],
                    "snippet": str(data.get("snippet") or "")[:300],
                    "url": f"https://mail.google.com/mail/u/0/#all/{tid}",
                })
        return out

    def sync_now(self) -> dict[str, Any]:
        """Check Gmail (read-only) for confirmations/interviews matching tracked job applications."""
        if not self.drive.gmail_connected:
            raise DriveError("Gmail read-only access isn't enabled yet. Reconnect Google Suite with Gmail enabled.")
        swarms = getattr(self.hub, "swarms", None)
        if not swarms:
            return {"checked": 0, "new_matches": []}
        apps = [a for a in swarms.list_applications(limit=40) if a["status"] != "rejected"]
        if not apps:
            self._last_sync = time.time()
            self._last_error = None
            return {"checked": 0, "new_matches": []}

        token = self.drive.access_token()
        headers = {"Authorization": f"Bearer {token}"}
        new_matches: list[dict[str, Any]] = []
        seen_companies: set[str] = set()

        with httpx.Client(timeout=httpx.Timeout(10.0, read=20.0), headers=headers) as client:
            for app_row in apps:
                company = (app_row.get("company") or "").strip()
                if not company or company.lower() == "target company":
                    continue
                comp_key = company.lower()
                if comp_key in seen_companies:
                    continue
                seen_companies.add(comp_key)
                safe_co = company.replace('"', "")
                q = f'"{safe_co}" (application OR applying OR interview OR assessment OR "thank you" OR received) newer_than:60d'
                r = client.get(f"{GMAIL_API}/messages", params={"q": q, "maxResults": 5})
                if r.status_code == 403:
                    self._last_error = "Gmail read-only permission not granted. Reconnect Google Suite with Gmail enabled."
                    raise DriveError(self._last_error)
                if r.status_code != 200:
                    continue
                for ref in (r.json().get("messages") or [])[:5]:
                    mid = str(ref.get("id") or "")
                    if not mid:
                        continue
                    with self.lock:
                        exists = self.db.execute("SELECT 1 FROM gmail_matches WHERE message_id = ?", (mid,)).fetchone()
                    if exists:
                        continue
                    mr = client.get(
                        f"{GMAIL_API}/messages/{mid}",
                        params={"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]},
                    )
                    if mr.status_code != 200:
                        continue
                    payload = mr.json()
                    hdrs = (payload.get("payload") or {}).get("headers") or []
                    subj = _header(hdrs, "Subject")[:240]
                    sender = _header(hdrs, "From")[:180]
                    snippet = str(payload.get("snippet") or "")[:400]
                    thread_id = str(payload.get("threadId") or mid)
                    kind = classify_email(subj, snippet)
                    if not kind:
                        continue
                    internal_ms = int(payload.get("internalDate") or 0)
                    recv_ts = (internal_ms / 1000.0) if internal_ms else time.time()
                    now = time.time()
                    # Match all tracked applications for this company
                    comp_apps = [a for a in apps if (a.get("company") or "").strip().lower() == comp_key]
                    target_app = comp_apps[0]
                    with self.lock:
                        self.db.execute(
                            "INSERT OR IGNORE INTO gmail_matches(message_id, thread_id, app_id, company, subject, sender, snippet, kind, received_ts, created) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (mid, thread_id, target_app["id"], company, subj, sender, snippet, kind, recv_ts, now),
                        )
                        self.db.commit()
                    # Advance tracker status cleanly when a confirmation or interview arrives
                    if kind in ("confirmed", "interview") and target_app["status"] in ("approved", "submitted", "pending_approval"):
                        swarms.update_application_status(target_app["id"], "confirmed")
                    match = {
                        "message_id": mid, "thread_id": thread_id, "app_id": target_app["id"],
                        "company": company, "role": target_app["role"],
                        "subject": subj, "sender": sender, "snippet": snippet, "kind": kind,
                        "received_ts": recv_ts, "url": f"https://mail.google.com/mail/u/0/#inbox/{thread_id}",
                    }
                    new_matches.append(match)
                    self._register_inbox_card(match)

        self._last_sync = time.time()
        self._last_error = None
        if new_matches:
            swarms.publish()
        return {"checked": len(seen_companies), "new_matches": new_matches}

    def _register_inbox_card(self, match: dict[str, Any]) -> None:
        inbox = getattr(self.hub, "inbox", None)
        if not inbox:
            return
        badge = "Interview / Assessment" if match["kind"] == "interview" else (
            "Application Confirmed" if match["kind"] == "confirmed" else "Application Update"
        )

        async def _resolve(_choice: str, _note: str) -> None:
            return None

        inbox.add(
            key=f"gmail:{match['message_id']}",
            source="gmail",
            title=f"{badge}: {match['company']} — {match['subject'][:90]}",
            detail=f"From: {match['sender']}\n{match['snippet']}",
            choices=["acknowledge"],
            resolver=_resolve,
            context={
                "kind": "gmail_confirmation",
                "email_kind": match["kind"],
                "app_id": match["app_id"],
                "company": match["company"],
                "role": match["role"],
                "subject": match["subject"],
                "sender": match["sender"],
                "snippet": match["snippet"],
                "url": match["url"],
            },
            created=match["received_ts"],
        )
