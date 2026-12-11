"""Sage OS's own local engine (DECISIONS D22.3, D4.2): Sage OS installs and runs the stock llama.cpp
`llama-server`; it never rewrites it. Users pick a model from a curated catalog that says, for this machine,
whether it fits; the engine then serves it on an OpenAI-compatible endpoint that any connector can use.

  * Hardware: RAM from psutil; graphics cards of any vendor from the OS (sage_os_hub.hardware); Apple Silicon
    shares RAM with the GPU (Metal).
  * Binaries: the official ggml-org/llama.cpp GitHub release for this OS and GPU (CUDA, Vulkan, Metal, CPU),
    checked against the SHA-256 GitHub publishes. Or an existing build named in config ([engine] binary).
  * Models: GGUF files from Hugging Face, resumable, checked against the SHA-256 in catalog.json. Files
    already on disk ([engine] model_dirs) are offered too.
  * Downloads start only from the user's click in the UI.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import psutil

from ..hardware import gpus

CATALOG = Path(__file__).with_name("catalog.json")
RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"
HF_FILE = "https://huggingface.co/{repo}/resolve/main/{file}"
EXE = "llama-server.exe" if sys.platform == "win32" else "llama-server"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CTX = 16384               # per request slot: a book section + its notes fit (K12)
SMALL_CTX = 8192          # a micro model beside a game: chats and light jobs (G1)


class EngineError(Exception):
    pass


def hardware() -> dict:
    """What this computer can run models on."""
    vm = psutil.virtual_memory()
    hw = {"os": {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform), "arch": platform.machine().lower(),
          "ram_gb": round(vm.total / 2**30, 1), "ram_free_gb": round(vm.available / 2**30, 1), "gpu": None, "backend": "cpu"}
    if sys.platform == "darwin" and hw["arch"] in ("arm64", "aarch64"):
        hw["gpu"] = {"vendor": "apple", "name": "Apple Silicon (shares memory)", "vram_gb": hw["ram_gb"]}
        hw["backend"] = "metal"
        return hw
    cards = gpus()                          # any vendor, from the OS (G1, D29.1); no nvidia-smi
    if cards:
        g = cards[0]                         # the card with the most memory: the one models run on
        hw["gpu"] = {"vendor": g["vendor"], "name": g["name"], "vram_gb": round(g["vram_bytes"] / 2**30, 1),
                     "driver": g.get("driver")}
        if g["vendor"] == "nvidia":
            hw["backend"] = "cuda"
            return hw
    if sys.platform == "win32":
        hw["backend"] = "vulkan"             # AMD / Intel GPUs; Vulkan builds fall back to CPU if there's none
    return hw


def has_gpu(hw: dict) -> bool:
    """A GPU the engine can use: NVIDIA, Apple Silicon, or one Vulkan reported (a "vulkan" label alone is the build choice)."""
    return hw["backend"] in ("cuda", "metal") or bool(hw.get("gpu"))


def fit(size_bytes: int, hw: dict) -> tuple[str, float]:
    """-> ("fits" | "tight" | "too big", memory needed in GB) for a model file on this machine."""
    need = size_bytes / 2**30 * 1.1 + 1.2       # weights + KV cache for a 16K context (small for small models) + runtime
    if has_gpu(hw):
        need += 0.6                              # a second request slot on GPUs (see start)
    ram, gpu = hw["ram_gb"], hw.get("gpu")
    if hw["backend"] == "metal":
        state = "fits" if need <= ram * 0.65 else "tight" if need <= ram * 0.8 else "too big"
    elif gpu and hw["backend"] in ("cuda", "vulkan") and gpu.get("vram_gb", 0) >= 2:    # a card with its own memory
        vram = gpu["vram_gb"]
        state = "fits" if need <= vram - 0.6 else "tight" if need <= vram + ram * 0.5 else "too big"
    else:
        state = "fits" if need <= ram * 0.6 else "tight" if need <= ram * 0.75 else "too big"   # CPU: slower, still works
    return state, round(need, 1)


def pick_asset(assets: list[dict], tag: str, hw: dict) -> list[dict]:
    """The release files to download for this machine (the build, plus the CUDA runtime on Windows/NVIDIA)."""
    names = {a["name"]: a for a in assets}
    arch = "arm64" if hw["arch"] in ("arm64", "aarch64") else "x64"
    if hw["os"] == "windows":
        if hw["backend"] == "cuda":
            m = re.match(r"\d+", str(hw["gpu"].get("driver") or ""))
            driver = int(m.group()) if m else 0           # unknown driver: the older, more compatible CUDA build
            cuda = "13.4" if driver >= 580 else "12.4"
            want = [f"llama-{tag}-bin-win-cuda-{cuda}-{arch}.zip", f"cudart-llama-bin-win-cuda-{cuda}-{arch}.zip"]
        else:
            want = [f"llama-{tag}-bin-win-{'vulkan' if hw['backend'] == 'vulkan' else 'cpu'}-{arch}.zip"]
    elif hw["os"] == "macos":
        want = [f"llama-{tag}-bin-macos-{arch}.tar.gz"]
    else:
        want = [f"llama-{tag}-bin-ubuntu-{'vulkan-' if hw.get('gpu') else ''}{arch}.tar.gz"]
    return [names[w] for w in want] if all(w in names for w in want) else []


@dataclass
class Job:
    kind: str                 # binary | model
    target: str               # model id or "llama-server"
    total: int = 0
    done: int = 0
    state: str = "running"    # queued | running | done | failed | cancelled
    error: str | None = None
    started: float = field(default_factory=time.time)
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict:
        return {"kind": self.kind, "target": self.target, "total": self.total, "done": self.done, "state": self.state,
                "error": self.error, "started": self.started}


SHARD_RE = re.compile(r"[-_](\d{4,5})-of-(\d{4,5})$", re.I)
BUILD_TAG_RE = re.compile(r"(?:\b|[_-])b(\d{3,6})\b", re.I)
LLAMACPP_NUM_RE = re.compile(r"llamacpp[^0-9]*(\d{3,6})", re.I)
VERSION_OUT_RE = re.compile(r"version:\s*(\d{3,6})\b", re.I)
_VERSION_CACHE: dict[tuple[str, float], str | None] = {}
SKIP_WALK_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".Trash", "blobs"}


def _norm_path(p: Path) -> str:
    return os.path.normcase(str(p))


def _file_head(p: Path, n: int = 4096) -> bytes:
    try:
        with open(p, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def _build_num(text: str) -> int | None:
    """Extract numeric llama.cpp build number from a tag/path like 'b5312' or 'llamacpp-cuda-10964'."""
    if not text:
        return None
    m = BUILD_TAG_RE.search(text) or LLAMACPP_NUM_RE.search(text)
    return int(m.group(1)) if m else None


def _newest_binary(bin_dir: Path) -> Path | None:
    """Pick the llama-server executable with the highest numeric build number under bin_dir."""
    if not bin_dir.is_dir():
        return None
    found = [p for p in bin_dir.rglob(EXE) if p.is_file()]
    if not found:
        return None

    def key(p: Path) -> tuple[int, float]:
        try:
            rel = str(p.relative_to(bin_dir))
        except ValueError:
            rel = str(p)
        try:
            mt = p.stat().st_mtime
        except OSError:
            mt = 0.0
        return (_build_num(rel) or 0, mt)

    return max(found, key=key)


def _probe_version(binary: Path) -> str | None:
    """Best-effort llama.cpp version tag ('b5312') from folder name or `llama-server --version`."""
    num = _build_num(str(binary.parent))
    if num:
        return f"b{num}"
    try:
        mt = binary.stat().st_mtime
    except OSError:
        return None
    ck = (str(binary), mt)
    if ck in _VERSION_CACHE:
        return _VERSION_CACHE[ck]
    ver = None
    try:
        r = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=3, creationflags=NO_WINDOW)
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        m = VERSION_OUT_RE.search(out) or BUILD_TAG_RE.search(out)
        if m:
            ver = f"b{m.group(1)}"
    except Exception:                          # noqa: BLE001 -- e.g. fake test binary or permissions
        ver = None
    _VERSION_CACHE[ck] = ver
    return ver


def _is_gguf(path: Path) -> bool:
    """True when `path` starts with the 4-byte GGUF magic header."""
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:
        return False


def common_model_dirs(hermes_home: Path | None = None) -> list[tuple[str, Path]]:
    """Well-known folders where local AI tools store GGUF models on Windows, macOS and Linux."""
    if os.environ.get("SAGE_OS_NO_COMMON_MODELS") == "1":
        return []
    home = Path.home()
    candidates: list[tuple[str, Path]] = [
        ("LM Studio", home / ".lmstudio" / "models"),
        ("LM Studio", home / ".cache" / "lm-studio" / "models"),
        ("Hugging Face", home / ".cache" / "huggingface" / "hub"),
        ("llama.cpp", home / ".cache" / "llama.cpp"),
        ("Jan", home / "jan" / "models"),
    ]
    if sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        candidates.append(("GPT4All", local_app / "nomic.ai" / "GPT4All"))
        candidates.append(("Hermes", local_app / "hermes" / "models"))
    elif sys.platform == "darwin":
        candidates.append(("GPT4All", home / "Library" / "Application Support" / "nomic.ai" / "GPT4All"))
    if hermes_home:
        candidates.append(("Hermes", Path(hermes_home) / "models"))
    out: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for label, p in candidates:
        if p.is_dir():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                out.append((label, rp))
    return out


def scan_ollama_models(ollama_root: Path | None = None, hw: dict | None = None) -> list[dict]:
    """Read Ollama's local GGUF model blobs via its manifest JSONs so they appear even when Ollama isn't running."""
    if ollama_root is None:
        if os.environ.get("SAGE_OS_NO_COMMON_MODELS") == "1":
            return []
        env_dir = os.environ.get("OLLAMA_MODELS")
        ollama_root = Path(env_dir).expanduser() if env_dir else Path.home() / ".ollama" / "models"
    manifests = ollama_root / "manifests"
    blobs = ollama_root / "blobs"
    if not (manifests.is_dir() and blobs.is_dir()):
        return []
    hw = hw or hardware()
    out: list[dict] = []
    seen_blobs: set[Path] = set()
    for dp, dns, fns in os.walk(manifests):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for fn in sorted(fns):
            if fn.startswith("."):
                continue
            mf = Path(dp) / fn
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:                  # noqa: BLE001
                continue
            layers = data.get("layers") or []
            model_layer = next((x for x in layers if x.get("mediaType") == "application/vnd.ollama.image.model"), None)
            if not model_layer:
                continue
            digest = str(model_layer.get("digest") or "")
            if not re.fullmatch(r"sha256:[0-9a-fA-F]{12,128}", digest):
                continue
            blob = blobs / digest.replace(":", "-")
            if not blob.is_file() or not _is_gguf(blob):
                continue
            rb = blob.resolve()
            if rb in seen_blobs:
                continue
            seen_blobs.add(rb)
            rel_parts = mf.relative_to(manifests).parts
            # registry.ollama.ai / library / llama3.2 / latest -> llama3.2:latest
            if len(rel_parts) >= 3 and rel_parts[1] == "library":
                name = f"{rel_parts[-2]}:{rel_parts[-1]}"
            elif len(rel_parts) >= 2:
                name = f"{'/'.join(rel_parts[-3:-1])}:{rel_parts[-1]}" if len(rel_parts) >= 3 else f"{rel_parts[-2]}:{rel_parts[-1]}"
            else:
                name = fn
            size = blob.stat().st_size
            state, need = fit(size, hw)
            out.append({
                "id": f"ollama-file:{name}",
                "label": name,
                "path": str(blob),
                "size": size,
                "fit": state,
                "need_gb": need,
                "folder": str(ollama_root),
                "source": "Ollama",
            })
    return out


class LocalEngine:
    def __init__(self, root: Path, port: int = 8790, binary: str | None = None, model_dirs: list[Path] | None = None,
                 on_change=None, hermes_home: Path | None = None):
        self.root, self.port = Path(root), port
        self.models_dir = self.root / "models"
        self.bin_dir = self.root / "bin"
        self.configured_binary = Path(binary) if binary else None
        self.configured_model_dirs = [Path(d) for d in (model_dirs or [])]
        self.model_dirs = [self.models_dir] + list(self.configured_model_dirs)
        self.hermes_home = Path(hermes_home) if hermes_home else None
        self.on_change = on_change or (lambda: None)
        self.proc: subprocess.Popen | None = None
        self.serving: dict | None = None          # {"id", "path", "started", "ready"}
        self.jobs: dict[str, Job] = {}
        self.api_key: str | None = None             # per start; only the hub knows it (never sent to the browser)
        self.lock = threading.RLock()
        self._hw: dict | None = None
        self._latest_cache: tuple[float, dict | None] = (0.0, None)

    # -- facts --------------------------------------------------------------------------------------
    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def hardware(self, refresh: bool = False) -> dict:
        if self._hw is None or refresh:
            self._hw = hardware()
        return self._hw

    def binary_info(self) -> dict:
        """Which llama-server runs, its build version, and whether config.local.toml pinned it."""
        managed = _newest_binary(self.bin_dir)
        cfg_bin = self.configured_binary if (self.configured_binary and self.configured_binary.is_file()) else None
        chosen: Path | None = None
        pinned = False
        if managed and cfg_bin:
            m_ver, c_ver = _probe_version(managed), _probe_version(cfg_bin)
            m_num, c_num = _build_num(m_ver or str(managed)), _build_num(c_ver or str(cfg_bin))
            if (m_num or 0) >= (c_num or 0) and (m_num or 0) > 0:
                chosen, pinned = managed, False
            else:
                chosen, pinned = cfg_bin, True
        elif managed:
            chosen, pinned = managed, False
        elif cfg_bin:
            chosen, pinned = cfg_bin, True
        ver = _probe_version(chosen) if chosen else None
        return {
            "path": str(chosen) if chosen else None,
            "version": ver,
            "build": _build_num(ver or (str(chosen) if chosen else "")),
            "pinned": pinned,
            "source": ("config" if pinned else "managed") if chosen else None,
        }

    def binary(self) -> Path | None:
        p = self.binary_info()["path"]
        return Path(p) if p else None

    def check_update(self, force: bool = False) -> dict:
        """Check GitHub for a newer official ggml-org/llama.cpp release for this computer (cached 1h)."""
        now = time.time()
        info = self.binary_info()
        if not force and self._latest_cache[1] is not None and now - self._latest_cache[0] < 3600:
            cached = dict(self._latest_cache[1])
            cached["current"] = info["version"]
            cached["current_build"] = info["build"]
            cached["update_available"] = bool(
                cached.get("latest_build") and (not info["build"] or cached["latest_build"] > info["build"])
            )
            return cached
        hw = self.hardware()
        head = {"User-Agent": "sage-os"}
        if os.environ.get("GITHUB_TOKEN"):
            head["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
        latest_tag = None
        try:
            rels = httpx.get(RELEASES, headers=head, timeout=15).json()
            if isinstance(rels, list):
                for rel in rels:
                    tag = rel.get("tag_name") or ""
                    if pick_asset(rel.get("assets", []), tag, hw):
                        latest_tag = tag
                        break
        except Exception:                      # noqa: BLE001 -- offline or rate-limited: report cleanly
            pass
        latest_build = _build_num(latest_tag or "")
        result = {
            "current": info["version"],
            "current_build": info["build"],
            "latest": latest_tag,
            "latest_build": latest_build,
            "update_available": bool(latest_build and (not info["build"] or latest_build > info["build"])),
        }
        if latest_tag:
            self._latest_cache = (now, result)
        return result

    # -- user-added model folders (persisted in engine/model_dirs.json) ----------------------------
    @property
    def _dirs_file(self) -> Path:
        return self.root / "model_dirs.json"

    def user_model_dirs(self) -> list[str]:
        try:
            data = json.loads(self._dirs_file.read_text(encoding="utf-8"))
            return [str(x) for x in data if isinstance(x, str) and x.strip()] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def add_model_dir(self, path: Path) -> list[str]:
        p = Path(path).expanduser().resolve()
        if not p.is_dir():
            raise EngineError(f"folder not found: {p}")
        if p == p.parent:
            raise EngineError("Pick a model folder, not the whole drive.")
        cur = self.user_model_dirs()
        sp = str(p)
        if not any(Path(x).resolve() == p for x in cur if Path(x).exists()):
            cur.append(sp)
            self.root.mkdir(parents=True, exist_ok=True)
            self._dirs_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return cur

    def remove_model_dir(self, path: str) -> list[str]:
        target = Path(path).expanduser()
        cur = self.user_model_dirs()
        nxt = [x for x in cur if x != path and Path(x) != target]
        self.root.mkdir(parents=True, exist_ok=True)
        self._dirs_file.write_text(json.dumps(nxt, indent=2), encoding="utf-8")
        return nxt

    def catalog(self) -> list[dict]:
        hw = self.hardware()
        rows = json.loads(CATALOG.read_text(encoding="utf-8"))
        for m in rows:
            m["fit"], m["need_gb"] = fit(m["size"], hw)
            m["installed"] = (self.models_dir / m["file"]).is_file()
        return rows

    def local_models(self) -> list[dict]:
        """GGUF files already on this computer: Sage OS folder, config model_dirs, user-added folders,
        and auto-detected common folders (LM Studio, Hugging Face, Jan, GPT4All, Hermes, Ollama)."""
        hw = self.hardware()
        catalog_files: set[str] = set()
        seen_inodes: set[tuple[int, int]] = set()
        seen_sigs: set[tuple[str, int, bytes]] = set()
        for m in self.catalog():
            cp = self.models_dir / m["file"]
            if cp.is_file():
                try:
                    rcp = cp.resolve()
                    catalog_files.add(_norm_path(rcp))
                    cst = rcp.stat()
                    if cst.st_ino:
                        seen_inodes.add((cst.st_dev, cst.st_ino))
                    seen_sigs.add((cp.stem.lower(), cst.st_size, _file_head(rcp)))
                except OSError:
                    pass

        roots: list[tuple[str, Path]] = []
        roots.append(("Sage OS", self.models_dir))
        for d in self.configured_model_dirs:
            roots.append((d.name or "Local", d))
        for d_str in self.user_model_dirs():
            p = Path(d_str)
            roots.append((p.name or "Local", p))
        roots.extend(common_model_dirs(self.hermes_home))

        out: list[dict] = []
        seen_files: set[str] = set()
        seen_ids: set[str] = set()
        seen_dirs: set[str] = set()
        max_scan_dirs = 4000

        for source_label, root_dir in roots:
            if len(seen_dirs) >= max_scan_dirs or not root_dir.is_dir():
                continue
            try:
                base = root_dir.resolve()
            except OSError:
                continue
            base_depth = len(base.parts)
            for dp, dns, fns in os.walk(base):
                cur_dir = Path(dp)
                try:
                    rd = cur_dir.resolve()
                except OSError:
                    dns[:] = []
                    continue
                nrd = _norm_path(rd)
                if nrd in seen_dirs or (len(rd.parts) - base_depth) > 6 or len(seen_dirs) >= max_scan_dirs:
                    dns[:] = []
                    continue
                seen_dirs.add(nrd)
                dns[:] = sorted(d for d in dns if d not in SKIP_WALK_DIRS and not d.startswith("."))

                ggufs = sorted(f for f in fns if f.lower().endswith(".gguf"))
                for fn in ggufs:
                    low = fn.lower()
                    if "mmproj" in low or low.endswith(".part") or "embeddinggemma" in low:
                        continue
                    p = cur_dir / fn
                    try:
                        rp = p.resolve()
                        nrp = _norm_path(rp)
                        if nrp in seen_files or nrp in catalog_files or not rp.is_file():
                            continue
                        st = rp.stat()
                    except OSError:
                        continue
                    ino = (st.st_dev, st.st_ino) if st.st_ino else None
                    if ino and ino in seen_inodes:
                        continue
                    stem = p.stem
                    size = st.st_size
                    # Multi-shard GGUF (model-00001-of-00003.gguf): list only shard 1 with combined size.
                    sm = SHARD_RE.search(stem)
                    if sm:
                        shard_idx, shard_total = int(sm.group(1)), int(sm.group(2))
                        if shard_idx != 1:
                            continue
                        prefix = stem[:sm.start()]
                        sep = stem[sm.start()]
                        width = len(sm.group(1))
                        total_size = 0
                        for k in range(1, shard_total + 1):
                            sp = cur_dir / f"{prefix}{sep}{k:0{width}d}-of-{shard_total:0{width}d}{p.suffix}"
                            if sp.is_file():
                                try:
                                    rsp = sp.resolve()
                                    sst = rsp.stat()
                                    total_size += sst.st_size
                                    seen_files.add(_norm_path(rsp))
                                    if sst.st_ino:
                                        seen_inodes.add((sst.st_dev, sst.st_ino))
                                except OSError:
                                    pass
                        size = total_size or size
                        label = prefix
                    else:
                        label = stem
                    sig = (label.lower(), size, _file_head(rp))
                    if sig in seen_sigs:
                        seen_files.add(nrp)
                        if ino:
                            seen_inodes.add(ino)
                        continue
                    seen_sigs.add(sig)
                    seen_files.add(nrp)
                    if ino:
                        seen_inodes.add(ino)
                    mid = "file:" + label
                    if mid in seen_ids:
                        mid = f"file:{cur_dir.name}/{label}"
                    n = 2
                    base_mid = mid
                    while mid in seen_ids:
                        mid = f"{base_mid} #{n}"
                        n += 1
                    seen_ids.add(mid)
                    state, need = fit(size, hw)
                    out.append({
                        "id": mid,
                        "label": label,
                        "path": str(rp),
                        "size": size,
                        "fit": state,
                        "need_gb": need,
                        "folder": str(cur_dir),
                        "source": source_label,
                    })

        # Also surface local Ollama GGUF models directly (works even when Ollama daemon is stopped).
        for om in scan_ollama_models(hw=hw):
            try:
                rp = Path(om["path"]).resolve()
                nrp = _norm_path(rp)
                st = rp.stat()
                ino = (st.st_dev, st.st_ino) if st.st_ino else None
            except OSError:
                continue
            if nrp not in seen_files and (not ino or ino not in seen_inodes) and om["id"] not in seen_ids:
                seen_files.add(nrp)
                if ino:
                    seen_inodes.add(ino)
                seen_ids.add(om["id"])
                out.append(om)

        out.sort(key=lambda m: (m["fit"] == "too big", m["label"].lower()))
        return out

    def status(self) -> dict:
        info = self.binary_info()
        with self.lock:
            serving = dict(self.serving) if self.serving else None
            if serving and self.proc and self.proc.poll() is not None:
                serving = None
            return {
                "hardware": self.hardware(),
                "binary": info["path"],
                "binary_version": info["version"],
                "binary_build": info["build"],
                "binary_pinned": info["pinned"],
                "latest_release": self._latest_cache[1],
                "model_dirs": self.user_model_dirs(),
                "port": self.port,
                "base_url": self.base_url,
                "serving": serving,
                "jobs": {k: j.public() for k, j in self.jobs.items()},
            }

    # -- downloads ------------------------------------------------------------------------------------
    def claim(self, key: str, kind: str, target: str) -> Job:
        """Register a download before its thread starts, so a second request is refused at once."""
        with self.lock:
            j = self.jobs.get(key)
            if j and j.state in ("queued", "running"):
                raise EngineError(f"{target} is already downloading")
            self.jobs[key] = j = Job(kind, target, state="queued")
        return j

    def _job(self, key: str, kind: str, target: str) -> Job:
        """The claimed job for this download (or a new one when called directly), now running."""
        with self.lock:
            j = self.jobs.get(key)
            if not (j and j.state == "queued"):
                j = self.claim(key, kind, target)
            j.state = "running"
        return j

    def cancel(self, key: str):
        j = self.jobs.get(key)
        if j:
            j.cancel.set()

    def _fetch(self, url: str, dest: Path, job: Job, sha256: str | None, size: int | None = None):
        """Resumable download to dest (via dest.part), checked against sha256 when given."""
        part = dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": "sage-os", **({"Range": f"bytes={have}-"} if have else {})}
        with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=httpx.Timeout(30, read=120)) as r:
            if r.status_code == 416:                       # already complete
                pass
            elif r.status_code not in (200, 206):
                raise EngineError(f"download failed: HTTP {r.status_code}")
            else:
                if r.status_code == 200:
                    have = 0                               # the server ignored Range: start over
                total = int(r.headers.get("content-length", 0)) + have
                job.total, job.done = total or (size or 0), have
                with open(part, "ab" if have else "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        if job.cancel.is_set():
                            job.state = "cancelled"
                            return
                        f.write(chunk)
                        job.done += len(chunk)
                        if job.done % (32 << 20) < len(chunk):
                            self.on_change()
        if size and part.stat().st_size != size:
            raise EngineError("download incomplete; try again to resume")
        if sha256:
            h = hashlib.sha256()
            with open(part, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 22), b""):
                    h.update(chunk)
            if h.hexdigest() != sha256.lower():
                part.unlink(missing_ok=True)
                raise EngineError("the download didn't match its checksum and was deleted")
        os.replace(part, dest)

    def install_binary(self) -> None:
        """Download the official llama.cpp build for this machine (runs in a worker thread)."""
        job = self._job("binary", "binary", "llama-server")
        try:
            hw = self.hardware()
            head = {"User-Agent": "sage-os"}
            if os.environ.get("GITHUB_TOKEN"):           # the build machines' self-check (shared IPs hit GitHub's limit)
                head["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
            rels = httpx.get(RELEASES, headers=head, timeout=30).json()
            for rel in rels:
                assets = pick_asset(rel.get("assets", []), rel["tag_name"], hw)
                if assets:
                    break
            else:
                raise EngineError("no llama.cpp release has a build for this computer")
            dl = self.root / "download"
            target = self.bin_dir / rel["tag_name"]
            for a in assets:
                digest = (a.get("digest") or "").removeprefix("sha256:")
                if not re.fullmatch(r"[0-9a-f]{64}", digest):     # an executable is never installed unchecked
                    raise EngineError(f"GitHub gave no SHA-256 for {a['name']}; not installing it")
                path = dl / a["name"]
                self._fetch(a["browser_download_url"], path, job, digest, a.get("size"))
                if job.state == "cancelled":
                    return
                target.mkdir(parents=True, exist_ok=True)
                safe_extract(path, target)
                path.unlink(missing_ok=True)
            for p in target.rglob(EXE):
                if os.name != "nt":
                    p.chmod(0o755)
            if not any(target.rglob(EXE)):
                raise EngineError("the download didn't contain llama-server")
            self._latest_cache = (0.0, None)
            job.state = "done"
        except Exception as exc:                          # noqa: BLE001 -- reported to the UI
            job.state, job.error = "failed", str(exc)
        finally:
            self.on_change()

    def download_model(self, model_id: str) -> None:
        m = next((x for x in self.catalog() if x["id"] == model_id), None)
        if not m:
            with self.lock:
                self.jobs.pop(f"model:{model_id}", None)
            raise EngineError(f"no model {model_id!r} in the catalog")
        job = self._job(f"model:{model_id}", "model", m["label"])
        try:
            self._fetch(HF_FILE.format(repo=m["repo"], file=m["file"]), self.models_dir / m["file"], job, m.get("sha256"), m.get("size"))
            if job.state != "cancelled":
                job.state = "done"
        except Exception as exc:                          # noqa: BLE001
            job.state, job.error = "failed", str(exc)
        finally:
            self.on_change()

    # -- serving --------------------------------------------------------------------------------------
    def resolve_model(self, model_id: str) -> Path:
        for m in self.catalog():
            if m["id"] == model_id and m["installed"]:
                return self.models_dir / m["file"]
        for m in self.local_models():
            if m["id"] == model_id:
                return Path(m["path"])
        raise EngineError(f"model {model_id!r} isn't on this computer yet")

    def start(self, model_id: str, small: bool = False) -> dict:
        """Serve a model. `small`: one 8K slot, for a micro model running beside a game (G1)."""
        b = self.binary()
        if not b:
            raise EngineError("llama-server isn't installed yet")
        path = self.resolve_model(model_id)
        self.stop()
        hw = self.hardware()
        # Locked down: llama-server answers any web page by default (CORS *, no key) and its /slots and web
        # UI can show recent prompts, which carry the user's notes. A fresh key per start, passed in the
        # environment (not the command line, which other processes can read); no web UI; no CORS origin.
        slots = 2 if has_gpu(hw) and not small else 1     # two on a GPU: a chat needn't wait behind a digest section
        ctx = SMALL_CTX if small else CTX
        args = [str(b), "-m", str(path), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(ctx * slots),
                "--jinja", "--alias", model_id, "-np", str(slots), "-ngl", "999" if hw["backend"] != "cpu" else "0",
                "--no-webui", "--cors-origins", "http://127.0.0.1:1"]
        self.api_key = secrets.token_urlsafe(32)
        env = {**os.environ, "LLAMA_API_KEY": self.api_key}
        self.root.mkdir(parents=True, exist_ok=True)
        log = open(self.root / "server.log", "ab")
        try:
            proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, cwd=str(b.parent), env=env,
                                    creationflags=NO_WINDOW)
        finally:
            log.close()
        with self.lock:
            self.proc = proc
            self.serving = {"id": model_id, "path": str(path), "started": time.time(), "ready": False, "pid": proc.pid,
                            "small": small}
        (self.root / "server.pid").write_text(str(proc.pid))
        return self.serving

    def reap_orphan(self) -> int | None:
        """A hub that was killed (not shut down) leaves its llama-server holding GPU memory. On the next start,
        stop the one recorded in server.pid, but only if that pid is still a llama-server. -> its pid."""
        pidfile = self.root / "server.pid"
        try:
            pid = int(pidfile.read_text())
        except (OSError, ValueError):
            return None
        pidfile.unlink(missing_ok=True)
        try:
            p = psutil.Process(pid)
            if p.name().lower() != EXE.lower():
                return None
            p.terminate()
            p.wait(10)
        except (psutil.Error, OSError):
            return None
        return pid

    def alive(self) -> bool:
        """Is the served model's process still running? Raises (and clears `serving`) if it died."""
        with self.lock:
            proc = self.proc
        if proc and proc.poll() is not None:
            with self.lock:
                self.serving, self.proc = None, None
            raise EngineError(f"llama-server stopped (exit {proc.returncode}); see {self.root / 'server.log'}")
        return True

    def check_ready(self) -> bool:
        """Poll llama-server's /health (it loads the model before answering)."""
        with self.lock:
            proc, serving = self.proc, self.serving
        if not proc or not serving:
            return False
        if proc.poll() is not None:
            with self.lock:
                self.serving, self.proc = None, None
            raise EngineError(f"llama-server stopped (exit {proc.returncode}); see {self.root / 'server.log'}")
        try:
            ok = httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=2).status_code == 200
        except httpx.HTTPError:
            ok = False
        if ok and not serving["ready"]:
            with self.lock:
                self.serving["ready"] = True
        return ok

    def stop(self):
        (self.root / "server.pid").unlink(missing_ok=True)
        with self.lock:
            proc, self.proc, self.serving = self.proc, None, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()

    def tail_log(self, lines: int = 200) -> dict:
        """Last N lines of llama-server's log (bounded to 64 KB) for the IDE terminal's Engine Logs toggle."""
        n = min(max(int(lines), 1), 500)
        log_file = self.root / "server.log"
        out: list[str] = []
        if log_file.is_file():
            try:
                size = log_file.stat().st_size
                with open(log_file, "rb") as f:
                    if size > 65536:
                        f.seek(size - 65536)
                        f.readline()  # discard partial first line
                    raw = f.read().decode("utf-8", errors="replace")
                out = raw.splitlines()[-n:]
            except OSError:
                out = []
        with self.lock:
            running = bool(self.serving and (not self.proc or self.proc.poll() is None))
            model = self.serving["id"] if self.serving else None
        return {"lines": out, "running": running, "model": model}


