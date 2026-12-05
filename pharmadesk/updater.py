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


LOG_NAME = "update_check.log"


def _log(msg: str):
    try:
        from . import paths
        from datetime import datetime
        with open(paths.data_dir() / LOG_NAME, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
    except Exception:
        pass


def _contexts():
    """Different ways to verify GitHub's certificate. Some antivirus / office networks re-sign HTTPS traffic with
    certificates the strict default check rejects, so we try gentler (still verified) options before giving up."""
    import ssl
    yield "default", ssl.create_default_context()
    c = ssl.create_default_context()
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    yield "relaxed-strict", c
    try:
        import certifi
        yield "certifi", ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass


def _open(url, timeout):
    """urlopen with fallbacks. Returns (response, error_text)."""
    last = None
    for name, ctx in _contexts():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "KMPharmaDesk", "Accept": "application/vnd.github+json"})
            return urllib.request.urlopen(req, timeout=timeout, context=ctx), None
        except Exception as e:           # noqa: BLE001
            last = f"{name}: {type(e).__name__}: {e}"
            _log(f"open {url} failed ({last})")
    return None, last


def _curl(url, out_path=None, timeout=60):
    """Windows 10/11 ship curl.exe, which uses the Windows certificate store. Last resort."""
    import shutil
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if not exe:
        return None
    cmd = [exe, "-sSL", "--max-time", str(timeout), "-A", "KMPharmaDesk"] + (["-o", str(out_path)] if out_path else []) + [url]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(cmd, capture_output=True, timeout=timeout + 10, creationflags=flags)
    if r.returncode != 0:
        _log(f"curl failed: {r.stderr.decode('utf-8', 'replace')[:200]}")
        return None
    return b"" if out_path else r.stdout


def _get_json(url, timeout):
    resp, err = _open(url, timeout)
    if resp:
        with resp:
            return json.loads(resp.read().decode("utf-8")), None
    raw = _curl(url, timeout=timeout)
    if raw:
        return json.loads(raw.decode("utf-8")), None
    return None, err or "could not reach github.com"


def _latest_from_redirect(timeout):
    """No-API fallback: github.com/<repo>/releases/latest redirects to .../tag/<version>."""
    resp, err = _open(f"https://github.com/{REPO}/releases/latest", timeout)
    if resp:
        with resp:
            tag = resp.geturl().rstrip("/").split("/")[-1]
        return {"tag_name": tag, "assets": [{"name": ASSET_NAME, "browser_download_url": f"https://github.com/{REPO}/releases/download/{tag}/{ASSET_NAME}"}]}
    return None


def check_latest_detail(timeout=10, current=APP_VERSION):
    """Returns (found_or_None, error_text_or_None). error is None when GitHub was reached (even if there is no newer version)."""
    data, err = _get_json(API, timeout)
    if data is None or "tag_name" not in data:
        data = _latest_from_redirect(timeout)
        if data is None:
            _log(f"check failed: {err}")
            return None, err or "could not reach github.com"
    found = _pick(data, current)
    _log(f"check ok: latest={data.get('tag_name')} current={current} newer={bool(found)}")
    return found, None


def check_latest(timeout=10, current=APP_VERSION):
    """Returns {'version','url','notes'} when a newer release exists, else None. Never raises."""
    try:
        return check_latest_detail(timeout, current)[0]
    except Exception as e:               # noqa: BLE001
        _log(f"check crashed: {e}")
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
    resp, err = _open(url, 60)
    if resp:
        with resp, open(dest, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk); done += len(chunk)
                if progress:
                    progress(done, total)
    elif _curl(url, dest, timeout=600) is None:
        raise RuntimeError(f"Could not download the update ({err}).")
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
