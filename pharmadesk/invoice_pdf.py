"""A4 GST tax invoice and generic report PDFs."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import paths
from .core import amount_in_words, fmt_date, fmt_expiry, indian
from .masters import get_company
from .trading import get_invoice

INK = colors.HexColor("#1b2b27")
BRAND = colors.HexColor("#1f6f5c")


def _style(size=8, bold=False, align=0):
    return ParagraphStyle("x", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size, leading=size + 2, alignment=align, textColor=INK)


def invoice_pdf(conn, inv_id, out_path=None) -> Path:
    inv = get_invoice(conn, inv_id)
    co = get_company(conn)
    out = Path(out_path) if out_path else paths.invoice_dir() / (inv["inv_no"].replace("/", "-") + ".pdf")
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=12 * mm,
                            title=f"Invoice {inv['inv_no']}")
    st = _style
    story = []
    head = [[Paragraph(f"<b>{co.get('name','')}</b><br/>{co.get('address','')}<br/>GSTIN: {co.get('gstin','')} &nbsp; DL: {co.get('dl_no','')}<br/>Phone: {co.get('phone','')}", st(9)),
             Paragraph("<b>TAX INVOICE</b>" + ("<br/><font color='red'>CANCELLED</font>" if inv["status"] != "ACTIVE" else ""), st(14, True, 2))]]
    t = Table(head, colWidths=[130 * mm, 60 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .6, INK), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t]
    bill = [[Paragraph(f"<b>Bill to:</b> {inv['cust_name']}{(' - ' + inv['cust_area']) if inv.get('cust_area') else ''}<br/>{inv['cust_address'] or ''} {inv['cust_city'] or ''}<br/>GSTIN: {inv['cust_gstin'] or '-'} &nbsp; DL: {inv['cust_dl'] or '-'}", st(9)),
             Paragraph(f"<b>Invoice no:</b> {inv['inv_no']}<br/><b>Date:</b> {fmt_date(inv['date'])}<br/><b>Mode:</b> {'Credit' if inv['pay_mode']=='CREDIT' else inv['pay_mode'].title()}<br/><b>Salesman:</b> {inv['salesman'] or '-'}", st(9))]]
    t = Table(bill, colWidths=[130 * mm, 60 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .6, INK), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 3 * mm)]
    rows = [["#", "Item", "Pack", "Batch", "Exp", "Qty", "Free", "MRP", "Rate", "Disc%", "GST%", "Amount"]]
    for i, l in enumerate(inv["lines"], 1):
        rows.append([i, Paragraph(l["item"], st(7.5)), l["pack"] or "", l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free_qty"] or "",
                     f"{l['mrp']:.2f}", f"{l['rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}", indian(l["taxable"])])
    t = Table(rows, colWidths=[7 * mm, 55 * mm, 15 * mm, 20 * mm, 12 * mm, 11 * mm, 11 * mm, 14 * mm, 14 * mm, 11 * mm, 10 * mm, 20 * mm], repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4f1ed")), ("GRID", (0, 0), (-1, -1), .3, colors.grey),
                           ("ALIGN", (5, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [t, Spacer(1, 3 * mm)]
    # GST summary by rate
    by = {}
    for l in inv["lines"]:
        e = by.setdefault(l["gst_rate"], [0, 0, 0, 0])
        e[0] += l["taxable"]; e[1] += l["cgst"]; e[2] += l["sgst"]; e[3] += l["igst"]
    g = [["GST %", "Taxable", "CGST", "SGST", "IGST"]] + [[f"{k:g}", indian(v[0]), indian(v[1]), indian(v[2]), indian(v[3])] for k, v in sorted(by.items())]
    gt = Table(g, colWidths=[16 * mm, 24 * mm, 20 * mm, 20 * mm, 20 * mm])
    gt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), .3, colors.grey), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f3f2"))]))
    tot = [["Taxable", indian(inv["taxable"])], ["CGST", indian(inv["cgst"])], ["SGST", indian(inv["sgst"])], ["IGST", indian(inv["igst"])]]
    if inv.get("td_pct"):
        tot.insert(0, [f"Trade discount {inv['td_pct']:g}% (applied)", ""])
    if inv.get("cd_amt"):
        tot.append([f"Cash discount {inv.get('cd_pct') or 0:g}%", "-" + indian(inv["cd_amt"])])
    if inv.get("freight"):
        tot.append(["Freight", indian(inv["freight"])])
    if inv.get("tcs_amt"):
        tot.append([f"TCS {inv.get('tcs_pct') or 0:g}%", indian(inv["tcs_amt"])])
    tot += [["Round off", f"{inv['round_off']:+.2f}"], ["NET TOTAL", indian(inv["total"])]]
    tt = Table(tot, colWidths=[28 * mm, 30 * mm])
    tt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                            ("LINEABOVE", (0, -1), (-1, -1), .6, INK)]))
    side = Table([[gt, tt]], colWidths=[110 * mm, 80 * mm]); side.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [side, Spacer(1, 3 * mm), Paragraph(f"<b>Amount in words:</b> {amount_in_words(inv['total'])}", st(8.5))]
    story += [Spacer(1, 4 * mm), Paragraph("Goods once sold will not be taken back or exchanged except as per the return policy. Subject to Chennai jurisdiction. "
                                           "Drugs sold on this invoice are as per Drugs & Cosmetics Act. E. &amp; O.E.", st(7)),
              Spacer(1, 8 * mm), Paragraph(f"For <b>{co.get('name','')}</b><br/><br/>Authorised signatory", st(8, False, 2))]
    doc.build(story)
    return out


def table_pdf(title, columns, rows, out_path, subtitle=""):
    out = Path(out_path)
    doc = SimpleDocTemplate(str(out), pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm, title=title)
    sty = getSampleStyleSheet()
    story = [Paragraph(f"<b>{title}</b>", sty["Title"])]
    if subtitle:
        story.append(Paragraph(subtitle, sty["Normal"]))
    story.append(Spacer(1, 3 * mm))
    data = [columns] + [[Paragraph(str(c), _style(7)) if isinstance(c, str) and len(c) > 22 else (f"{c:,.2f}" if isinstance(c, float) else c) for c in r] for r in rows]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4f1ed")), ("GRID", (0, 0), (-1, -1), .25, colors.grey),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9f8")])]))
    story.append(t)
    doc.build(story)
    return out
