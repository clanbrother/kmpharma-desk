"""Export data to Excel / CSV so it is never locked in."""
import csv
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import reports
from .core import fmt_expiry


def write_table(path, columns, rows, title="Sheet1"):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(columns); w.writerows(rows)
        return path
    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = title[:31]
    ws.append(columns)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1F6F5C")
    for r in rows:
        ws.append(r)
    for i, col in enumerate(columns, 1):
        w = max([len(str(col))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)])
        ws.column_dimensions[get_column_letter(i)].width = min(max(10, w + 2), 45)
    ws.freeze_panes = "A2"
    wb.save(path)
    return path


def export_everything(conn, path):
    """One Excel workbook: items, customers, suppliers, stock, outstanding, sales, purchases."""
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    def sheet(name, cols, rows):
        ws = wb.create_sheet(name[:31]); ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append(r)
    sheet("Items", ["Name", "Company", "Pack", "HSN", "GST %", "Schedule", "MRP", "PTR", "Purchase rate", "Scheme", "Min stock", "Rack"],
          [[r[0], r[1] or "", r[2], r[3], r[4], r[5], r[6], r[7], r[8], f"{r[9]}+{r[10]}" if r[9] else "", r[11], r[12]] for r in conn.execute(
              "SELECT i.name, m.name, i.pack, i.hsn, i.gst_rate, i.schedule, i.mrp, i.sale_rate, i.pur_rate, i.scheme_buy, i.scheme_free, i.min_stock, i.rack "
              "FROM items i LEFT JOIN manufacturers m ON m.id=i.mfr_id ORDER BY i.name")])
    for t, nm in (("C", "Customers"), ("S", "Suppliers")):
        sheet(nm, ["Name", "Area", "Address", "City", "State", "GSTIN", "Phone", "Email", "DL no", "Credit limit", "Credit days"],
              [list(r) for r in conn.execute("SELECT name,area,address,city,state_code,gstin,phone,email,dl_no,credit_limit,credit_days FROM parties WHERE type=? ORDER BY name", (t,))])
    sheet("Stock", *reports.stock_report(conn))
    sheet("Customer outstanding", *reports.outstanding(conn, "C"))
    sheet("Supplier outstanding", *reports.outstanding(conn, "S"))
    sheet("Sales", *reports.sales_register(conn, "1900-01-01", "2999-12-31"))
    sheet("Purchases", *reports.purchase_register(conn, "1900-01-01", "2999-12-31"))
    wb.save(path)
    return path
