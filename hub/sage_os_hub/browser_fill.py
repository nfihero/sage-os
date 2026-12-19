"""Human-in-the-loop visible browser auto-fill (DECISIONS D56).

Uses the user's default browser first (Chrome, Edge, Brave, Arc, Vivaldi, Opera, Chromium), with
an optional standalone Chromium ("Chrome for Testing") fallback under data/browsers/.

Hard safety guarantees:
  * Always visible (never headless).
  * Runs ONLY after explicit user approval of an application packet in the Inbox.
  * Strict public http(s) URL guard (blocks file://, javascript:, loopback/private IPs).
  * Fills matching form fields and attaches the configured local resume PDF via local CDP.
  * NEVER clicks Submit, NEVER spoofs identity, and NEVER bypasses logins, CAPTCHAs, or
    anti-bot checks — hands control straight back to the user in their browser window.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import webbrowser
import zipfile
from pathlib import Path
from typing import Any

import httpx
import websockets

log = logging.getLogger("sage_os.browser")

CFT_JSON = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json"


# -- URL / SSRF safety -----------------------------------------------------------------------------
def validate_public_url(url: str) -> str:
    """Allow only public http(s) URLs; refuse file://, javascript:, loopback, and private IPs."""
    u = (url or "").strip()
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Only public http:// or https:// application URLs can be auto-filled.")
    host = p.hostname.lower().strip("[]")
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        raise ValueError("Refusing to open a local/internal address in browser auto-fill.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("Refusing to open a private or loopback IP in browser auto-fill.")
    except ValueError as exc:
        if "Refusing" in str(exc):
            raise
    return u


# -- Default browser detection (macOS / Windows / Linux) + Chromium fallback -----------------------
MAC_BROWSERS: list[tuple[str, str, str]] = [
    # (id, label, executable path)
    ("chrome", "Google Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ("edge", "Microsoft Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ("brave", "Brave Browser", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
    ("arc", "Arc", "/Applications/Arc.app/Contents/MacOS/Arc"),
    ("vivaldi", "Vivaldi", "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"),
    ("opera", "Opera", "/Applications/Opera.app/Contents/MacOS/Opera"),
    ("chromium", "Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium"),
]

MAC_BUNDLE_TO_ID = {
    "com.google.chrome": "chrome",
    "com.microsoft.edgemac": "edge",
    "com.brave.browser": "brave",
    "company.thebrowser.browser": "arc",
    "com.vivaldi.vivaldi": "vivaldi",
    "com.operasoftware.opera": "opera",
    "org.chromium.chromium": "chromium",
    "com.apple.safari": "safari",
    "org.mozilla.firefox": "firefox",
}

WIN_PROGID_TO_ID = {
    "chromehtml": "chrome",
    "msedgehtm": "edge",
    "bravehtml": "brave",
    "vivaldihtm": "vivaldi",
    "operastable": "opera",
    "firefoxurl": "firefox",
}


def detect_default_browser_id() -> str | None:
    """Best-effort detection of the OS default HTTPS browser family id."""
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(
                ["defaults", "read", "com.apple.LaunchServices/com.apple.launchservices.secure", "LSHandlers"],
                stderr=subprocess.DEVNULL, text=True, timeout=3,
            )
            # Match block containing LSHandlerURLScheme = https;
            for block in out.split("},"):
                if "https" in block.lower() and "LSHandlerURLScheme" in block:
                    m = re.search(r'LSHandlerRoleAll\s*=\s*"?([a-zA-Z0-9._-]+)"?', block)
                    if m:
                        bid = m.group(1).lower()
                        for k, v in MAC_BUNDLE_TO_ID.items():
                            if k in bid:
                                return v
        except Exception:  # noqa: BLE001
            pass
        return None
    if sys.platform == "win32":
        try:
            import winreg  # type: ignore[import-not-found]
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
            ) as k:
                prog_id = str(winreg.QueryValueEx(k, "ProgId")[0]).lower()
                for prefix, bid in WIN_PROGID_TO_ID.items():
                    if prog_id.startswith(prefix):
                        return bid
        except Exception:  # noqa: BLE001
            pass
        return None
    try:
        out = subprocess.check_output(["xdg-settings", "get", "default-web-browser"],
                                      stderr=subprocess.DEVNULL, text=True, timeout=3).strip().lower()
        for key in ("chrome", "edge", "brave", "vivaldi", "opera", "chromium", "firefox"):
            if key in out:
                return key
    except Exception:  # noqa: BLE001
        pass
    return None


def _win_candidates() -> list[tuple[str, str, list[Path]]]:
    pf = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    pf86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    la = Path(os.environ.get("LOCALAPPDATA", ""))
    return [
        ("chrome", "Google Chrome", [
            pf / "Google/Chrome/Application/chrome.exe",
            pf86 / "Google/Chrome/Application/chrome.exe",
            la / "Google/Chrome/Application/chrome.exe",
        ]),
        ("edge", "Microsoft Edge", [
            pf86 / "Microsoft/Edge/Application/msedge.exe",
            pf / "Microsoft/Edge/Application/msedge.exe",
            la / "Microsoft/Edge/Application/msedge.exe",
        ]),
        ("brave", "Brave Browser", [
            pf / "BraveSoftware/Brave-Browser/Application/brave.exe",
            pf86 / "BraveSoftware/Brave-Browser/Application/brave.exe",
            la / "BraveSoftware/Brave-Browser/Application/brave.exe",
        ]),
        ("vivaldi", "Vivaldi", [la / "Vivaldi/Application/vivaldi.exe", pf / "Vivaldi/Application/vivaldi.exe"]),
        ("opera", "Opera", [la / "Programs/Opera/opera.exe"]),
        ("chromium", "Chromium", [la / "Chromium/Application/chrome.exe"]),
    ]


def _linux_candidates() -> list[tuple[str, str, list[str]]]:
    return [
        ("chrome", "Google Chrome", ["google-chrome", "google-chrome-stable"]),
        ("edge", "Microsoft Edge", ["microsoft-edge", "microsoft-edge-stable"]),
        ("brave", "Brave Browser", ["brave-browser", "brave"]),
        ("vivaldi", "Vivaldi", ["vivaldi", "vivaldi-stable"]),
        ("chromium", "Chromium", ["chromium", "chromium-browser"]),
    ]


def find_fallback_chromium(data_dir: Path) -> Path | None:
    """Locate an on-demand downloaded Chrome-for-Testing / Chromium binary inside data/browsers/."""
    root = Path(data_dir) / "browsers"
    if not root.is_dir():
        return None
    if sys.platform == "darwin":
        hits = sorted(root.glob("**/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"))
        if hits:
            return hits[-1]
    elif sys.platform == "win32":
        hits = sorted(root.glob("**/chrome.exe"))
        if hits:
            return hits[-1]
    else:
        hits = sorted(root.glob("**/chrome"))
        for h in reversed(hits):
            if h.is_file() and os.access(h, os.X_OK):
                return h
    return None


def discover_browsers(data_dir: Path) -> dict[str, Any]:
    """Return the user's default browser, all installed CDP-capable browsers, and preferred choice."""
    default_id = detect_default_browser_id()
    installed: list[dict[str, str]] = []
    if sys.platform == "darwin":
        for bid, label, p in MAC_BROWSERS:
            if Path(p).is_file():
                installed.append({"id": bid, "label": label, "path": p})
    elif sys.platform == "win32":
        for bid, label, paths in _win_candidates():
            hit = next((p for p in paths if p.is_file()), None)
            if hit:
                installed.append({"id": bid, "label": label, "path": str(hit)})
    else:
        for bid, label, bins in _linux_candidates():
            hit = next((shutil.which(b) for b in bins if shutil.which(b)), None)
            if hit:
                installed.append({"id": bid, "label": label, "path": hit})

    fallback = find_fallback_chromium(data_dir)
    if fallback:
        installed.append({"id": "chromium-fallback", "label": "Chromium (Sage OS fallback)", "path": str(fallback)})

    preferred = None
    if default_id:
        preferred = next((b for b in installed if b["id"] == default_id), None)
    if not preferred and installed:
        preferred = installed[0]

    return {
        "default_browser": default_id,
        "preferred": preferred,
        "installed": installed,
        "fallback_installed": fallback is not None,
        "cdp_ready": preferred is not None,
    }


def _cft_platform_key() -> str:
    arch = platform.machine().lower()
    if sys.platform == "darwin":
        return "mac-arm64" if ("arm" in arch or "aarch64" in arch) else "mac-x64"
    if sys.platform == "win32":
        return "win64" if "64" in arch else "win32"
    return "linux64"


def install_chromium_fallback(data_dir: Path) -> dict[str, Any]:
    """Download standalone Chrome for Testing into data/browsers/ as a fallback when no Chromium browser exists."""
    existing = find_fallback_chromium(data_dir)
    if existing:
        return {"installed": True, "path": str(existing), "already": True}
    plat = _cft_platform_key()
    meta = httpx.get(CFT_JSON, timeout=20).json()
    stable = (meta.get("channels") or {}).get("Stable") or {}
    downloads = (stable.get("downloads") or {}).get("chrome") or []
    entry = next((d for d in downloads if d.get("platform") == plat), None)
    if not entry or not entry.get("url"):
        raise RuntimeError(f"No standalone Chromium build published for platform {plat}.")
    version = str(stable.get("version") or "latest")
    url = str(entry["url"])
    target_dir = Path(data_dir) / "browsers" / f"cft-{version}-{plat}"
    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with httpx.stream("GET", url, timeout=httpx.Timeout(30, read=300), follow_redirects=True) as r:
            r.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        # Safe zip extraction (guard against path traversal)
        with zipfile.ZipFile(tmp_path) as zf:
            base = target_dir.resolve()
            for info in zf.infolist():
                dest = (base / info.filename).resolve()
                if not str(dest).startswith(str(base)):
                    raise RuntimeError("Unsafe path in Chromium archive.")
                zf.extract(info, target_dir)
                # Preserve executable permission bits on POSIX
                if sys.platform != "win32":
                    mode = info.external_attr >> 16
                    if mode and dest.is_file():
                        os.chmod(dest, mode)
    finally:
        tmp_path.unlink(missing_ok=True)

    exe = find_fallback_chromium(data_dir)
    if not exe:
        raise RuntimeError("Chromium downloaded, but its executable wasn't found after extraction.")
    return {"installed": True, "path": str(exe), "version": version, "already": False}


# -- Visible CDP form auto-fill (human-in-the-loop) ------------------------------------------------
def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def normalize_applicant_fields(fields: dict[str, Any], cover_letter: str = "") -> dict[str, str]:
    """Expand drafted packet fields into clean canonical keys (splitting Full Name -> First/Last)."""
    clean: dict[str, str] = {}
    for k, v in (fields or {}).items():
        sv = str(v or "").strip()
        if not sv or "[confirm]" in sv.lower():
            continue
        clean[str(k).strip()] = sv
    full = clean.get("Full Name") or clean.get("Name") or ""
    if full and " " in full:
        parts = full.split()
        clean.setdefault("First Name", parts[0])
        clean.setdefault("Last Name", " ".join(parts[1:]))
    if cover_letter and cover_letter.strip():
        clean.setdefault("Cover Letter", cover_letter.strip())
    return clean


FILL_JS = r"""
((fields, meta) => {
  const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const isVisible = (el) => {
    if (!el || el.disabled || el.readOnly) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const labelFor = (el) => {
    const parts = [];
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) parts.push(lbl.innerText);
    }
    const parentLabel = el.closest("label");
    if (parentLabel) parts.push(parentLabel.innerText);
    if (el.getAttribute("aria-label")) parts.push(el.getAttribute("aria-label"));
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy) {
      for (const id of labelledBy.split(/\s+/)) {
        const ref = document.getElementById(id);
        if (ref) parts.push(ref.innerText);
      }
    }
    if (el.placeholder) parts.push(el.placeholder);
    if (el.name) parts.push(el.name);
    if (el.id) parts.push(el.id);
    if (el.autocomplete) parts.push(el.autocomplete);
    return norm(parts.join(" "));
  };

  const setVal = (el, val) => {
    const proto = el.tagName === "TEXTAREA"
      ? HTMLTextAreaElement.prototype
      : el.tagName === "SELECT"
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, val);
    else el.value = val;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  };

  const aliases = [
    ["First Name", ["first name", "given name", "fname", "first_name"]],
    ["Last Name", ["last name", "family name", "surname", "lname", "last_name"]],
    ["Full Name", ["full name", "your name", "candidate name", "applicant name"]],
    ["Email", ["email", "e mail", "email address"]],
    ["Phone", ["phone", "mobile", "telephone", "cell"]],
    ["LinkedIn", ["linkedin", "linked in"]],
    ["Portfolio", ["portfolio", "website", "github", "personal site", "url"]],
    ["University", ["university", "school", "college", "institution", "education"]],
    ["Major", ["major", "degree", "field of study", "discipline", "concentration"]],
    ["GPA", ["gpa", "grade point"]],
    ["Expected Graduation", ["graduation", "grad year", "grad date", "class of"]],
    ["Location", ["location", "city", "current city", "address"]],
    ["Work Authorization", ["authorized", "authorization", "sponsorship", "work in the us", "legally authorized"]],
    ["Why This Company", ["why", "interest", "motivated", "excited", "what draws you"]],
    ["Cover Letter", ["cover letter", "additional information", "letter", "notes", "summary"]],
  ];

  const inputs = Array.from(document.querySelectorAll("input, textarea, select")).filter((el) => {
    if (el.tagName === "INPUT") {
      const t = (el.type || "text").toLowerCase();
      if (["hidden", "submit", "button", "reset", "file", "checkbox", "radio", "image"].includes(t)) return false;
    }
    return isVisible(el);
  });

  const filled = [];
  const usedEls = new Set();
  const usedKeys = new Set();

  for (const [key, hints] of aliases) {
    const val = fields[key];
    if (!val) continue;
    for (const el of inputs) {
      if (usedEls.has(el)) continue;
      const lbl = labelFor(el);
      if (!lbl) continue;
      // Avoid putting Full Name into First Name / Last Name inputs
      if (key === "Full Name" && (lbl.includes("first") || lbl.includes("last"))) continue;
      if (key === "Cover Letter" && el.tagName !== "TEXTAREA") continue;
      if (hints.some((h) => lbl.includes(h))) {
        if (el.tagName === "SELECT") {
          const opt = Array.from(el.options).find((o) => norm(o.text).includes(norm(val)) || norm(o.value) === norm(val));
          if (opt) { setVal(el, opt.value); usedEls.add(el); usedKeys.add(key); filled.push(key); break; }
        } else {
          setVal(el, val);
          usedEls.add(el);
          usedKeys.add(key);
          filled.push(key);
          break;
        }
      }
    }
  }

  // Pass 2: Match custom job-specific application questions (e.g. Stripe's data project textarea, degree completion, employer)
  const stop = new Set(["the", "and", "for", "with", "that", "this", "your", "you", "have", "from", "are", "any", "please", "tell", "about", "what", "how", "did", "not", "can", "will", "here", "our", "let", "know", "more", "than", "less", "words"]);
  const tokens = (s) => new Set(norm(s).split(/\s+/).filter((w) => w.length >= 3 && !stop.has(w)));
  const richLabel = (el) => {
    let base = labelFor(el);
    const wrap = el.closest("div, fieldset, section, li");
    if (wrap && wrap.innerText && wrap.innerText.length < 700) base += " " + norm(wrap.innerText);
    return base;
  };
  for (const [key, val] of Object.entries(fields)) {
    if (!val || usedKeys.has(key)) continue;
    const kt = tokens(key);
    if (kt.size === 0) continue;
    let bestEl = null;
    let bestScore = 0;
    for (const el of inputs) {
      if (usedEls.has(el)) continue;
      const lt = tokens(richLabel(el));
      if (lt.size === 0) continue;
      let shared = 0;
      for (const w of kt) if (lt.has(w)) shared++;
      const ratio = shared / Math.min(kt.size, lt.size);
      if (shared >= 2 && ratio >= 0.4 && shared > bestScore) {
        bestScore = shared;
        bestEl = el;
      }
    }
    if (bestEl) {
      if (bestEl.tagName === "SELECT") {
        const opt = Array.from(bestEl.options).find((o) => norm(o.text).includes(norm(val)) || norm(o.value) === norm(val));
        if (opt) { setVal(bestEl, opt.value); usedEls.add(bestEl); usedKeys.add(key); filled.push(key); }
      } else {
        setVal(bestEl, val);
        usedEls.add(bestEl);
        usedKeys.add(key);
        filled.push(key);
      }
    }
  }

  // Show a non-intrusive human-in-the-loop banner at top-right so the user reviews & submits manually
  const old = document.getElementById("sage-os-autofill-banner");
  if (old) old.remove();
  const banner = document.createElement("div");
  banner.id = "sage-os-autofill-banner";
  banner.style.cssText = "position:fixed;top:14px;right:14px;z-index:2147483647;max-width:360px;background:#020c06;color:#d6ffe3;border:1px solid #38ef7d;padding:12px 14px;font:13px/1.45 system-ui,-apple-system,sans-serif;box-shadow:0 8px 28px rgba(0,0,0,.55);border-radius:6px;";
  banner.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:4px;"><strong style="color:#58ff9a;letter-spacing:.04em;">SAGE OS · HUMAN REVIEW</strong><button id="sage-os-banner-x" style="background:none;border:0;color:#8cb89b;cursor:pointer;font-size:15px;">✕</button></div>`
    + `<div>Filled <strong>${filled.length}</strong> field${filled.length === 1 ? "" : "s"}${meta.resume ? " + resume attached" : ""} for <strong>${meta.company || "this role"}</strong>.</div>`
    + `<div style="margin-top:4px;color:#a5d6b5;font-size:12px;">Review every field, complete any sign-in or human verification, and click <strong>Submit</strong> yourself.</div>`;
  document.body.appendChild(banner);
  const btn = document.getElementById("sage-os-banner-x");
  if (btn) btn.onclick = () => banner.remove();

  const fileInputs = document.querySelectorAll('input[type="file"]').length;
  return { filled, totalInputs: inputs.length, fileInputs };
})
"""


class BrowserAutoFiller:
    """Launches the user's default Chromium browser (or Chromium fallback) visibly and fills fields via CDP."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.profile_dir = self.data_dir / "browser-profile"

    def status(self) -> dict[str, Any]:
        return discover_browsers(self.data_dir)

    async def fill_application(
        self,
        url: str,
        fields: dict[str, Any],
        cover_letter: str = "",
        resume_path: str | None = None,
        company: str = "",
    ) -> dict[str, Any]:
        safe_url = validate_public_url(url)
        clean_fields = normalize_applicant_fields(fields, cover_letter)
        resume_file = Path(resume_path).expanduser().resolve() if resume_path else None
        if resume_file and not resume_file.is_file():
            resume_file = None

        info = discover_browsers(self.data_dir)
        browser = info.get("preferred")
        if not browser:
            # Graceful fallback: open in the OS default browser (e.g. Safari-only Mac before Chromium fallback is installed)
            webbrowser.open(safe_url)
            return {
                "ok": True,
                "mode": "open_only",
                "browser": info.get("default_browser") or "default browser",
                "url": safe_url,
                "filled": [],
                "skipped": list(clean_fields.keys()),
                "resume_attached": False,
                "needs_fallback": True,
                "message": "Opened in your default browser. Install Chrome/Edge or click 'Install Chromium fallback' for automatic field fill & resume attach.",
            }

        port = _free_port()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser["path"],
            f"--remote-debugging-port={port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            safe_url,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # Launch visibly (never headless) and leave running so the user can review and submit.
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            start_new_session=(sys.platform != "win32"),
        )

        ws_url = await self._wait_for_target(port, safe_url, timeout=18.0)
        if not ws_url:
            return {
                "ok": True,
                "mode": "opened_no_cdp",
                "browser": browser["label"],
                "url": safe_url,
                "filled": [],
                "skipped": list(clean_fields.keys()),
                "resume_attached": False,
                "message": f"Opened in {browser['label']}. Your browser is open for manual review (if an existing window reused the profile, paste with COPY FIELDS).",
            }

        result = await self._cdp_fill(ws_url, clean_fields, resume_file, company)
        filled = list(result.get("filled") or [])
        skipped = [k for k in clean_fields if k not in filled]
        resume_ok = bool(result.get("resume_attached"))
        msg = (
            f"Opened in {browser['label']}: filled {len(filled)} field(s)"
            + (" and attached your resume" if resume_ok else "")
            + ". Review in the browser, complete any sign-in or verification, and submit manually."
        )
        return {
            "ok": True,
            "mode": "cdp_autofill",
            "browser": browser["label"],
            "url": safe_url,
            "filled": filled,
            "skipped": skipped,
            "resume_attached": resume_ok,
            "message": msg,
        }

    async def _wait_for_target(self, port: int, target_url: str, timeout: float = 18.0) -> str | None:
        deadline = time.time() + timeout
        host = urllib.parse.urlparse(target_url).hostname or ""
        async with httpx.AsyncClient(timeout=2.0) as client:
            while time.time() < deadline:
                try:
                    r = await client.get(f"http://127.0.0.1:{port}/json/list")
                    if r.status_code == 200:
                        pages = [p for p in r.json() if p.get("type") == "page" and p.get("webSocketDebuggerUrl")]
                        if pages:
                            matched = next((p for p in pages if host and host in (p.get("url") or "")), None)
                            chosen = matched or pages[0]
                            return str(chosen["webSocketDebuggerUrl"])
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(0.4)
        return None

    async def _cdp_fill(
        self,
        ws_url: str,
        fields: dict[str, str],
        resume_file: Path | None,
        company: str,
    ) -> dict[str, Any]:
        seq = 0
        resume_attached = False
        async with websockets.connect(ws_url, max_size=8 * 1024 * 1024) as ws:
            async def call(method: str, params: dict | None = None) -> dict:
                nonlocal seq
                seq += 1
                mid = seq
                await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
                deadline = time.time() + 12.0
                while time.time() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=12.0)
                    msg = json.loads(raw)
                    if msg.get("id") == mid:
                        return msg.get("result") or {}
                return {}

            await call("Page.enable")
            await call("Runtime.enable")
            await call("DOM.enable")

            # Wait up to 8s for document readyState complete + JS form hydration
            for _ in range(16):
                st = await call("Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True})
                if (st.get("result") or {}).get("value") == "complete":
                    break
                await asyncio.sleep(0.5)
            await asyncio.sleep(1.0)

            # Attach resume PDF/DOCX to the first file input via CDP DOM.setFileInputFiles
            if resume_file:
                try:
                    doc = await call("DOM.getDocument", {"depth": -1, "pierce": True})
                    root_id = (doc.get("root") or {}).get("nodeId")
                    if root_id:
                        q = await call("DOM.querySelector", {"nodeId": root_id, "selector": 'input[type="file"]'})
                        node_id = q.get("nodeId")
                        if node_id:
                            await call("DOM.setFileInputFiles", {"nodeId": node_id, "files": [str(resume_file)]})
                            resume_attached = True
                except Exception as exc:  # noqa: BLE001
                    log.debug("CDP resume attach skipped: %s", exc)

            # Run form field auto-fill + human review banner
            expr = f"({FILL_JS})({json.dumps(fields)}, {json.dumps({'company': company, 'resume': resume_attached})})"
            ev = await call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            val = (ev.get("result") or {}).get("value") or {}
            return {"filled": val.get("filled") or [], "resume_attached": resume_attached}
