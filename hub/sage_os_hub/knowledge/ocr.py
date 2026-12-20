"""Offline local OCR (S2, D57): extract text from scanned PDFs and images using the OS's built-in
recognition engines — zero cloud calls, zero model downloads, works offline out of the box.

  * macOS:   Apple Vision framework (`VNRecognizeTextRequest`) via built-in `osascript -l JavaScript`
             (runs on Apple Silicon Neural Engine / CPU on every macOS 11+ Mac without Xcode CLT).
  * Windows: Built-in WinRT `Windows.Media.Ocr.OcrEngine` via PowerShell (Windows 10/11).
  * Linux:   `tesseract` CLI when installed on PATH (also used as fallback if native engine is absent).

PDF scanned pages are rendered selectively via `pypdfium2` — only pages with fewer than
`MIN_TEXT_CHARS` non-whitespace characters from `pypdf` are rasterized and OCR'd, so regular
text-based PDFs incur zero OCR overhead.
"""
from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

log = logging.getLogger("sage_os")

MIN_TEXT_CHARS = 60          # PDF pages with fewer non-whitespace chars than this trigger OCR
MAX_OCR_PAGES = 40           # cap per-PDF OCR pages so giant scanned books never hang a sync
OCR_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic"}

# macOS Apple Vision OCR via JXA (receives image path as argv[0], never interpolated).
_MACOS_VISION_JXA = r"""
ObjC.import('Foundation');
ObjC.import('Vision');

function run(argv) {
  if (!argv || argv.length === 0) return '';
  var imgPath = argv[0];
  var url = $.NSURL.fileURLWithPath(imgPath);
  var req = $.VNRecognizeTextRequest.alloc.init;
  req.recognitionLevel = $.VNRequestTextRecognitionLevelAccurate;
  req.usesLanguageCorrection = true;
  var handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
  var err = Ref();
  var ok = handler.performRequestsError($.NSArray.arrayWithObject(req), err);
  if (!ok) return '';
  var results = req.results;
  var count = results ? results.count : 0;
  var lines = [];
  for (var i = 0; i < count; i++) {
    var obs = results.objectAtIndex(i);
    var cands = obs.topCandidates(1);
    if (cands && cands.count > 0) {
      var s = ObjC.unwrap(cands.objectAtIndex(0).string);
      if (s) lines.push(s);
    }
  }
  return lines.join('\n');
}
"""

# Windows built-in WinRT OCR via PowerShell (reads image path from $env:SAGE_OCR_IMG).
_WINDOWS_OCR_PS = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$imgPath = $env:SAGE_OCR_IMG
if (-not $imgPath -or -not (Test-Path -LiteralPath $imgPath)) { exit 0 }

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
  $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  return $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { exit 0 }
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
if ($null -ne $res -and $null -ne $res.Lines) {
  ($res.Lines | ForEach-Object { $_.Text }) -join "`n"
}
"""


def ocr_backend() -> dict[str, object]:
    """Detect the best available offline OCR engine on this computer."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        return {"available": True, "engine": "macos-vision"}
    if sys.platform == "win32" and (shutil.which("powershell") or shutil.which("pwsh")):
        return {"available": True, "engine": "windows-ocr"}
    if shutil.which("tesseract"):
        return {"available": True, "engine": "tesseract"}
    return {"available": False, "engine": None}