def safe_extract(archive: Path, dest: Path):
    """Unpack a zip or tar.gz, refusing paths that escape `dest`."""
    root = dest.resolve()

    def ok(name: str) -> bool:
        p = (dest / name).resolve()
        return p == root or root in p.parents
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            bad = [n for n in z.namelist() if not ok(n)]
            if bad:
                raise EngineError("archive has unsafe paths")
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            if any(not ok(m.name) for m in t.getmembers()):
                raise EngineError("archive has unsafe paths")
            t.extractall(dest, filter="data")              # also refuses links that point outside dest


# -- the embedding server (K14, D37) ---------------------------------------------------------------------------
EMBED_MODEL = {"id": "embeddinggemma-300m", "label": "EmbeddingGemma 300M", "repo": "ggml-org/embeddinggemma-300M-GGUF",
               "file": "embeddinggemma-300M-Q8_0.gguf", "size": 333590944,
               "sha256": "b5ce9d77a3fc4b3b39ccb5643c36777911cc4eb46a66962eadfa3f5f60490d63", "licence": "Gemma",
               "dims": 768}
EMBED_CTX = 2048          # EmbeddingGemma reads up to 2,048 tokens per text
EMBED_SLOTS = 2           # one for the indexer, one for searches (a query never waits behind a batch)


