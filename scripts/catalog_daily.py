#!/usr/bin/env python3
"""Beget: a private, locked daily worker. The public directory only holds published files."""
from __future__ import annotations

import collections
import datetime as dt
import fcntl
import json
import os
import re
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lib'))
import photo_provenance as provenance
import sync_itigris as sync

STATE = ROOT / 'state'
SITE = ROOT.parent / 'public_html'
CATALOG = SITE / 'assets/data/catalog.json'
MOSCOW = dt.timezone(dt.timedelta(hours=3))
BUCKETS = ('moyka', 'petrovsky')


def now():
    return dt.datetime.now(MOSCOW)


def load(path, default=None):
    if not path.exists() and default is not None:
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode()


def save(path, data, public=False):
    if not isinstance(data, bytes):
        data = encode(data)
    if path.is_symlink():
        raise ValueError('symlink')
    if path.exists() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=STATE, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), 0o644 if public else 0o600)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def check(test, code):
    if not test:
        raise ValueError(code)


def reports(day):
    env = load(STATE / 'itigris.json')
    client = sync.ItigrisClient("https://optima.itigris.ru/refaced",
                                 env['ITIGRIS_LOGIN'], env['ITIGRIS_PASSWORD'])
    client.authenticate()
    client.today = day
    data = []
    for kind in sync.REPORT_TYPES:
        book = client.fetch_report_xls(kind, list(sync.DEPARTMENTS))
        sheet = book.sheet_by_index(0)
        dates = {d for i in range(min(sheet.nrows, 7)) for v in sheet.row_values(i)
                 for d in re.findall(r'\b\d{2}\.\d{2}\.\d{4}\b', str(v))}
        check(day in dates, 'stale report')
        part = sync.parse_report_sheet(book, kind)
        check({p["boutique"] for p in part} == set(BUCKETS), 'missing boutique')
        data.extend(part)
    return data


def identity(p):
    return [p[k].casefold().strip() for k in ('brand','modelRaw','type','color','lens','size','material')]


def index(items):
    result = {p["sku"]: p for p in items}
    check(len({s.casefold() for s in result}) == len(items), 'SKU collision')
    check(all(re.fullmatch(r'[\w-]+', k) and len(k.encode()) <= 210 for k in result), 'bad SKU')
    return result


def group(raw, kind, color, lens):
    return (kind, raw['brand'].casefold(), sync.norm_sku_key(raw['brand'],raw['model_raw'] if 'model_raw' in raw else raw['modelRaw']),
            sync.ru_display(color).casefold().strip(),lens.casefold().strip())


def inventory(old, rows, day, sources):
    before = index(old["products"])
    valid = [r for r in rows if not sync.is_excluded_brand(r['brand'],sync.EXCLUDED_BRANDS)]
    prices = collections.defaultdict(lambda: collections.defaultdict(set))
    for r in valid:
        check(0 < r["price"] < 100000000 and r["qty"] > 0 and r['boutique'] in BUCKETS, 'invalid row')
        prices[group(r,r['type'],r['color'],r['lens_type'])][r['boutique']].add(r['price'])
    products, _ = sync.merge_inventory(rows,sync.EXCLUDED_BRANDS)
    after = index(products)
    check(len(products) >= max(1, len(before) * .70), 'unexpected shrinkage')
    check(len(before.keys()-after.keys()) <= max(2, len(before)*.30), 'unexpected removals')
    for kind in sync.REPORT_TYPES:
        for b in BUCKETS:
            n = sum(p['stock'][b] for p in products if p['type']==kind)
            m = sum(r['qty'] for r in valid if r['type']==kind and r['boutique']==b)
            prev = sum(p['stock'][b] for p in before.values() if p['type']==kind)
            check(n == m and n > 0 and n >= prev * .65, 'incomplete department')
    known = load(STATE/'identity.json', {})
    for k,p in before.items():
        known.setdefault(k,identity(p))
    for k,p in after.items():
        variants = prices[group(p,p['type'],p['color'],p['lens'])]
        check(set(variants)==set(p['boutiques']) and sum(p['stock'][b] for b in BUCKETS)==p['stock']['total'], 'bad merge')
        values = set.union(*variants.values())
        check(max(values)==p['price'], 'price mismatch')
        if len(values)>1:
            p['pricesByBoutique'] = {b: sorted(variants[b]) for b in p['boutiques']}
        if p['photo'] and known.get(k) != identity(p):
            p['photo']=''
        if k not in known and not p['photo'] and k not in sources:
            known[k]=identity(p)
        if k in before and before[k]['photo'] and known.get(k)==identity(p):
            check(bool(p['photo']), 'missing known image')
    result = dict(old, updatedAt=day, products=products,totalProducts=len(products),
                  withPhotoCount=sum(bool(p['photo']) for p in products))
    sync.sort_products(products)
    return result, known


