"""Read a Shakthi G-Sales SQL Server backup (.bak) directly - no SQL Server needed.

A native, uncompressed SQL Server backup holds the database's 8 KB pages. We find the data pages, read the
system tables to learn each table's name and columns, then decode the rows we need (items, customers,
suppliers, batch stock, ledger balances). Read-only: the .bak file is never changed.
"""
import collections
import datetime
import decimal
import mmap
import struct

from .core import BusinessError

class Bak:
    def __init__(self, path):
        self.f = open(path, 'rb'); self.m = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        self.pages = {}   # pageNo -> offset
        size = len(self.m); base = 7680
        for off in range(base, size - 8192 + 1, 8192):
            m = self.m
            if m[off] != 1 or not (1 <= m[off+1] <= 20): continue
            pno, fid = struct.unpack_from('<IH', m, off+32)
            if fid != 1: continue
            self.pages.setdefault(pno, off)
    def page(self, n): o = self.pages[n]; return self.m[o:o+8192]
    def records(self, pno):
        p = self.page(pno); slots = struct.unpack_from('<H', p, 22)[0]
        for i in range(slots):
            so = struct.unpack_from('<H', p, 8192 - 2*(i+1))[0]
            if so < 96 or so >= 8192: continue
            yield so, p



def leaf_pages(b):
    """object_id -> list of (index_id, pageno) for leaf level (level 0) data pages"""
    out = collections.defaultdict(list)
    for pno, off in b.pages.items():
        p = b.m[off:off+8192]
        if p[1] in (1, 2) and p[0] == 1 or p[1] == 1:
            pass
        if p[1] != 1: continue           # type 1 = data page
        obj = struct.unpack_from('<I', p, 24)[0]
        idx = struct.unpack_from('<H', p, 6)[0]
        lvl = p[3]
        if idx in (0, 1) and lvl == 0:
            out[obj].append(pno)
    return out

def recs(b, pno):
    p = b.page(pno)
    slots = struct.unpack_from('<H', p, 22)[0]
    for i in range(slots):
        so = struct.unpack_from('<H', p, 8192 - 2*(i+1))[0]
        if so < 96 or so >= 8192: continue
        st = p[so]
        if (st >> 1) & 7 not in (0,):   # primary records only
            continue
        yield p, so

def raw_record(p, so):
    st = p[so]
    fix_end = struct.unpack_from('<H', p, so+2)[0]
    ncols = struct.unpack_from('<H', p, so+fix_end)[0]
    nb = (ncols+7)//8
    nullmap = p[so+fix_end+2: so+fix_end+2+nb]
    pos = so+fix_end+2+nb
    vars_ = []
    if st & 0x20:
        nvar = struct.unpack_from('<H', p, pos)[0]
        ends = struct.unpack_from('<%dH' % nvar, p, pos+2)
        start = pos+2+2*nvar
        for e in ends:
            comp = e & 0x8000
            e &= 0x7fff
            vars_.append(bytes(p[start: so+e])); start = so+e
    return bytes(p[so+4: so+fix_end]), bytes(nullmap), ncols, vars_

def u16(s): return s.decode('utf-16le', 'replace')


VAR = {167, 231, 165, 34, 35, 99, 241, 98}
def fixed_len(xt, ln, prec):
    if xt in (106, 108): return 5 if prec<=9 else 9 if prec<=19 else 13 if prec<=28 else 17
    return {56:4,127:8,52:2,48:1,61:8,58:4,60:8,122:4,62:8,59:4,36:16,40:3,189:8,175:ln,239:ln,173:ln,104:0}.get(xt, ln)

def decode(cols, fx, nullmap, ncols, vars_):
    cols = sorted(cols)
    out = {}
    off = 0; vi = 0; bitn = 0; bitbyte = None; bitidx = 0
    nullbit = lambda i: (nullmap[i>>3] >> (i&7)) & 1 if (i>>3) < len(nullmap) else 0
    # fixed first
    plan = []
    for idx,(cid,name,xt,ln,pr,sc) in enumerate(cols):
        plan.append((idx,cid,name,xt,ln,pr,sc, xt in VAR or (ln == -1)))
    pos = 0; bitpos = 0; bits_in = 0
    for idx,cid,name,xt,ln,pr,sc,isvar in plan:
        if isvar: continue
        if xt == 104:
            if bits_in % 8 == 0:
                curbyte = fx[pos] if pos < len(fx) else 0; pos += 1
            bits_in += 1
            val = bool((curbyte >> ((bits_in-1) % 8)) & 1)
            out[name] = None if nullbit(idx) else val
            continue
        l = fixed_len(xt, ln, pr)
        raw = fx[pos:pos+l]; pos += l
        out[name] = None if nullbit(idx) else conv(xt, raw, pr, sc)
    vi = 0
    for idx,cid,name,xt,ln,pr,sc,isvar in plan:
        if not isvar: continue
        if vi >= len(vars_):
            out[name] = None; continue
        raw = vars_[vi]; vi += 1
        out[name] = None if nullbit(idx) else conv(xt, raw, pr, sc)
    return out

