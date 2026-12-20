"""Secrets in the OS keychain (Windows Credential Manager, signed macOS Keychain) or, on ad-hoc signed macOS
builds, an owner-only AES-256-GCM encrypted local vault under app data (never synced, never sent to the browser):

  * API keys pasted into the app (D40), tested against the provider before they're saved.
  * The Google sign-in token (Y2), moved here from google-token.json.
  * Each device's own pairing key (Y2, for P1; see sync/devicekey.py).
The engine's key needs no keeping: a new one is made each time the engine starts and lives only in memory.

Why ad-hoc macOS builds use the local encrypted vault: macOS Login Keychain ties each item's ACL partition to the
executable's code signature (``cdhash:`` when ad-hoc signed instead of a stable Apple Developer ID ``teamid:``).
Every app update changes the ``cdhash``, forcing macOS to pop up a blocking login-password prompt for every single
secret during startup — often tripping the desktop launcher's 90 s startup timeout. An owner-only (0600) AES-256-GCM
vault bound to this Mac's hardware UUID keeps secrets encrypted at rest with zero prompts across updates.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets as _secrets
import subprocess
import sys
import threading
import uuid
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("sage_os.keys")
SERVICE = "Sage OS"
_VAULT_AAD = b"sage-os-secrets-v1"

# The services a key can connect, with where users get one (shown in the Connect guide)
CLOUD = {
    "openai": {"label": "ChatGPT (OpenAI)", "base_url": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/api-keys", "prefix": "sk-",
               "billing": "Paid per use, separate from a ChatGPT Plus subscription: add a payment method or credit at platform.openai.com → Billing."},
    "gemini": {"label": "Gemini (Google)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey", "prefix": "",
               "billing": "Google AI Studio keys start on a free tier with daily limits; turning on billing raises them."},
}


@lru_cache(maxsize=1)
def _macos_adhoc_signed() -> bool:
    """True on macOS when this binary lacks an Apple Developer ID TeamIdentifier (ad-hoc or unsigned)."""
    if sys.platform != "darwin":
        return False
    try:
        p = subprocess.run(
            ["codesign", "-dv", sys.executable],
            capture_output=True, text=True, timeout=3, check=False,
        )
        info = (p.stderr or "") + "\n" + (p.stdout or "")
        for line in info.splitlines():
            if line.startswith("TeamIdentifier="):
                team = line.split("=", 1)[1].strip()
                return not team or team == "not set"
        return True
    except Exception:                                     # noqa: BLE001 -- err on the side of never hanging startup
        return True


def _use_local_vault() -> bool:
    override = os.environ.get("SAGE_OS_KEYCHAIN", "").strip().lower()
    if override == "vault":
        return True
    if override == "os":
        return False
    return _macos_adhoc_signed()


@lru_cache(maxsize=1)
def _machine_binding() -> bytes:
    """Stable per-machine + per-user material so a copied vault file cannot be decrypted on another machine."""
    parts: list[str] = []
    if sys.platform == "darwin":
        try:
            p = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            for line in (p.stdout or "").splitlines():
                if "IOPlatformUUID" in line and "=" in line:
                    parts.append(line.split("=", 1)[1].strip().strip('"'))
                    break
        except Exception:                                 # noqa: BLE001
            pass
    elif sys.platform.startswith("linux"):
        for mid in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
            try:
                if mid.is_file():
                    parts.append(mid.read_text(encoding="utf-8").strip())
                    break
            except OSError:
                pass
    if not parts:
        parts.append(str(uuid.getnode()))
    uid = getattr(os, "getuid", lambda: 0)()
    parts.append(f"uid:{uid}")
    return "|".join(parts).encode("utf-8")


def _chmod_owner_only(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class EncryptedVaultBackend:
    """Owner-only (0600) AES-256-GCM encrypted secret store in per-computer app data (never synced)."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.vault_path = self.data_dir / "secrets.vault"
        self.key_path = self.data_dir / ".vault-key"
        self._lock = threading.Lock()

    def _root_key(self) -> bytes:
        if self.key_path.is_file():
            try:
                raw = base64.urlsafe_b64decode(self.key_path.read_text(encoding="utf-8").strip())
                if len(raw) == 32:
                    return raw
            except Exception:                             # noqa: BLE001 -- regenerate if damaged
                pass
        self.data_dir.mkdir(parents=True, exist_ok=True)
        raw = _secrets.token_bytes(32)
        tmp = self.key_path.with_suffix(".tmp")
        tmp.write_text(base64.urlsafe_b64encode(raw).decode("ascii"), encoding="utf-8")
        _chmod_owner_only(tmp)
        os.replace(tmp, self.key_path)
        _chmod_owner_only(self.key_path)
        return raw

    def _derive_key(self, salt: bytes) -> bytes:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        ikm = self._root_key() + b"|" + _machine_binding() + b"|" + str(self.vault_path).encode("utf-8")
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=_VAULT_AAD).derive(ikm)

    def _load(self) -> dict[str, dict[str, str]]:
        if not self.vault_path.is_file():
            return {}
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            env = json.loads(self.vault_path.read_text(encoding="utf-8"))
            salt = base64.urlsafe_b64decode(env["salt"])
            nonce = base64.urlsafe_b64decode(env["nonce"])
            ct = base64.urlsafe_b64decode(env["ct"])
            pt = AESGCM(self._derive_key(salt)).decrypt(nonce, ct, _VAULT_AAD)
            data = json.loads(pt.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:                          # noqa: BLE001 -- never hang or crash on unreadable vault
            log.warning("encrypted secret vault unreadable (%s); starting empty", exc)
            return {}

    def _save(self, data: dict[str, dict[str, str]]) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        self.data_dir.mkdir(parents=True, exist_ok=True)
        salt = _secrets.token_bytes(32)
        nonce = _secrets.token_bytes(12)
        pt = json.dumps(data, separators=(",", ":")).encode("utf-8")
        ct = AESGCM(self._derive_key(salt)).encrypt(nonce, pt, _VAULT_AAD)
        envelope = {
            "v": 1,
            "salt": base64.urlsafe_b64encode(salt).decode("ascii"),
            "nonce": base64.urlsafe_b64encode(nonce).decode("ascii"),
            "ct": base64.urlsafe_b64encode(ct).decode("ascii"),
        }
        tmp = self.vault_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")
        _chmod_owner_only(tmp)
        os.replace(tmp, self.vault_path)
        _chmod_owner_only(self.vault_path)

    def get_password(self, service: str, username: str) -> str | None:
        with self._lock:
            return self._load().get(service, {}).get(username)

    def set_password(self, service: str, username: str, password: str) -> None:
        with self._lock:
            data = self._load()
            data.setdefault(service, {})[username] = password
            self._save(data)

    def delete_password(self, service: str, username: str) -> None:
        with self._lock:
            data = self._load()
            bucket = data.get(service)
            if bucket and username in bucket:
                del bucket[username]
                if not bucket:
                    del data[service]
                self._save(data)


class Keys:
    def __init__(self, backend=None):
        self._kr = backend
        self._data_dir: Path | None = None
        self._cache: dict[str, str | None] = {}
        self._usable_cache: bool | None = None

    def attach_data_dir(self, data_dir: Path) -> None:
        """Record per-computer app data dir so ad-hoc macOS builds store secrets in secrets.vault."""
        self._data_dir = Path(data_dir)

    @property
    def kr(self):
        if self._kr is None:
            if _use_local_vault():
                from .config import default_data_dir
                target = self._data_dir or default_data_dir()
                self._kr = EncryptedVaultBackend(target)
                log.info("using encrypted local secret vault (%s) — avoids macOS Keychain prompts on updates",
                         self._kr.vault_path)
            else:
                import keyring
                self._kr = keyring
        return self._kr

    @property
    def mode(self) -> str:
        return "vault" if isinstance(self.kr, EncryptedVaultBackend) else "keychain"

    def usable(self) -> bool:
        if self._usable_cache is None:
            try:
                self.kr.get_password(SERVICE, "__probe__")
                self._usable_cache = True
            except Exception:                             # noqa: BLE001 -- no backend
                self._usable_cache = False
        return self._usable_cache

    def get(self, service: str) -> str | None:
        if service not in self._cache:
            try:
                self._cache[service] = self.kr.get_password(SERVICE, service)
            except Exception as exc:                      # noqa: BLE001 -- no keychain here: behave as not connected
                log.warning("keychain unavailable: %s", exc)
                self._cache[service] = None
        return self._cache[service]

    def set(self, service: str, key: str) -> None:
        self.kr.set_password(SERVICE, service, key)
        self._cache[service] = key

    def delete(self, service: str) -> None:
        try:
            self.kr.delete_password(SERVICE, service)
        except Exception:                                 # noqa: BLE001 -- already gone
            pass
        self._cache[service] = None


def usable(keys: "Keys") -> bool:
    """Whether this computer has a working secret store (OS keychain or encrypted local vault)."""
    return keys.usable()


class KeychainJSON:
    """A JSON secret (the Google sign-in token, Y2) kept in the OS keychain or encrypted local vault, moved there
    from the plain file that held it before. Without a secret store it stays in the file (owner-only permissions)."""
    LIMIT = 1200                                       # Windows Credential Manager holds 2,560 bytes (1,280 characters)

    def __init__(self, keys: "Keys", name: str, legacy: "Path | None" = None, droppable: tuple[str, ...] = ()):
        self.keys, self.name, self.legacy, self.droppable = keys, name, legacy, droppable
        self.in_keychain = usable(keys)
        if self.in_keychain:
            self.migrate()
        else:
            log.warning("no OS keychain: %s stays in %s", name, legacy)

    def migrate(self) -> None:
        if not (self.legacy and self.legacy.exists()):
            return
        try:
            obj = json.loads(self.legacy.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.set(obj)
        if self.get() == self._fit(obj):
            self.legacy.unlink(missing_ok=True)
            log.info("moved %s from %s into the secret store (%s)", self.name, self.legacy.name, self.keys.mode)

    def _fit(self, obj: dict) -> dict:
        """Drop what can be fetched again (an access token) if the whole thing won't fit in the keychain."""
        if len(json.dumps(obj)) <= self.LIMIT:
            return obj
        return {k: v for k, v in obj.items() if k not in self.droppable}

    def get(self) -> dict | None:
        if self.in_keychain:
            raw = self.keys.get(self.name)
            return json.loads(raw) if raw else None
        try:
            return json.loads(self.legacy.read_text(encoding="utf-8")) if self.legacy else None
        except (OSError, ValueError):
            return None

    def set(self, obj: dict) -> None:
        if self.in_keychain:
            self.keys.set(self.name, json.dumps(self._fit(obj)))
            return
        assert self.legacy is not None
        self.legacy.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.legacy.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj), encoding="utf-8")
        _chmod_owner_only(tmp)
        os.replace(tmp, self.legacy)

    def delete(self) -> None:
        if self.in_keychain:
            self.keys.delete(self.name)
        if self.legacy:
            self.legacy.unlink(missing_ok=True)