def log_event(kind, summary):
    # Counters only. No raw inventory rows, ERP responses or credentials.
    stamp = now()
    folder = STATE / 'history' / stamp.strftime('%Y-%m')
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    save(folder/(stamp.strftime('%d-%H%M%S-%f-')+kind+'.json'),
         dict(time=stamp.isoformat(),kind=kind,summary=summary))


def refresh(day, validate=False):
    raw = CATALOG.read_bytes()
    old = json.loads(raw)
    sources = provenance.load_sources()
    updated, known = inventory(old,reports(day),day,sources)
    after, before = index(updated['products']),index(old['products'])
    queue = load(STATE/'queue.json',{})
    queue = {k:v for k,v in queue.items() if k in after and not after[k]['photo']}
    for k,p in after.items():
        if p['photo'] or k in sources:
            continue
        if k not in before or identity(p)!=identity(before[k]) or k in queue:
            if k not in queue or queue[k].get("identity") != identity(p):
                queue[k]={'identity':identity(p),'attempts':0,'next':0}
    summary = dict(date=day,total=len(after),photos=updated['withPhotoCount'],
                   added=len(after.keys()-before.keys()),removed=len(before.keys()-after.keys()),
                   queued=len(queue),multi_price=sum('pricesByBoutique' in p for p in after.values()),
                   price_changes=sum((before[k]['price'],before[k].get('pricesByBoutique')) !=
                                     (after[k]['price'],after[k].get('pricesByBoutique'))
                                     for k in before.keys()&after.keys()),
                   stock_changes=sum(before[k]['stock']!=after[k]['stock'] for k in before.keys()&after.keys()))
    if validate:
        print(json.dumps(summary))
        return
    check(now().strftime('%d.%m.%Y')==day and CATALOG.read_bytes()==raw, 'concurrent update')
    if raw != encode(updated):
        save(STATE/'previous.json', raw)
    save(STATE/'identity.json',known)
    save(STATE/'queue.json',queue)
    save(CATALOG,updated,True)
    save(STATE/'success.json',summary)
    log_event('inventory',summary)
    print(json.dumps(summary),flush=True)


def run():
    os.umask(0o077)
    check(STATE.is_dir() and CATALOG.is_file() and SITE not in STATE.parents, 'deploy layout')
    provenance.FRAMES_DIR=SITE/'assets/img/frames'
    with (STATE/'worker.lock').open("a") as locker:
        try:
            fcntl.flock(locker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        day=now().strftime('%d.%m.%Y')
        if sys.argv[1:]==['--check']:
            return refresh(day,True)
        check(sys.argv[1:] in ([],['--force']), 'unknown argument')
        success=load(STATE/'success.json',{})
        if sys.argv[1:]==['--force'] or success.get('date')!=day:
            refresh(day)
        photo=load(STATE/'photos.json',{})
        if photo.get('date')!=day or sys.argv[1:]==['--force'] or photo.get('retry'):
            import photo_daily
            photo_daily.process(sys.modules[__name__],day)
            log_event('photos',load(STATE/'photos.json'))


if __name__ == '__main__':
    try:
        run()
    except Exception as exc:
        # Never log response bodies, credentials, request parameters or local variables.
        error=dict(time=now().isoformat(),kind=type(exc).__name__,
                   lines=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-5:]])
        save(STATE/'error.json',error)
        print(json.dumps(error),file=sys.stderr)
        sys.exit(1)
