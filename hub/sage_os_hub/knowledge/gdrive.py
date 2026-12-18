"""Google Drive connector (DECISIONS D22.5): Google Docs, Sheets and Slides read through the Drive API.

Drive for desktop shows Google-native files as small stubs (.gdoc, .gsheet, .gslides) whose text lives only
online; Windows can't even read them. With the user's consent (OAuth, read-only scope) Sage OS finds each
stub's file in Drive by its path and exports it as Word, Excel or PowerPoint, which the source library then
copies and indexes like any other file. Drive itself is never written.

  * The OAuth client is the user's own (a "Desktop app" client from Google Cloud, in testing mode), saved
    as data/google-oauth-client.json. A public release needs Google's verification for this scope (D22).
  * The refresh token is kept in the OS keychain (Y2; google-token.json before 0.29) and never leaves the
    hub: not logged, not sent to the browser.
  * Sign-in happens in the user's browser on Google's own page; Sage OS never sees the password.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

SCOPE = "https://www.googleapis.com/auth/drive.readonly"
SCOPE_GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
BUILTIN_CLIENT = Path(__file__).resolve().parents[1] / "google_oauth_builtin.json"
# stub extension -> (Google mime type, export mime type, extension of the exported copy)
NATIVE = {
    ".gdoc": ("application/vnd.google-apps.document",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    ".gsheet": ("application/vnd.google-apps.spreadsheet",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    ".gslides": ("application/vnd.google-apps.presentation",
                 "application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
}
ROOTS = {"My Drive": "root"}        # top folders of a Drive for desktop mount that map to Drive's own tree
EXPORT_LIMIT = 10 * 1024 * 1024     # Drive refuses exports above 10 MB


class DriveError(Exception):
    pass


def loose(name: str) -> str:
    """A name with only its letters and digits, lower-cased, for matching through file-name sanitising."""
    return re.sub(r"[\W_]+", "", name, flags=re.UNICODE).casefold()


class GoogleDrive:
    def __init__(self, client_path: Path, token_path: Path, store=None):
        """`store`: where the sign-in token lives (the OS keychain in the hub, Y2: get / set / delete); without one,
        the file at `token_path`."""
        self.client_path, self.token_path, self.store = Path(client_path), Path(token_path), store
        self.lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, float, list[str]]] = {}    # state -> (verifier, redirect, created, scopes)
        self._folders: dict[tuple[str, str], str | None] = {}   # (parent id, name) -> folder id, per sync

    # -- state ---------------------------------------------------------------------------------------
    def _client_file(self) -> Path:
        """The configured file, or the file as Google names the download (client_secret_<id>.json) in the
        same folder, so a user can drop it in without renaming it."""
        if self.client_path.is_file():
            return self.client_path
        found = sorted(self.client_path.parent.glob("client_secret_*.json"))
        return found[0] if len(found) == 1 else self.client_path

    def _client_with_source(self) -> tuple[dict | None, str | None]:
        # 1. User's local OAuth client JSON in data/
        try:
            raw = json.loads(self._client_file().read_text(encoding="utf-8-sig"))
            c = raw.get("installed") or raw.get("web") or {}
            if c.get("client_id") and c.get("client_secret"):
                return c, "local"
        except (OSError, ValueError):
            pass
        # 2. Environment variables (dev / self-hosted)
        cid = os.environ.get("SAGE_OS_GOOGLE_CLIENT_ID", "").strip()
        csec = os.environ.get("SAGE_OS_GOOGLE_CLIENT_SECRET", "").strip()
        if cid and csec:
            return {"client_id": cid, "client_secret": csec}, "env"
        # 3. Built-in Wave 1 release OAuth Desktop client (bundled at release time, never committed)
        if BUILTIN_CLIENT.is_file():
            try:
                raw = json.loads(BUILTIN_CLIENT.read_text(encoding="utf-8-sig"))
                c = raw.get("installed") or raw.get("web") or {}
                if c.get("client_id") and c.get("client_secret"):
                    return c, "builtin"
            except (OSError, ValueError):
                pass
        return None, None

    def _client(self) -> dict | None:
        return self._client_with_source()[0]

    def save_client_json(self, raw_text: str) -> dict:
        """Validate and save a Google Desktop OAuth client JSON into data/google-oauth-client.json."""
        try:
            raw = json.loads((raw_text or "").strip().lstrip("\ufeff"))
        except ValueError as exc:
            raise DriveError("That isn't valid JSON. Download a Desktop App OAuth client JSON from Google Cloud Console.") from exc
        c = raw.get("installed") or raw.get("web") or (raw if isinstance(raw, dict) else {})
        cid = str(c.get("client_id") or "").strip()
        csec = str(c.get("client_secret") or "").strip()
        if not cid or not csec or ".apps.googleusercontent.com" not in cid:
            raise DriveError("JSON must contain a valid Google OAuth client_id (*.apps.googleusercontent.com) and client_secret.")
        self.client_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.client_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"installed": {"client_id": cid, "client_secret": csec}}, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.client_path)
        return self.status()

    def _token(self) -> dict | None:
        if self.store is not None:
            return self.store.get()
        try:
            return json.loads(self.token_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _save_token(self, tok: dict):
        if self.store is not None:
            self.store.set(tok)
            return
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.token_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tok), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.token_path)

    def status(self) -> dict:
        c, src = self._client_with_source()
        tok = self._token()
        connected = bool(tok and tok.get("refresh_token"))
        scopes = list(tok.get("scopes") or ([SCOPE] if connected else [])) if tok else []
        return {
            "configured": c is not None,
            "client_source": src,
            "connected": connected,
            "gmail_connected": connected and (SCOPE_GMAIL in scopes),
            "scopes": scopes,
            "client_file": str(self._client_file()),
            "account": (tok or {}).get("account"),
        }

    @property
    def connected(self) -> bool:
        return self.status()["connected"]

    @property
    def gmail_connected(self) -> bool:
        return self.status()["gmail_connected"]

    # -- consent (OAuth 2.0 for installed apps, with PKCE) ----------------------------------------------
    def start(self, redirect: str, include_gmail: bool = False) -> str:
        c = self._client()
        if not c:
            raise DriveError(f"No Google OAuth client configured yet. Paste or upload your Google Desktop OAuth JSON in Sources (or place it at {self.client_path}).")
        scopes = [SCOPE, SCOPE_GMAIL] if include_gmail else [SCOPE]
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        now = time.time()
        with self.lock:
            self._pending = {k: v for k, v in self._pending.items() if now - v[2] < 900}
            self._pending[state] = (verifier, redirect, now, scopes)
        return AUTH_URL + "?" + urlencode({
            "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes),
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent"})

    def finish(self, code: str, state: str) -> None:
        with self.lock:
            pending = self._pending.pop(state, None)
        if not pending or time.time() - pending[2] > 900:
            raise DriveError("This sign-in link expired or wasn't started from Sage OS. Start again from Sources.")
        verifier, redirect, _, req_scopes = pending
        c = self._client()
        if not c:
            raise DriveError(f"The Google OAuth client at {self.client_path} is missing or unreadable.")
        r = httpx.post(TOKEN_URL, data={"client_id": c["client_id"], "client_secret": c["client_secret"], "code": code,
                                        "code_verifier": verifier, "grant_type": "authorization_code",
                                        "redirect_uri": redirect}, timeout=20)
        if r.status_code != 200:
            raise DriveError(f"Google refused the sign-in ({r.status_code}).")
        tok = r.json()
        if not tok.get("refresh_token"):
            raise DriveError("Google didn't grant lasting access. Remove Sage OS at myaccount.google.com/permissions and try again.")
        tok["expires_at"] = time.time() + int(tok.get("expires_in", 0)) - 60
        granted = [s.strip() for s in str(tok.get("scope") or "").split() if s.strip()]
        tok["scopes"] = granted or list(req_scopes)
        self._save_token(tok)
        try:                                       # which account, so the UI can say so (no other personal data)
            about = self._get("/about", {"fields": "user(emailAddress)"})
            tok["account"] = about.get("user", {}).get("emailAddress")
            self._save_token(tok)
        except DriveError:
            pass

    def disconnect(self) -> None:
        tok = self._token()
        if tok:
            try:
                httpx.post("https://oauth2.googleapis.com/revoke", data={"token": tok.get("refresh_token") or tok.get("access_token")}, timeout=10)
            except httpx.HTTPError:
                pass
        if self.store is not None:
            self.store.delete()
        self.token_path.unlink(missing_ok=True)

    # -- API -------------------------------------------------------------------------------------------
    def access_token(self) -> str:
        """Public wrapper for read-only Google Suite modules (Drive + Gmail) sharing the keychain OAuth token."""
        return self._access()

    def _access(self) -> str:
        with self.lock:
            tok = self._token()
            if not tok or not tok.get("refresh_token"):
                raise DriveError("Google Drive isn't connected.")
            if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
                return tok["access_token"]
            c = self._client()
            if not c:
                raise DriveError(f"No Google OAuth client found at {self.client_path}.")
            r = httpx.post(TOKEN_URL, data={"client_id": c["client_id"], "client_secret": c["client_secret"],
                                            "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}, timeout=20)
            if r.status_code != 200:
                raise DriveError("Google Drive access has expired or was revoked. Connect it again from Sources.")
            new = r.json()
            tok.update(access_token=new["access_token"], expires_at=time.time() + int(new.get("expires_in", 0)) - 60)
            self._save_token(tok)
            return tok["access_token"]

    def _get(self, path: str, params: dict | None = None, raw: bool = False):
        r = httpx.get(API + path, params=params, headers={"Authorization": f"Bearer {self._access()}"}, timeout=60)
        if r.status_code == 404:
            raise DriveError("not found in Drive")
        if r.status_code == 403 and "exportSizeLimitExceeded" in r.text:
            raise DriveError("too large for Google to export (over 10 MB)")
        if r.status_code != 200:
            raise DriveError(f"Drive API error {r.status_code}")
        return r.content if raw else r.json()

    @staticmethod
    def _q(name: str) -> str:
        return name.replace("\\", "\\\\").replace("'", "\\'")

    def _child(self, parent: str, name: str, mime: str | None = None) -> dict | None:
        kind = f" and mimeType = '{mime}'" if mime else " and mimeType = 'application/vnd.google-apps.folder'"
        base = f"'{parent}' in parents and trashed = false{kind}"
        fields = {"fields": "nextPageToken, files(id,name,mimeType,modifiedTime)", "orderBy": "modifiedTime desc"}
        files = self._get("/files", {"q": f"{base} and name = '{self._q(name)}'", "pageSize": 10, **fields}).get("files", [])
        if files:
            return files[0]
        # Drive for desktop drops characters Windows/macOS can't put in a file name ("Resume/CV" shows up as
        # "Resume CV", "Acme Industrial: Initial..." loses the colon): compare names without punctuation.
        want, token = loose(name), None
        for _ in range(10):                                   # up to 10,000 siblings
            page = self._get("/files", {"q": base, "pageSize": 1000, **fields, **({"pageToken": token} if token else {})})
            hit = next((f for f in page.get("files", []) if loose(f["name"]) == want), None)
            if hit or not page.get("nextPageToken"):
                return hit
            token = page["nextPageToken"]
        return None

    def begin_sync(self):
        self._folders.clear()

    def resolve(self, rel: str) -> dict:
        """A Drive-for-desktop path such as "My Drive/Deal Club/Draft Email.gdoc" -> the Drive file
        {id, name, mimeType, modifiedTime}. Raises DriveError if it can't be found."""
        parts = rel.split("/")
        ext = Path(parts[-1]).suffix.lower()
        if ext not in NATIVE:
            raise DriveError("not a Google Docs, Sheets or Slides file")
        if parts[0] not in ROOTS:
            raise DriveError(f"files under {parts[0]!r} can't be looked up in Drive yet")
        parent = ROOTS[parts[0]]
        for folder in parts[1:-1]:
            key = (parent, folder)
            if key not in self._folders:
                hit = self._child(parent, folder)
                self._folders[key] = hit["id"] if hit else None
            parent = self._folders[key]
            if parent is None:
                raise DriveError(f"folder {folder!r} not found in Drive")
        hit = self._child(parent, parts[-1][: -len(ext)], NATIVE[ext][0])
        if not hit:
            raise DriveError("not found in Drive")
        return hit

    # -- reading a folder straight from Drive (no Drive for desktop needed) ---------------------------
    def folder_id(self, path: str) -> str:
        """A Drive folder path such as "My Drive/School" -> its id."""
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        if not parts or parts[0] not in ROOTS:
            raise DriveError(f"Drive paths start with {', '.join(ROOTS)}")
        fid = ROOTS[parts[0]]
        for name in parts[1:]:
            hit = self._child(fid, name)
            if not hit:
                raise DriveError(f"folder {name!r} not found in Drive")
            fid = hit["id"]
        return fid

    def list_folders(self, parent: str = "root", prefix: str = "My Drive") -> list[dict]:
        """List non-trashed subfolders directly under `parent` (read-only) for the Drive folder picker."""
        pid = parent if parent == "root" or re.fullmatch(r"[A-Za-z0-9_-]{8,128}", parent) else "root"
        out: list[dict] = []
        token = None
        for _ in range(5):
            page = self._get("/files", {
                "q": f"'{pid}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false",
                "pageSize": 200,
                "orderBy": "name",
                "fields": "nextPageToken, files(id,name)",
                **({"pageToken": token} if token else {}),
            })
            for f in page.get("files", []):
                name = str(f.get("name") or "").replace("/", " ").strip()
                if name:
                    out.append({"id": f["id"], "name": name, "path": f"{prefix}/{name}"})
            token = page.get("nextPageToken")
            if not token:
                break
        return out

    def walk(self, folder: str, prefix: str = "") -> list[dict]:
        """Every file under a Drive folder (by id), depth first: {id, rel, mimeType, size, mtime}. Google
        Docs/Sheets/Slides get the stub extension (.gdoc...) so they're exported like Drive for desktop stubs."""
        out, token = [], None
        native = {v[0]: k for k, v in NATIVE.items()}
        while True:
            page = self._get("/files", {"q": f"'{folder}' in parents and trashed = false", "pageSize": 1000,
                                        "fields": "nextPageToken, files(id,name,mimeType,size,modifiedTime)",
                                        **({"pageToken": token} if token else {})})
            for f in page.get("files", []):
                name = f["name"].replace("/", " ")
                if f["mimeType"] == "application/vnd.google-apps.folder":
                    out += self.walk(f["id"], f"{prefix}{name}/")
                    continue
                if f["mimeType"].startswith("application/vnd.google-apps.") and f["mimeType"] not in native:
                    continue                                  # forms, drawings, shortcuts: nothing to read
                mtime = time.mktime(time.strptime(f["modifiedTime"][:19], "%Y-%m-%dT%H:%M:%S"))
                out.append({"id": f["id"], "rel": prefix + name + native.get(f["mimeType"], ""), "mimeType": f["mimeType"],
                            "size": int(f.get("size") or 0), "mtime": mtime})
            token = page.get("nextPageToken")
            if not token:
                return out

    def download(self, file_id: str, target: Path, limit: int) -> None:
        """A file's bytes (not a Google Doc: those are exported) streamed to target, refusing above `limit`."""
        tmp = target.with_name(target.name + ".part")
        with httpx.stream("GET", f"{API}/files/{file_id}", params={"alt": "media"},
                          headers={"Authorization": f"Bearer {self._access()}"}, timeout=httpx.Timeout(30, read=300),
                          follow_redirects=True) as r:
            if r.status_code != 200:
                raise DriveError(f"Drive download failed ({r.status_code})")
            got = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    got += len(chunk)
                    if got > limit:
                        raise DriveError("file too large")
                    f.write(chunk)
        os.replace(tmp, target)

    def export(self, file_id: str, ext: str) -> bytes:
        data = self._get(f"/files/{file_id}/export", {"mimeType": NATIVE[ext][1]}, raw=True)
        if len(data) > EXPORT_LIMIT:
            raise DriveError("export too large")
        return data
