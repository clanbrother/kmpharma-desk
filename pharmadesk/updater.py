"""Self-update from GitHub Releases (public repo). Data is stored outside the program folder, so updating never touches it."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import APP_VERSION

REPO = "clanbrother/kmpharma-desk"
ASSET_NAME = "KMPharmaDesk-windows.zip"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


def parse_version(v: str):
    v = (v or "").strip().lstrip("vV")
    parts = []
    for p in v.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def can_self_update() -> bool:
    return bool(getattr(sys, "frozen", False)) and os.name == "nt"


def check_latest(timeout=8, current=APP_VERSION):
    """Returns {'version','url','notes'} when a newer release exists, else None. Never raises (no internet is normal)."""
    try:
        req = urllib.request.Request(API, headers={"User-Agent": "KMPharmaDesk", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return _pick(data, current)
    except Exception:
        return None


def _pick(data: dict, current=APP_VERSION):
    ver = data.get("tag_name", "")
    if not is_newer(ver, current):
        return None
    for a in data.get("assets", []):
        if a.get("name") == ASSET_NAME:
            return {"version": ver.lstrip("vV"), "url": a["browser_download_url"], "notes": (data.get("body") or "").strip()}
    return None


def download(url: str, progress=None) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="kmpd_update_"))
    dest = tmp / ASSET_NAME
    req = urllib.request.Request(url, headers={"User-Agent": "KMPharmaDesk"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk); done += len(chunk)
            if progress:
                progress(done, total)
    with zipfile.ZipFile(dest) as z:
        if z.testzip() is not None:
            raise RuntimeError("The downloaded update is damaged. Please try again.")
        z.extractall(tmp / "new")
    # the zip holds a single KMPharmaDesk folder
    root = tmp / "new"
    inner = [p for p in root.iterdir() if p.is_dir()]
    src = inner[0] if len(inner) == 1 and not any(p.is_file() for p in root.iterdir()) else root
    if not (src / "KMPharmaDesk.exe").exists():
        raise RuntimeError("The update file is not a valid KM Pharma Desk package.")
    return src


def apply_and_restart(new_dir: Path):
    """Windows only. Writes a helper script that waits for this program to close, copies the new files over it, and starts it again."""
    install = Path(sys.executable).parent
    bat = new_dir.parent / "apply_update.bat"
    bat.write_text(
        "@echo off\r\n"
        "timeout /t 3 /nobreak >nul\r\n"
        f'robocopy "{new_dir}" "{install}" /E /IS /IT /R:5 /W:2 /NFL /NDL /NJH /NJS >nul\r\n'
        f'start "" "{install}\\KMPharmaDesk.exe"\r\n'
        "exit /b 0\r\n", encoding="ascii")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True)
