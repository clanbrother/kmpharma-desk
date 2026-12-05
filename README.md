# KM Pharma Desk

Wholesale pharma billing for Windows: sales, purchase, batch/expiry stock, GST invoices, receipts, returns, reports, import from Shakthi G-Sales, backups.

Sign in: user **KMPHARMA** / password **KM@2026** (change it in Settings > Password & data check).

## Run it
1. Install Python 3.10+ from python.org (tick "Add to PATH").
2. Double-click `run.bat` (first run installs what it needs).

## Make a proper .exe
Double-click `build_windows.bat`. Result: `dist\KMPharmaDesk\KMPharmaDesk.exe`.

## First install on Windows (from the GitHub release)
1. Download `KMPharmaDesk-windows.zip` from the latest release on GitHub and extract it to `C:\KMPharma` (not Program Files).
2. Open `C:\KMPharma\KMPharmaDesk\KMPharmaDesk.exe` and pin a shortcut to the desktop.
3. After that, updates arrive by themselves: an **Update** button appears at the bottom-left when a new version is out.

## Publishing a new version (done by Claude)
Push the code, then create the tag `vX.Y.Z`. GitHub builds the Windows program and publishes the release.
Database changes go in `db.MIGRATIONS` so existing data upgrades safely (a backup is taken first).

## Where your data lives
`%APPDATA%\KMPharmaDesk\` — `pharmadesk.db`, `backups\`, `invoices\`, `exports\`.
A backup is made every time you close the app (last 30 kept). Copy backups to a pen drive from Settings > Backup.

## Moving from Shakthi
Settings > Import data. Import in this order: Medicines, Customers, Suppliers, Batch-wise stock, Outstanding bills. Excel, CSV and DBF files are accepted. Keep old history in G-Sales; bring over current stock and balances only.

## Tests
`python -m pytest tests`
