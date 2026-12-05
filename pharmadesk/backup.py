"""Backups, restore and a data-health check."""
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from . import paths
from .core import BusinessError

KEEP = 30


def make_backup(conn, folder=None, tag="") -> Path:
    folder = Path(folder) if folder else paths.backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"kmpharma_{datetime.now():%Y%m%d_%H%M%S}{('_' + tag) if tag else ''}.db"
    out = sqlite3.connect(str(dest))
    try:
        conn.backup(out)
    finally:
        out.close()
    _prune(folder)
    return dest


def _prune(folder: Path):
    files = sorted(folder.glob("kmpharma_*.db"))
    for f in files[:-KEEP]:
        try:
            f.unlink()
        except OSError:
            pass


def list_backups(folder=None):
    folder = Path(folder) if folder else paths.backup_dir()
    return sorted(folder.glob("kmpharma_*.db"), reverse=True)


def restore_backup(conn, backup_file):
    """Safely replaces all data with a backup. A copy of the current data is saved first."""
    src = sqlite3.connect(str(backup_file))
    try:
        ok = src.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok" or not src.execute("SELECT name FROM sqlite_master WHERE name='parties'").fetchone():
            raise BusinessError("This is not a valid KM Pharma Desk backup file.")
        make_backup(conn, tag="before_restore")
        src.backup(conn)
    finally:
        src.close()


def integrity_report(conn):
    """Returns a list of problems; empty list means everything adds up."""
    p = []
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        p.append("The database file itself is damaged. Restore the latest backup.")
    for r in conn.execute(
            "SELECT i.name, b.batch_no, b.qty, COALESCE((SELECT SUM(qty_in-qty_out) FROM stock_moves m WHERE m.batch_id=b.id),0) mv "
            "FROM batches b JOIN items i ON i.id=b.item_id WHERE b.qty<>mv"):
        p.append(f"Stock mismatch: {r['name']} batch {r['batch_no']} shows {r['qty']} but movements add to {r['mv']}.")
    for t, col, lt in (("sales_invoices", "total", "SI"), ("purchase_bills", "total", "PB")):
        for r in conn.execute(
                f"SELECT h.id, h.{'inv_no' if lt == 'SI' else 'entry_no'} no, h.total, "
                f"COALESCE((SELECT debit+credit FROM ledger l WHERE l.doc_type='{lt}' AND l.doc_id=h.id),-1) lv "
                f"FROM {t} h WHERE h.status='ACTIVE'"):
            if abs(r["total"] - r["lv"]) > 0.005:
                p.append(f"Ledger mismatch on {r['no']}: bill {r['total']} vs ledger {r['lv']}.")
    for r in conn.execute("SELECT doc_type, doc_id, SUM(amount) a FROM alloc GROUP BY doc_type, doc_id"):
        tbl = {"SI": ("sales_invoices", "total"), "PB": ("purchase_bills", "total"), "OB": ("opening_bills", "amount")}[r["doc_type"]]
        t = conn.execute(f"SELECT {tbl[1]} FROM {tbl[0]} WHERE id=?", (r["doc_id"],)).fetchone()
        if t and r["a"] > t[0] + 0.01:
            p.append(f"Bill id {r['doc_id']} ({r['doc_type']}) has more money adjusted than its value.")
    return p
