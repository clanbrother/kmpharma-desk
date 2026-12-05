"""Where the app keeps its data. On Windows: %APPDATA%\\KMPharmaDesk."""
import os
from pathlib import Path

FOLDER = "KMPharmaDesk"


def data_dir() -> Path:
    env = os.environ.get("PHARMADESK_HOME")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("APPDATA", str(Path.home()))) / FOLDER
    else:
        p = Path.home() / ".kmpharmadesk"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "pharmadesk.db"


def sub_dir(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def backup_dir() -> Path:
    return sub_dir("backups")


def invoice_dir() -> Path:
    return sub_dir("invoices")


def export_dir() -> Path:
    return sub_dir("exports")
