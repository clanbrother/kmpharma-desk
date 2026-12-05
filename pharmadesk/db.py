"""SQLite database: schema, connection and transactions."""
import sqlite3
from contextlib import contextmanager

from . import paths
from .auth import seed_admin

SCHEMA = """
CREATE TABLE IF NOT EXISTS admin(
    id INTEGER PRIMARY KEY CHECK(id=1),
    username TEXT NOT NULL, salt TEXT NOT NULL, pwd_hash TEXT NOT NULL, iterations INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS company(
    id INTEGER PRIMARY KEY CHECK(id=1),
    name TEXT, address TEXT, city TEXT, state_code TEXT DEFAULT '33', gstin TEXT, phone TEXT,
    dl_no TEXT, email TEXT, bank_details TEXT, terms TEXT
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS counters(key TEXT PRIMARY KEY, value INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS salesmen(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, phone TEXT, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS manufacturers(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS parties(
    id INTEGER PRIMARY KEY,
    type TEXT NOT NULL CHECK(type IN ('C','S')),
    name TEXT NOT NULL, address TEXT, city TEXT, state_code TEXT DEFAULT '33',
    gstin TEXT, phone TEXT, dl_no TEXT,
    credit_limit REAL DEFAULT 0, credit_days INTEGER DEFAULT 0,
    opening_balance REAL DEFAULT 0, salesman_id INTEGER REFERENCES salesmen(id),
    give_free INTEGER DEFAULT 1,
    active INTEGER DEFAULT 1,
    UNIQUE(type, name)
);
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, mfr_id INTEGER REFERENCES manufacturers(id),
    pack TEXT, hsn TEXT, gst_rate REAL DEFAULT 12,
    schedule TEXT DEFAULT '' CHECK(schedule IN ('','H','H1','X')),
    mrp REAL DEFAULT 0, pur_rate REAL DEFAULT 0, sale_rate REAL DEFAULT 0,
    scheme_buy INTEGER DEFAULT 0, scheme_free INTEGER DEFAULT 0,
    min_stock INTEGER DEFAULT 0, rack TEXT, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS batches(
    id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
    batch_no TEXT NOT NULL, expiry TEXT NOT NULL,
    mrp REAL DEFAULT 0, pur_rate REAL DEFAULT 0, sale_rate REAL DEFAULT 0,
    qty INTEGER NOT NULL DEFAULT 0 CHECK(qty>=0),
    UNIQUE(item_id, batch_no)
);
CREATE TABLE IF NOT EXISTS stock_moves(
    id INTEGER PRIMARY KEY, date TEXT NOT NULL, item_id INTEGER NOT NULL, batch_id INTEGER NOT NULL,
    qty_in INTEGER DEFAULT 0, qty_out INTEGER DEFAULT 0,
    doc_type TEXT, doc_id INTEGER, doc_no TEXT, narration TEXT
);
CREATE TABLE IF NOT EXISTS sales_invoices(
    id INTEGER PRIMARY KEY, inv_no TEXT NOT NULL UNIQUE, date TEXT NOT NULL,
    customer_id INTEGER NOT NULL REFERENCES parties(id), salesman_id INTEGER REFERENCES salesmen(id),
    pay_mode TEXT DEFAULT 'CREDIT', interstate INTEGER DEFAULT 0,
    taxable REAL DEFAULT 0, cgst REAL DEFAULT 0, sgst REAL DEFAULT 0, igst REAL DEFAULT 0,
    round_off REAL DEFAULT 0, total REAL DEFAULT 0,
    status TEXT DEFAULT 'ACTIVE', narration TEXT, cancel_reason TEXT
);
CREATE TABLE IF NOT EXISTS sales_lines(
    id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL REFERENCES sales_invoices(id),
    item_id INTEGER NOT NULL REFERENCES items(id), batch_id INTEGER NOT NULL REFERENCES batches(id),
    qty INTEGER NOT NULL, free_qty INTEGER DEFAULT 0, rate REAL, mrp REAL, disc_pct REAL DEFAULT 0,
    gst_rate REAL, taxable REAL, cgst REAL, sgst REAL, igst REAL, amount REAL
);
CREATE TABLE IF NOT EXISTS purchase_bills(
    id INTEGER PRIMARY KEY, entry_no TEXT NOT NULL UNIQUE, bill_no TEXT NOT NULL, date TEXT NOT NULL,
    supplier_id INTEGER NOT NULL REFERENCES parties(id), interstate INTEGER DEFAULT 0,
    taxable REAL DEFAULT 0, cgst REAL DEFAULT 0, sgst REAL DEFAULT 0, igst REAL DEFAULT 0,
    round_off REAL DEFAULT 0, total REAL DEFAULT 0,
    status TEXT DEFAULT 'ACTIVE', narration TEXT, cancel_reason TEXT
);
CREATE TABLE IF NOT EXISTS purchase_lines(
    id INTEGER PRIMARY KEY, bill_id INTEGER NOT NULL REFERENCES purchase_bills(id),
    item_id INTEGER NOT NULL REFERENCES items(id), batch_id INTEGER NOT NULL REFERENCES batches(id),
    qty INTEGER NOT NULL, free_qty INTEGER DEFAULT 0, rate REAL, mrp REAL, disc_pct REAL DEFAULT 0,
    gst_rate REAL, taxable REAL, cgst REAL, sgst REAL, igst REAL, amount REAL
);
CREATE TABLE IF NOT EXISTS returns(
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('SR','PR')),
    doc_no TEXT NOT NULL UNIQUE, date TEXT NOT NULL, party_id INTEGER NOT NULL REFERENCES parties(id),
    interstate INTEGER DEFAULT 0, restock INTEGER DEFAULT 1, reason TEXT,
    taxable REAL DEFAULT 0, cgst REAL DEFAULT 0, sgst REAL DEFAULT 0, igst REAL DEFAULT 0,
    round_off REAL DEFAULT 0, total REAL DEFAULT 0, status TEXT DEFAULT 'ACTIVE'
);
CREATE TABLE IF NOT EXISTS return_lines(
    id INTEGER PRIMARY KEY, return_id INTEGER NOT NULL REFERENCES returns(id),
    item_id INTEGER NOT NULL, batch_id INTEGER NOT NULL, qty INTEGER NOT NULL,
    rate REAL, disc_pct REAL DEFAULT 0, gst_rate REAL,
    taxable REAL, cgst REAL, sgst REAL, igst REAL, amount REAL
);
CREATE TABLE IF NOT EXISTS receipts(
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('RC','PY')),
    doc_no TEXT NOT NULL UNIQUE, date TEXT NOT NULL, party_id INTEGER NOT NULL REFERENCES parties(id),
    amount REAL NOT NULL, mode TEXT DEFAULT 'CASH', ref TEXT, narration TEXT,
    auto_invoice_id INTEGER, status TEXT DEFAULT 'ACTIVE'
);
CREATE TABLE IF NOT EXISTS alloc(
    id INTEGER PRIMARY KEY, receipt_id INTEGER NOT NULL REFERENCES receipts(id),
    doc_type TEXT NOT NULL CHECK(doc_type IN ('SI','PB','OB')), doc_id INTEGER NOT NULL, amount REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS opening_bills(
    id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL REFERENCES parties(id), bill_no TEXT, date TEXT NOT NULL,
    amount REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger(
    id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL REFERENCES parties(id), date TEXT NOT NULL,
    doc_type TEXT NOT NULL, doc_id INTEGER NOT NULL, doc_no TEXT, debit REAL DEFAULT 0,
    credit REAL DEFAULT 0, narration TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY, ts TEXT DEFAULT (datetime('now','localtime')), action TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_batches_item ON batches(item_id);
CREATE INDEX IF NOT EXISTS ix_moves_batch ON stock_moves(batch_id);
CREATE INDEX IF NOT EXISTS ix_moves_item ON stock_moves(item_id, date);
CREATE INDEX IF NOT EXISTS ix_sl_inv ON sales_lines(invoice_id);
CREATE INDEX IF NOT EXISTS ix_pl_bill ON purchase_lines(bill_id);
CREATE INDEX IF NOT EXISTS ix_si_date ON sales_invoices(date);
CREATE INDEX IF NOT EXISTS ix_pb_date ON purchase_bills(date);
CREATE INDEX IF NOT EXISTS ix_ledger_party ON ledger(party_id, date);
CREATE INDEX IF NOT EXISTS ix_alloc_doc ON alloc(doc_type, doc_id);
"""


