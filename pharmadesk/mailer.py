"""Email an invoice PDF to the customer.

Two ways, because a web browser / mailto link can never attach a file by itself:
  1. SMTP (recommended): set it up once in Settings > Email (Gmail + app password). The PDF is attached and sent.
  2. Fallback: open the default mail program with To/Subject/Body filled in and show the PDF in its folder so it can be dragged in.
"""
import smtplib
import ssl
import urllib.parse
from email.message import EmailMessage
from pathlib import Path

from .core import BusinessError

KEYS = ("smtp_host", "smtp_port", "smtp_user", "smtp_password", "smtp_from_name")


def get_config(conn) -> dict:
    rows = conn.execute("SELECT key,value FROM settings WHERE key LIKE 'smtp_%'").fetchall()
    cfg = {r["key"]: r["value"] or "" for r in rows}
    return {k: cfg.get(k, "") for k in KEYS}


def save_config(conn, cfg: dict):
    with conn:
        for k in KEYS:
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (k, str(cfg.get(k, "") or "").strip()))


def is_configured(conn) -> bool:
    c = get_config(conn)
    return bool(c["smtp_host"] and c["smtp_user"] and c["smtp_password"])


def default_subject_body(inv, company_name):
    subject = f"Invoice {inv['inv_no']} from {company_name}"
    body = (f"Dear {inv['cust_name']},\n\nPlease find attached invoice {inv['inv_no']} dated {inv['date'][8:10]}/{inv['date'][5:7]}/{inv['date'][:4]} "
            f"for Rs. {inv['total']:,.2f}.\n\nThank you for your business.\n\nRegards,\n{company_name}")
    return subject, body


def send_smtp(conn, to_addr: str, subject: str, body: str, pdf_path) -> None:
    c = get_config(conn)
    if not (c["smtp_host"] and c["smtp_user"] and c["smtp_password"]):
        raise BusinessError("Email is not set up yet. Go to Settings > Email.")
    port = int(c["smtp_port"] or 587)
    msg = EmailMessage()
    msg["From"] = f"{c['smtp_from_name']} <{c['smtp_user']}>" if c["smtp_from_name"] else c["smtp_user"]
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)
    p = Path(pdf_path)
    msg.add_attachment(p.read_bytes(), maintype="application", subtype="pdf", filename=p.name)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(c["smtp_host"], port, context=ctx, timeout=30) as s:
                s.login(c["smtp_user"], c["smtp_password"]); s.send_message(msg)
        else:
            with smtplib.SMTP(c["smtp_host"], port, timeout=30) as s:
                s.starttls(context=ctx); s.login(c["smtp_user"], c["smtp_password"]); s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise BusinessError("The email server refused the login. For Gmail use an App Password (not your normal password).")
    except (OSError, smtplib.SMTPException) as e:
        raise BusinessError(f"Could not send the email: {e}")


def mailto_url(to_addr, subject, body) -> str:
    q = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(to_addr)}?{q}"
