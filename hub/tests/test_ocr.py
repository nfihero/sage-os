"""Offline local OCR tests (S2, D57): real image OCR, selective scanned-PDF OCR via pypdfium2,
SourceLibrary indexing of images/scans, Quick Brief on scanned PDFs, and selfcheck hardening."""
from __future__ import annotations

import io
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from sage_os_hub.app import create_app
from sage_os_hub.config import Config
from sage_os_hub.knowledge import ocr as ocr_mod
from sage_os_hub.knowledge.sources import SourceLibrary, SourceSpec, extract_text
from sage_os_hub.knowledge.summarize import inspect_file

H = {"x-sage-os": "1"}


def _render_text_image(lines: list[str], path: Path, fmt: str = "PNG") -> Path:
    """Create a crisp high-contrast image (or image-only scanned PDF) with printed text."""
    img = Image.new("RGB", (1400, 420), "white")
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(candidate).is_file():
            font = ImageFont.truetype(candidate, 40)
            break
    if font is None:
        font = ImageFont.load_default(size=36)
    y = 40
    for line in lines:
        draw.text((50, y), line, fill="black", font=font)
        y += 70
    img.save(path, format=fmt)
    return path


def _digital_pdf(text: str) -> bytes:
    """One-page digital PDF with selectable text (>= 60 non-space chars)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def test_ocr_backend_detection():
    info = ocr_mod.ocr_backend()
    assert isinstance(info, dict)
    assert "available" in info and "engine" in info
    assert info["available"] is True
    assert info["engine"] in {"macos-vision", "windows-ocr", "tesseract"}


def test_real_image_and_scanned_pdf_ocr(tmp_path):
    lines = [
        "ACME CORP QUARTERLY REPORT",
        "Revenue grew 24 percent to 88 million dollars.",
        "Operating margin reached 31 percent in Q4.",
    ]
    png = _render_text_image(lines, tmp_path / "whiteboard.png", fmt="PNG")
    txt = ocr_mod.ocr_image(png)
    assert "ACME" in txt.upper()
    assert "88" in txt and "31" in txt

    scan_pdf = _render_text_image(lines, tmp_path / "scanned_report.pdf", fmt="PDF")
    info = inspect_file(scan_pdf)
    assert info["pages"] == 1
    assert info["scanned"] is True

    extracted, used_ocr, ocr_pages = ocr_mod.extract_pdf_with_ocr(scan_pdf)
    assert used_ocr is True
    assert ocr_pages == 1
    assert "[OCR · p. 1]" in extracted
    assert "ACME" in extracted.upper()
    assert "88" in extracted


def test_digital_pdf_skips_ocr_completely(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ocr_mod, "ocr_pdf_pages", lambda *a, **kw: calls.append(1) or {})
    pdf = tmp_path / "digital.pdf"
    pdf.write_bytes(
        _digital_pdf(
            "Discounted cash flow valuation computes enterprise value from projected free cash flows and WACC."
        )
    )
    text, used_ocr, ocr_pages = ocr_mod.extract_pdf_with_ocr(pdf)
    assert used_ocr is False
    assert ocr_pages == 0
    assert calls == []
    assert "enterprise value" in text


def test_source_library_indexes_images_and_scanned_pdfs(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    _render_text_image(
        ["FINANCE LECTURE SLIDES", "Weighted Average Cost of Capital formula"],
        folder / "lecture_slide.png",
        fmt="PNG",
    )
    _render_text_image(
        ["VALUATION EXAM HANDOUT", "Terminal value using Gordon Growth Model"],
        folder / "handout_scan.pdf",
        fmt="PDF",
    )
    # Non-text blank image should be skipped cleanly in copied external folders
    Image.new("RGB", (200, 200), "white").save(folder / "blank_photo.jpg", format="JPEG")

    spec = SourceSpec("drive", folder, copy=True)
    lib = SourceLibrary(tmp_path / "sources", [spec], tmp_path / "sources.db")
    stats = lib.sync("drive")
    assert stats["indexed"] == 2

    hits_png = lib.search("Weighted Average")["results"]
    assert any(h["path"] == "lecture_slide.png" for h in hits_png)

    hits_pdf = lib.search("Gordon Growth")["results"]
    assert any(h["path"] == "handout_scan.pdf" for h in hits_pdf)

    summary = lib.summary()
    assert summary["ocr"]["available"] is True
    skipped = {s["path"]: s["reason"] for s in summary["sources"][0]["skipped"]}
    assert "blank_photo.jpg" in skipped and skipped["blank_photo.jpg"].startswith("image")


def test_quick_brief_runs_on_scanned_pdf_via_offline_ocr(tmp_path, monkeypatch):
    seen_prompts: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        payload = json.loads(req.content)
        seen_prompts.append(payload["messages"][-1]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [{
                    "message": {
                        "content": "## Summary\nAcme Corp reported $88M Q4 revenue with 31% operating margin [p. 1]."
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 90, "completion_tokens": 30},
            },
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    class MockClient:
        def __init__(self, *a, **kw):
            kw["transport"] = transport
            self._c = real_client(*a, **kw)

        async def __aenter__(self):
            return await self._c.__aenter__()

        async def __aexit__(self, *a):
            return await self._c.__aexit__(*a)

    monkeypatch.setattr("sage_os_hub.knowledge.summarize.httpx.AsyncClient", MockClient)

    cfg = Config(
        data_dir=tmp_path / "data",
        library=tmp_path / "library",
        hermes_home=tmp_path / "hermes",
        claude_enabled=False,
        hermes_profiles=[],
        engine_enabled=False,
        model_providers=[{"id": "mock", "label": "Mock Local", "base_url": "http://mock.local/v1", "kind": "local", "models": ["mock-4b"]}],
    )
    app = create_app(cfg, start_adapters=False)

    scan_pdf = _render_text_image(
        [
            "ACME CORP EARNINGS RELEASE",
            "Total Q4 revenue reached 88 million dollars (+24 percent YoY).",
            "Operating margin expanded to 31 percent across all regions.",
        ],
        tmp_path / "acme_scan.pdf",
        fmt="PDF",
    )

    with TestClient(app, base_url="http://127.0.0.1") as c:
        up = c.post("/api/bookshelf/files?name=acme_scan.pdf", content=scan_pdf.read_bytes(), headers=H)
        assert up.status_code == 200
        body = up.json()
        assert body["scanned"] is True
        assert body["ocr_available"] is True

        br = c.post(
            "/api/briefs",
            json={
                "source": "library",
                "path": "acme_scan.pdf",
                "style": "financial",
                "provider": "mock",
                "model": "mock-4b",
            },
            headers=H,
        )
        assert br.status_code == 200, br.text
        bid = br.json()["id"]
        deadline = time.time() + 10
        job = br.json()
        while time.time() < deadline and job["status"] == "running":
            time.sleep(0.05)
            job = c.get(f"/api/briefs/{bid}").json()
        assert job["status"] == "done"
        assert job["scanned"] is True
        assert "$88M" in (job["markdown"] or "")
        assert seen_prompts and "[OCR · p. 1]" in seen_prompts[0]


def test_selfcheck_includes_swarms_files_and_ocr(tmp_path):
    from sage_os_hub import selfcheck

    out = tmp_path / "selfcheck.json"
    code = selfcheck.run(out, with_engine=False)
    data = json.loads(out.read_text(encoding="utf-8"))
    names = {ch["check"]: ch for ch in data["checks"]}
    assert "swarms, bookshelf files, and offline OCR engine" in names
    assert names["swarms, bookshelf files, and offline OCR engine"]["ok"] is True
    assert names["swarms, bookshelf files, and offline OCR engine"]["detail"]["ocr"]["available"] is True
    # Keychain check may fail on headless Linux without gnome-keyring; verify our new check + hub checks passed.
    for k in ("the hub starts on an empty data folder", "swarms, bookshelf files, and offline OCR engine"):
        assert names[k]["ok"] is True
    assert code in (0, 1)
