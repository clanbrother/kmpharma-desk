"""Single admin login. The password is only ever stored as a salted PBKDF2 hash."""
import hashlib
import hmac
import os
import time

ADMIN_USERNAME = "KMPHARMA"
# Salted hash of the initial admin password (the plain text is not kept in the code).
_SEED_SALT = "212a536df827d9008593eb267c68c118"
_SEED_HASH = "56c1e59399cbe27bdbb53d3e811c2d3802a3ed5357e438a62c7ef303c855eac7"
ITERATIONS = 200_000

_failures = 0
_locked_until = 0.0


def hash_password(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS).hex()


def seed_admin(conn) -> None:
    """Create the admin record on first run."""
    row = conn.execute("SELECT 1 FROM admin WHERE id=1").fetchone()
    if not row:
        conn.execute(
            "INSERT INTO admin(id, username, salt, pwd_hash, iterations) VALUES(1,?,?,?,?)",
            (ADMIN_USERNAME, _SEED_SALT, _SEED_HASH, ITERATIONS),
        )


def lock_seconds_left() -> int:
    return max(0, int(_locked_until - time.time()))


def verify_login(conn, username: str, password: str) -> bool:
    """True when the credentials are right. 5 wrong tries lock the screen for 30 seconds."""
    global _failures, _locked_until
    if lock_seconds_left() > 0:
        return False
    row = conn.execute("SELECT username, salt, pwd_hash, iterations FROM admin WHERE id=1").fetchone()
    ok = False
    if row:
        calc = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(row["salt"]), row["iterations"]
        ).hex()
        ok = (
            username.strip().upper() == row["username"].upper()
            and hmac.compare_digest(calc, row["pwd_hash"])
        )
    if ok:
        _failures = 0
        return True
    _failures += 1
    if _failures >= 5:
        _failures = 0
        _locked_until = time.time() + 30
    return False


def change_password(conn, old: str, new: str) -> None:
    if len(new) < 6:
        raise ValueError("New password must be at least 6 characters.")
    row = conn.execute("SELECT username, salt, pwd_hash, iterations FROM admin WHERE id=1").fetchone()
    calc = hashlib.pbkdf2_hmac(
        "sha256", old.encode("utf-8"), bytes.fromhex(row["salt"]), row["iterations"]
    ).hex()
    if not hmac.compare_digest(calc, row["pwd_hash"]):
        raise ValueError("Current password is wrong.")
    salt = os.urandom(16)
    conn.execute(
        "UPDATE admin SET salt=?, pwd_hash=?, iterations=? WHERE id=1",
        (salt.hex(), hash_password(new, salt), ITERATIONS),
    )