def connect(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or paths.db_path()), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None  # we manage transactions explicitly
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")  # safest against power cuts
    init_db(conn)
    return conn


# Schema changes made after the first release go here, one SQL statement per entry, never edited afterwards.
# Example: "ALTER TABLE items ADD COLUMN barcode TEXT"
MIGRATIONS: list = [
    "ALTER TABLE parties ADD COLUMN area TEXT",
    "ALTER TABLE parties ADD COLUMN email TEXT",
    # --- v1.1: everything G-Sales keeps about parties / items / documents, plus a full archive of the rest
    "ALTER TABLE parties ADD COLUMN ext_code TEXT",
    "ALTER TABLE parties ADD COLUMN pincode TEXT",
    "ALTER TABLE parties ADD COLUMN pan TEXT",
    "ALTER TABLE parties ADD COLUMN fssai TEXT",
    "ALTER TABLE parties ADD COLUMN contact_person TEXT",
    "ALTER TABLE parties ADD COLUMN mobile TEXT",
    "ALTER TABLE parties ADD COLUMN cd_percent REAL DEFAULT 0",
    "ALTER TABLE parties ADD COLUMN category TEXT",
    "ALTER TABLE parties ADD COLUMN extra TEXT",
    "ALTER TABLE items ADD COLUMN ext_code TEXT",
    "ALTER TABLE items ADD COLUMN generic_name TEXT",
    "ALTER TABLE items ADD COLUMN form TEXT",
    "ALTER TABLE items ADD COLUMN barcode TEXT",
    "ALTER TABLE items ADD COLUMN max_stock INTEGER DEFAULT 0",
    "ALTER TABLE items ADD COLUMN extra TEXT",
    "ALTER TABLE manufacturers ADD COLUMN ext_code TEXT",
    "ALTER TABLE manufacturers ADD COLUMN extra TEXT",
    "ALTER TABLE salesmen ADD COLUMN ext_code TEXT",
    "ALTER TABLE salesmen ADD COLUMN extra TEXT",
    "ALTER TABLE sales_invoices ADD COLUMN ext_key TEXT",
    "ALTER TABLE sales_invoices ADD COLUMN historical INTEGER DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN extra TEXT",
    "ALTER TABLE purchase_bills ADD COLUMN ext_key TEXT",
    "ALTER TABLE purchase_bills ADD COLUMN historical INTEGER DEFAULT 0",
    "ALTER TABLE purchase_bills ADD COLUMN extra TEXT",
    "ALTER TABLE returns ADD COLUMN ext_key TEXT",
    "ALTER TABLE returns ADD COLUMN historical INTEGER DEFAULT 0",
    "ALTER TABLE returns ADD COLUMN extra TEXT",
    "ALTER TABLE receipts ADD COLUMN ext_key TEXT",
    "ALTER TABLE receipts ADD COLUMN historical INTEGER DEFAULT 0",
    "ALTER TABLE sales_lines ADD COLUMN extra TEXT",
    "ALTER TABLE purchase_lines ADD COLUMN extra TEXT",
    "ALTER TABLE return_lines ADD COLUMN extra TEXT",
    """CREATE TABLE IF NOT EXISTS shakthi_archive(
        id INTEGER PRIMARY KEY, tbl TEXT NOT NULL, fy TEXT, data TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_arch_tbl ON shakthi_archive(tbl)",
    "CREATE INDEX IF NOT EXISTS ix_receipts_party ON receipts(party_id, date)",
    "CREATE INDEX IF NOT EXISTS ix_alloc_receipt ON alloc(receipt_id)",
    "CREATE INDEX IF NOT EXISTS ix_ob_party ON opening_bills(party_id)",
    "CREATE INDEX IF NOT EXISTS ix_sl_item ON sales_lines(item_id)",
    "CREATE INDEX IF NOT EXISTS ix_si_cust ON sales_invoices(customer_id, date)",
    "CREATE INDEX IF NOT EXISTS ix_pb_sup ON purchase_bills(supplier_id, date)",
    "ALTER TABLE sales_invoices ADD COLUMN td_pct REAL DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN cd_pct REAL DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN cd_amt REAL DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN freight REAL DEFAULT 0",
    "ALTER TABLE purchase_bills ADD COLUMN td_pct REAL DEFAULT 0",
    "ALTER TABLE purchase_bills ADD COLUMN cd_pct REAL DEFAULT 0",
    "ALTER TABLE purchase_bills ADD COLUMN cd_amt REAL DEFAULT 0",
    "ALTER TABLE purchase_bills ADD COLUMN freight REAL DEFAULT 0",
    "ALTER TABLE parties ADD COLUMN stop_days INTEGER DEFAULT 0",
    """CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('SO','PO','DC','PF')),
        doc_no TEXT NOT NULL UNIQUE, date TEXT NOT NULL, party_id INTEGER NOT NULL REFERENCES parties(id),
        status TEXT DEFAULT 'OPEN', narration TEXT, converted_to TEXT,
        taxable REAL DEFAULT 0, cgst REAL DEFAULT 0, sgst REAL DEFAULT 0, igst REAL DEFAULT 0, round_off REAL DEFAULT 0, total REAL DEFAULT 0,
        interstate INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS order_lines(
        id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), item_id INTEGER NOT NULL REFERENCES items(id),
        batch_id INTEGER, qty INTEGER NOT NULL, free_qty INTEGER DEFAULT 0, rate REAL DEFAULT 0, disc_pct REAL DEFAULT 0,
        gst_rate REAL DEFAULT 12, taxable REAL DEFAULT 0, cgst REAL DEFAULT 0, sgst REAL DEFAULT 0, igst REAL DEFAULT 0, amount REAL DEFAULT 0)""",
    "CREATE INDEX IF NOT EXISTS ix_ol_order ON order_lines(order_id)",
    "ALTER TABLE return_lines ADD COLUMN mrp REAL DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN tcs_pct REAL DEFAULT 0",
    "ALTER TABLE sales_invoices ADD COLUMN tcs_amt REAL DEFAULT 0",
    """CREATE TABLE IF NOT EXISTS banks(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, branch TEXT, account_no TEXT, ifsc TEXT,
        opening REAL DEFAULT 0, active INTEGER DEFAULT 1)""",
    """CREATE TABLE IF NOT EXISTS schemes(
        id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id), buy INTEGER NOT NULL, free INTEGER NOT NULL,
        from_date TEXT, to_date TEXT, note TEXT, active INTEGER DEFAULT 1)""",
    "CREATE INDEX IF NOT EXISTS ix_schemes_item ON schemes(item_id)",
    """CREATE TABLE IF NOT EXISTS vouchers(
        id INTEGER PRIMARY KEY, doc_no TEXT NOT NULL UNIQUE, date TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('EXP','CONTRA','INC')),
        head TEXT, from_acc TEXT, to_acc TEXT, amount REAL NOT NULL, narration TEXT, status TEXT DEFAULT 'ACTIVE')""",
    "ALTER TABLE receipts ADD COLUMN bank_id INTEGER",
    "ALTER TABLE receipts ADD COLUMN returned_on TEXT",
    "ALTER TABLE parties ADD COLUMN bank_name TEXT",
    "ALTER TABLE parties ADD COLUMN bank_acc TEXT",
    "ALTER TABLE parties ADD COLUMN bank_ifsc TEXT",
]


def _migrate(conn: sqlite3.Connection) -> None:
    ver = conn.execute("PRAGMA user_version").fetchone()[0] or 1   # 0 = a database created before versioning = baseline
    target = 1 + len(MIGRATIONS)
    if ver < target:
        try:
            from . import backup
            backup.make_backup(conn, tag=f"before_upgrade_v{ver}")   # safety copy before changing the data layout
        except Exception:
            pass
        with transaction(conn):
            for sql in MIGRATIONS[ver - 1:]:
                conn.execute(sql)
    if (conn.execute("PRAGMA user_version").fetchone()[0] or 0) != target:
        conn.execute(f"PRAGMA user_version={target}")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    with transaction(conn):
        seed_admin(conn)
        if not conn.execute("SELECT 1 FROM company WHERE id=1").fetchone():
            conn.execute(
                "INSERT INTO company(id,name,city,state_code) VALUES(1,'KM PHARMA','Chennai','33')"
            )


@contextmanager
def transaction(conn: sqlite3.Connection):
    """All-or-nothing block. Nested use becomes a savepoint."""
    if conn.in_transaction:
        name = f"sp{id(object())}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield
            conn.execute(f"RELEASE {name}")
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