def _clean_ocr_text(text: str) -> str:
    """Normalize whitespace and drop trailing noise from OCR output."""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in (text or "").replace("\r\n", "\n").splitlines()]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def ocr_image(path: Path, timeout: int = 30) -> str:
    """Run offline OCR on a single image file. Returns extracted text (empty string on failure/blank)."""
    p = Path(path)
    if not p.is_file():
        return ""
    backend = ocr_backend()
    if not backend["available"]:
        return ""
    engine = backend["engine"]
    try:
        if engine == "macos-vision":
            proc = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", _MACOS_VISION_JXA, "--", str(p.resolve())],
                capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
            )
            if proc.returncode != 0:
                log.debug("macos-vision OCR failed on %s: %s", p.name, (proc.stderr or "")[:200])
                return ""
            return _clean_ocr_text(proc.stdout)

        if engine == "windows-ocr":
            shell = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
            env = os.environ.copy()
            env["SAGE_OCR_IMG"] = str(p.resolve())
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_OCR_PS],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, stdin=subprocess.DEVNULL, env=env, creationflags=flags,
            )
            if proc.returncode != 0:
                log.debug("windows-ocr failed on %s: %s", p.name, (proc.stderr or "")[:200])
                return ""
            return _clean_ocr_text(proc.stdout)

        if engine == "tesseract":
            proc = subprocess.run(
                ["tesseract", str(p.resolve()), "stdout", "--oem", "1", "--psm", "3"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, stdin=subprocess.DEVNULL,
            )
            if proc.returncode != 0:
                log.debug("tesseract OCR failed on %s: %s", p.name, (proc.stderr or "")[:200])
                return ""
            return _clean_ocr_text(proc.stdout)
    except (subprocess.TimeoutExpired, OSError) as exc:
        log.debug("OCR error on %s (%s): %s", p.name, engine, exc)
    return ""


def ocr_pdf_pages(
    path: Path,
    page_indices: list[int],
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    max_pages: int = MAX_OCR_PAGES,
    scale: float = 2.0,
) -> dict[int, str]:
    """Rasterize selected 0-based PDF pages with pypdfium2 and run offline OCR on each.

    Returns {page_idx: extracted_text} for pages that yielded non-empty text.
    """
    if not page_indices or not ocr_backend()["available"]:
        return {}
    try:
        import pypdfium2 as pdfium
    except ImportError:
        log.debug("pypdfium2 not installed; skipping PDF OCR")
        return {}

    targets = [i for i in page_indices if i >= 0][:max_pages]
    if not targets:
        return {}

    results: dict[int, str] = {}
    pdf = pdfium.PdfDocument(str(path))
    try:
        n_pages = len(pdf)
        valid = [i for i in targets if i < n_pages]
        total = len(valid)
        with tempfile.TemporaryDirectory(prefix="sage-ocr-") as tmp:
            tmp_dir = Path(tmp)
            for done, idx in enumerate(valid, 1):
                if progress_cb:
                    progress_cb(done, total)
                page = pdf[idx]
                try:
                    bitmap = page.render(scale=scale)
                    pil_img = bitmap.to_pil()
                    img_path = tmp_dir / f"page_{idx + 1}.png"
                    pil_img.save(img_path, format="PNG")
                    pil_img.close()
                finally:
                    page.close()
                txt = ocr_image(img_path)
                img_path.unlink(missing_ok=True)
                if txt:
                    results[idx] = txt
    finally:
        pdf.close()
    return results


def extract_pdf_with_ocr(
    path: Path,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    max_pages: int = MAX_OCR_PAGES,
) -> tuple[str, bool, int]:
    """Extract PDF text via pypdf, automatically running offline OCR on low-text/scanned pages.

    Returns `(full_text, used_ocr, ocr_page_count)`.
    Regular text PDFs take 0 ms of OCR work because every page has >= MIN_TEXT_CHARS chars.
    """
    from pypdf import PdfReader

    with contextlib.redirect_stderr(io.StringIO()):
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ValueError("encrypted PDF")
        pages = [(p.extract_text() or "") for p in reader.pages]

    low_text = [i for i, txt in enumerate(pages) if len(re.sub(r"\s+", "", txt)) < MIN_TEXT_CHARS]
    ocr_count = 0
    if low_text and ocr_backend()["available"]:
        ocr_map = ocr_pdf_pages(path, low_text, progress_cb=progress_cb, max_pages=max_pages)
        for idx, ocr_txt in ocr_map.items():
            if ocr_txt.strip():
                pages[idx] = f"[OCR · p. {idx + 1}]\n{ocr_txt}"
                ocr_count += 1

    return "\n\n".join(pages), ocr_count > 0, ocr_count