class EmbedEngine(LocalEngine):
    """A second llama-server that turns text into meaning-vectors for search (K14). It runs on the CPU only, with a
    quarter of the cores, so it works with the main engine off, beside a game and on a laptop, and never takes GPU
    memory. Its files live in <engine>/embed; the same binary serves both."""

    def __init__(self, root: Path, port: int = 8791, binary: str | None = None, on_change=None):
        super().__init__(root, port, binary, [], on_change)

    def binary(self) -> Path | None:
        """The newest managed build installed by the main engine, else the configured build."""
        managed = _newest_binary(self.root.parent / "bin")
        cfg_bin = self.configured_binary if (self.configured_binary and self.configured_binary.is_file()) else None
        if managed and cfg_bin:
            m_num = _build_num(_probe_version(managed) or str(managed)) or 0
            c_num = _build_num(_probe_version(cfg_bin) or str(cfg_bin)) or 0
            return managed if m_num >= c_num and m_num > 0 else cfg_bin
        return managed or cfg_bin

    @property
    def model_path(self) -> Path:
        return self.models_dir / EMBED_MODEL["file"]

    def installed(self) -> bool:
        return self.model_path.is_file()

    def download(self) -> None:
        job = self._job("model:embed", "model", EMBED_MODEL["label"])
        try:
            self._fetch(HF_FILE.format(repo=EMBED_MODEL["repo"], file=EMBED_MODEL["file"]), self.model_path, job,
                        EMBED_MODEL["sha256"], EMBED_MODEL["size"])
            if job.state != "cancelled":
                job.state = "done"
        except Exception as exc:                          # noqa: BLE001 -- shown in the search status
            job.state, job.error = "failed", str(exc)
        finally:
            self.on_change()

    def start(self, model_id: str = "embed", small: bool = False) -> dict:
        b = self.binary()
        if not b:
            raise EngineError("llama-server isn't installed yet (MODELS installs it)")
        if not self.installed():
            raise EngineError("the search model isn't downloaded yet")
        self.stop()
        threads = max(2, (os.cpu_count() or 4) // 4)
        args = [str(b), "-m", str(self.model_path), "--host", "127.0.0.1", "--port", str(self.port), "--embeddings",
                "--alias", "embed", "-c", str(EMBED_CTX * EMBED_SLOTS), "-b", str(EMBED_CTX), "-ub", str(EMBED_CTX),
                "-np", str(EMBED_SLOTS),
                "-ngl", "0", "--device", "none", "-t", str(threads), "--no-webui", "--cors-origins", "http://127.0.0.1:1"]
        self.api_key = secrets.token_urlsafe(32)
        env = {**os.environ, "LLAMA_API_KEY": self.api_key, "CUDA_VISIBLE_DEVICES": ""}
        self.root.mkdir(parents=True, exist_ok=True)
        log = open(self.root / "server.log", "ab")
        try:
            proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, cwd=str(b.parent), env=env,
                                    creationflags=NO_WINDOW)
        finally:
            log.close()
        with self.lock:
            self.proc = proc
            self.serving = {"id": "embed", "path": str(self.model_path), "started": time.time(), "ready": False,
                            "pid": proc.pid}
        (self.root / "server.pid").write_text(str(proc.pid))
        return self.serving