def conv(xt, raw, pr, sc):
    try:
        if xt in (56,): return struct.unpack('<i', raw)[0]
        if xt == 127: return struct.unpack('<q', raw)[0]
        if xt == 52: return struct.unpack('<h', raw)[0]
        if xt == 48: return raw[0]
        if xt == 62: return struct.unpack('<d', raw)[0]
        if xt == 59: return struct.unpack('<f', raw)[0]
        if xt == 60: return struct.unpack('<q', raw)[0] / 10000
        if xt == 122: return struct.unpack('<i', raw)[0] / 10000
        if xt == 61:
            t, d = struct.unpack('<Ii', raw)
            return (datetime.datetime(1900,1,1)+datetime.timedelta(days=d, seconds=t/300)).strftime('%Y-%m-%d %H:%M:%S')
        if xt == 58:
            m, d = struct.unpack('<Hh', raw)
            return (datetime.datetime(1900,1,1)+datetime.timedelta(days=d, minutes=m)).strftime('%Y-%m-%d %H:%M:%S')
        if xt in (106,108):
            sign = raw[0]; v = int.from_bytes(raw[1:], 'little')
            return float(decimal.Decimal(v).scaleb(-sc)) * (1 if sign else -1)
        if xt in (231, 239, 99): return raw.decode('utf-16le','replace').rstrip(' ')
        if xt in (167, 175, 35): return raw.decode('cp1252','replace').rstrip(' ')
        if xt == 40:
            d = int.from_bytes(raw,'little'); return (datetime.date(1,1,1)+datetime.timedelta(days=d)).isoformat()
        return raw.hex()
    except Exception as e:
        return None

def table_rows(b, cols, pages):
    for pno in pages:
        for p,so in recs(b,pno):
            fx,nm,nc,vs = raw_record(p,so)
            yield decode(cols, fx, nm, nc, vs)


class Catalog:
    """Table names, columns and data pages of one backup."""

    def __init__(self, path):
        self.b = Bak(path)
        if len(self.b.pages) < 100:
            raise BusinessError("This does not look like a SQL Server backup of a G-Sales database (or it is a compressed backup).")
        byid = collections.defaultdict(list)
        for pno, off in self.b.pages.items():
            p = self.b.m[off:off + 8192]
            if p[1] == 1:
                byid[(struct.unpack_from('<I', p, 24)[0], struct.unpack_from('<H', p, 6)[0])].append(pno)
        for k in byid:
            byid[k].sort()
        if (34, 1) not in byid and (34, 0) not in byid:
            raise BusinessError("Could not find the table list inside this backup.")
        sysobj = byid.get((34, 1)) or byid.get((34, 0))
        self.tables = {}      # object id -> name
        for pno in sysobj:
            for p, so in recs(self.b, pno):
                fx, nm, nc, vs = raw_record(p, so)
                if len(fx) < 15:
                    continue
                oid = struct.unpack_from('<i', fx, 0)[0]
                if fx[13:15] == b'U ' and vs:
                    self.tables[oid] = u16(vs[0])
        self.cols = collections.defaultdict(list)
        for pno in byid.get((41, 1)) or byid.get((41, 0)) or []:
            for p, so in recs(self.b, pno):
                fx, nm, nc, vs = raw_record(p, so)
                if len(fx) < 19:
                    continue
                oid, num, colid = struct.unpack_from('<ihi', fx, 0)
                if oid in self.tables and num == 0:
                    nmv = u16(vs[0]) if vs and len(vs[0]) else f"_dropped{colid}"
                    self.cols[oid].append((colid, nmv, fx[10], struct.unpack_from('<h', fx, 15)[0], fx[17], fx[18]))
        au = {}
        for pno in byid.get((7, 0), []):
            for p, so in recs(self.b, pno):
                fx, nm, nc, vs = raw_record(p, so)
                if len(fx) < 17:
                    continue
                auid, typ = struct.unpack_from('<qb', fx, 0)
                au[auid] = (typ, struct.unpack_from('<q', fx, 9)[0])
        rs = {}
        for pno in byid.get((5, 0), []):
            for p, so in recs(self.b, pno):
                fx, nm, nc, vs = raw_record(p, so)
                if len(fx) < 17:
                    continue
                rid, ot, maj, mn = struct.unpack_from('<qbii', fx, 0)
                rs[rid] = (maj, mn)
        self.pages = {}
        for a, (typ, owner) in au.items():
            if typ != 1 or owner not in rs:
                continue
            maj, mn = rs[owner]
            if maj in self.tables and mn in (0, 1):
                self.pages[maj] = byid.get(((a >> 16) & 0xffffffff, (a >> 48) & 0xffff), [])
        self.by_name = {n.upper(): o for o, n in self.tables.items()}

    def has(self, name):
        return name.upper() in self.by_name

    def rows(self, name):
        o = self.by_name.get(name.upper())
        if o is None:
            return
        yield from table_rows(self.b, self.cols[o], self.pages.get(o, []))
