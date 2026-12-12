"""Report HTML -> PDF with the browser already on the machine. Owner: P3 (Task 3).

render(html_path, pdf_path) -> str | None      name of the renderer that ran, or None (HTML only)
find_browser() -> tuple[str, str] | None        (renderer name, executable)

Microsoft Edge or Google Chrome in headless mode prints the page (`--print-to-pdf`). No Python
package, no browser download: Edge ships with Windows and is what the browser test already uses.
Order: the PDF_BROWSER setting (a full path), then Edge, then Chrome / Chromium. With
REPORT_PDF=false, or no browser, or a failed print, the caller keeps the HTML report (its
content is the same) and records renderer "html" so the fallback is visible.

The page is our own template with every image inlined as a data: URI, so the browser needs no
network: it runs with a throwaway profile, extensions and background networking off, and a
timeout. A PDF's bytes differ between renders (creation date); its content does not.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ...config import get_settings

log = logging.getLogger("inspect_chain.report")

TIMEOUT_SECONDS = 90

_WINDOWS = [
    ("edge", r"Microsoft\Edge\Application\msedge.exe"),
    ("chrome", r"Google\Chrome\Application\chrome.exe"),
]
_PATH_NAMES = [("edge", "msedge"), ("edge", "microsoft-edge"), ("chrome", "google-chrome"),
               ("chrome", "chrome"), ("chromium", "chromium"), ("chromium", "chromium-browser")]


def find_browser() -> tuple[str, str] | None:
    configured = get_settings().PDF_BROWSER.strip()
    if configured:
        return ("configured", configured) if Path(configured).is_file() else None
    for name, rel in _WINDOWS:
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                     os.environ.get("LOCALAPPDATA")):
            if base and (Path(base) / rel).is_file():
                return name, str(Path(base) / rel)
    for name, exe in _PATH_NAMES:
        found = shutil.which(exe)
        if found:
            return name, found
    return None


def _wait_for_pdf(pdf_path: Path, deadline: float) -> None:
    """Until the file starts with %PDF-, ends with %%EOF and its size is stable, or the deadline."""
    last = -1
    while time.monotonic() < deadline:
        if pdf_path.is_file():
            data = pdf_path.read_bytes()
            if data[:5] == b"%PDF-" and data.rstrip().endswith(b"%%EOF") and len(data) == last:
                return
            last = len(data)
        time.sleep(0.25)


def render(html_path: Path, pdf_path: Path) -> str | None:
    """Print html_path to pdf_path. Returns e.g. "edge-headless", or None when no PDF was made."""
    if not get_settings().REPORT_PDF:
        return None
    browser = find_browser()
    if browser is None:
        log.warning("report pdf: no Edge or Chrome found; keeping the HTML report")
        return None
    name, exe = browser
    pdf_path.unlink(missing_ok=True)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    # the profile may still be in use by a browser process that outlives the launcher: never fail on cleanup
    with tempfile.TemporaryDirectory(prefix="ic-pdf-", ignore_cleanup_errors=True) as profile:
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-background-networking", "--disable-sync",
               f"--user-data-dir={profile}", "--no-pdf-header-footer",
               f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
        try:
            subprocess.run(cmd, check=False, timeout=TIMEOUT_SECONDS, capture_output=True)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("report pdf: %s failed (%s); keeping the HTML report", name, type(exc).__name__)
            return None
        # On Windows msedge.exe can hand the job to another Edge process and return at once (seen
        # while an Edge update is pending): wait, within the same timeout, for a complete PDF.
        _wait_for_pdf(pdf_path, deadline)
    if not pdf_path.is_file() or pdf_path.read_bytes()[:5] != b"%PDF-":
        log.warning("report pdf: %s produced no PDF; keeping the HTML report", name)
        pdf_path.unlink(missing_ok=True)
        return None
    log.info("report pdf: rendered with %s", name)
    return f"{name}-headless"
