# PyInstaller recipe for the hub inside the desktop app (F1, D38). Run from the repo root after `npm run build` in ui/:
#   hub\.venv\Scripts\python -m PyInstaller hub/packaging/sage-os-hub.spec --noconfirm --distpath build --workpath build/work
# Output: build/sage-os-hub/ (an executable plus _internal/), which the desktop app ships as its "hub" resource.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parents[1]
if not (ROOT / "ui" / "dist" / "index.html").is_file():
    raise SystemExit("build the UI first: cd ui && npm run build")

datas = [(str(ROOT / "config.toml"), "."), (str(ROOT / "ui" / "dist"), "ui/dist")]
binaries = []
# the model catalog straight from the source tree: an installed package only has it if its package data was declared
datas += [(str(ROOT / "hub" / "sage_os_hub" / "engine" / "catalog.json"), "sage_os_hub/engine")]
datas += [(str(ROOT / "hub" / "sage_os_hub" / "pricing.json"), "sage_os_hub")]
_builtin_google = ROOT / "hub" / "sage_os_hub" / "google_oauth_builtin.json"
if _builtin_google.is_file():
    datas += [(str(_builtin_google), "sage_os_hub")]
datas += copy_metadata("keyring")      # keyring finds its OS backends (Windows, macOS) through its entry points
_pdf_datas, _pdf_bins, _pdf_hidden = collect_all("pypdfium2_raw")    # PDFium shared library for offline OCR (S2)
datas += _pdf_datas
binaries += _pdf_bins
hidden = (collect_submodules("sage_os_hub") + collect_submodules("uvicorn") + collect_submodules("mcp", filter=lambda n: not n.startswith("mcp.cli"))
          + collect_submodules("claude_agent_sdk") + collect_submodules("keyring")    # keyring picks its OS backend at run time
          + collect_submodules("zeroconf") + collect_submodules("ifaddr")             # devices finding each other (P1)
          + collect_submodules("pypdfium2") + list(_pdf_hidden))

a = Analysis([str(ROOT / "hub" / "packaging" / "run_hub.py")], pathex=[str(ROOT / "hub")], datas=datas, binaries=binaries,
             hiddenimports=hidden, excludes=["tkinter", "pytest", "PyInstaller"], noarchive=False)
pyz = PYZ(a.pure)
# On Windows, console=False hides the cmd.exe window. On macOS, console=False links PyInstaller's windowed
# bootloader (runw), which registers with AppKit/WindowServer and spawns a separate "sage-os-hub" Dock icon
# on every update; console=True uses the headless UNIX CLI bootloader so only Sage OS.app appears in the Dock.
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="sage-os-hub", console=(sys.platform != "win32"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="sage-os-hub", upx=False)
