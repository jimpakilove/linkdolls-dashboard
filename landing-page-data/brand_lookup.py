"""Brand attribution for Shopify lines and the full GA4 item export.

Weekly builds use only brand_map.json. Refresh it locally after updating the
approved catalog and reviewed exceptions, e.g. from landing-page-data:

    python3 -B brand_lookup.py --refresh ../annual-review-hub-2026 --as-of 2026-12-22 \
        --orders ../orders/订单明细表导出2026-12-20.csv

The optional refresh command consumes the same private inputs used by
reports/mix/pdp_data.py. Keep them outside the dashboard build and publication.
Review changes to brand_map.json and the size of the unassigned bucket.
"""
import csv
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata


BASE = Path(__file__).resolve().parent
PAGEVIEWS = BASE / 'pageviews'
MAP = BASE / 'brand_map.json'
UNKNOWN = '品牌待核'
UNKNOWN_SKU = '编码待核'
PRODUCT_TYPES = frozenset('abdfhlmptv')


def _key(title):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', title).casefold())


def _sku(title):
    match = re.match(r'([a-z]{1,3}\d+)', title.strip(), re.I)
    return match[1].lower() if match else ''


def _digest(kind, value):
    # Compact lookup keys. The source titles, order and Shopify IDs are not needed.
    return sha256(f'{kind}:{value}'.encode()).hexdigest()[:20]


@lru_cache(maxsize=1)
def _index():
    data = json.loads(MAP.read_text(encoding='utf-8'))
    return {key: brand for brand, keys in data['brands'].items() for key in keys}


@lru_cache(maxsize=32768)
def brand_for_title(title):
    """Match verified titles first. Only unambiguous SKUs can match new titles."""
    title = (title or '').strip()
    if not title or title.casefold().startswith('shipping protection'):
        return UNKNOWN
    index = _index()
    exact = index.get(_digest('title', _key(title)))
    if exact:
        return exact
    code = _sku(title)
    return index.get(_digest('sku', code), UNKNOWN) if code else UNKNOWN


def brand_for_order(title, day):
    """Only override a rebranded product on a verified original sale date."""
    if title and day:
        key = _digest('sale', f'{str(day)[:10]}|{_key(title)}')
        verified = _index().get(key)
        if verified:
            return verified
    return brand_for_title(title)


@lru_cache(maxsize=32768)
def product_key(title):
    """Return a public product-line key and SKU, never a free-form title.

    Preserve model suffixes such as A599K and T507V. A code shared between
    brands is only usable with a verified title match. Multiple links for the
    same brand and SKU roll up together.
    """
    title = (title or '').strip()
    code = _sku(title)
    if not re.fullmatch(r'[a-z]{1,3}[0-9]+', code):
        return 'other', UNKNOWN_SKU
    category = code[0] if code[0] in PRODUCT_TYPES else 'other'
    if brand_for_title(title) == UNKNOWN:
        return category, UNKNOWN_SKU
    tail = title[len(code):].upper()
    suffix = re.match(r'[ABKSV](?![A-Z0-9])', tail)
    variant = suffix[0] if suffix else ''
    tail = tail[len(variant):]
    # Multi-code listings cannot be assigned to one SKU. Do not confuse
    # measurements like "-T155cm" with a second code.
    if re.match(r'[\s+/,|&-]*[A-Z]{1,3}[0-9]+[A-Z]?(?![A-Z0-9])', tail):
        return category, UNKNOWN_SKU
    return category, code.upper() + variant


def _views(path, monday, split):
    """An absent/broken export is not a measured week of zero views."""
    totals = Counter()
    observed = False
    dates = {}
    property_name = None
    all_users = False
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.reader(stream, strict=True)
        for row in rows:
            if not row or not row[0].strip():
                continue
            if row[0].startswith('#'):
                if '媒体资源' in row[0]:
                    property_name = row[0]
                if row[0].lstrip('#').strip() == '所有用户':
                    all_users = True
                match = re.search(r'(开始|结束)日期\s*[:：]\s*(\d{8})', row[0])
                if match:
                    dates[match[1]] = match[2]
                continue
            if property_name and ('linkdolls-new' not in property_name or not all_users):
                return None
            if dates and dates != {'开始': monday.strftime('%Y%m%d'),
                                   '结束': (monday + timedelta(days=6)).strftime('%Y%m%d')}:
                return None
            header = [v.strip() for v in row]
            item = header.index('商品名称')
            metric = header.index('查看过的商品数')
            break
        else:
            return None
        for row in rows:
            if not row or not any(field.strip() for field in row):
                continue
            if len(row) <= max(item, metric) or not row[metric].strip().isdigit():
                return None
            title = row[item].strip()
            if not title:
                return None
            if title.casefold().startswith('shipping protection'):
                continue
            observed = True
            n = int(row[metric])
            if n:
                brand = brand_for_title(title)
                key = (brand, *product_key(title)) if split else brand
                totals[key] += n
    return dict(totals) if observed else None


def _weekly_views(weeks, split):
    from report_dates import product_files
    files = product_files(PAGEVIEWS)
    _index()  # Missing build inputs must not be mistaken for missing GA4 weeks.
    for week in sorted(set(weeks), key=lambda w: w[4:]):
        if not re.fullmatch(r'w\d{2}_\d{4}-\d{2}-\d{2}', week):
            continue
        try:
            monday = date.fromisoformat(week[4:])
            if monday.weekday() or monday.isocalendar()[1] != int(week[1:3]):
                continue
            path = files.get(monday)
            if path is None:
                continue
            views = _views(path, monday, split)
        except (FileNotFoundError, ValueError, csv.Error):
            continue
        if views is not None:
            yield week, views


def weekly_brand_views(weeks):
    """Read all product views, before Top 300 selection or landing-page filtering."""
    return dict(_weekly_views(weeks, split=False))


def weekly_product_views(weeks):
    """Same coverage as weekly_brand_views, split by product line and SKU."""
    return {
        week: [dict(brand=brand, type=category, sku=sku, views=n)
               for (brand, category, sku), n in sorted(totals.items())]
        for week, totals in _weekly_views(weeks, split=True)
    }


def _refresh(source, as_of, orders):
    """Produce a build-only index from the local approved review snapshots."""
    def read(name):
        return json.loads((source / name).read_text(encoding='utf-8'))

    aliases = read('reports/mix/vendors.json')['names']
    aliases.update({
        'WM Doll Head 【IN STOCK US】': 'WM Doll', 'US Aibei Doll': 'Aibei Doll',
        'Jiusheng Doll': 'Jiu Sheng Doll', 'Irontech Doll Oriental': 'Irontech Doll',
        'MLW Doll-head': 'MLW Doll', 'linkdolls head': 'LinkDolls',
        'Qita Doll': 'qita doll', 'Irokebijin Doll': 'IROKEBIJIN Doll',
    })
    codes = defaultdict(set)
    names = defaultdict(set)

    def canonical_vendor(brand):
        canonical = re.sub(' (?:Head|Torso)$', '', ' '.join(brand.split()))
        return aliases.get(brand, aliases.get(canonical, canonical))

    def record(title, brand):
        if not title or not brand or brand in ('xcotton', 'TEST', 'kkk'):
            return
        name = canonical_vendor(brand)
        code = _sku(title)
        if code:
            codes[code].add(name)
        # GA4 can truncate long product names to 100 characters.
        for text in (title, title[:100]):
            names[_key(text)].add((code, name))

    catalog = read('work/pdp-titles.json')
    products = defaultdict(set)
    for pid, title, vendor, _ in catalog:
        products[_key(title)].add(str(pid))
        record(title, vendor)
    historical = defaultdict(lambda: defaultdict(set))
    for oid, title, vendor, pid, _ in read('work/brand-lines.json'):
        if vendor and vendor != 'xcotton':
            historical[str(oid)][str(pid)].add(canonical_vendor(vendor))
        record(title, vendor)
    # Retain verified historical title exceptions for renamed or reused SKUs.
    # New, ambiguous titles stay in the unassigned bucket until reviewed.
    for title, vendor, method, _ in read('work/pdp-ga4-check.json'):
        if method in ('variant', 'legacy', 'code'):
            record(title, vendor)

    groups = defaultdict(list)
    for code, candidates in codes.items():
        if len(candidates) == 1:
            groups[next(iter(candidates))].append(_digest('sku', code))
    for title, candidates in names.items():
        vendors = {vendor for _, vendor in candidates}
        if len(vendors) == 1 and any(len(codes[code]) != 1 for code, _ in candidates):
            groups[next(iter(vendors))].append(_digest('title', title))
    # Shopify's export can show today's title even for a sale predating a
    # product change. Require a unique product ID in both snapshots, then
    # store only a digest of (sale date, exported title) for verified changes.
    index = {k: brand for brand, group in groups.items() for k in group}
    changes = defaultdict(set)
    with orders.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            title = row['产品标题'].strip()
            if not title or float(row['订购数量'] or 0) <= 0:
                continue
            items = historical.get(row['订单名称'].strip().lstrip('#'), {})
            candidates = products[_key(title)] & items.keys()
            if len(candidates) != 1:
                continue
            day = date.fromisoformat(row['小时'][:10]).isoformat()
            current = (index.get(_digest('title', _key(title))) or
                       index.get(_digest('sku', _sku(title))))
            key = _digest('sale', f'{day}|{_key(title)}')
            for vendor in items[next(iter(candidates))]:
                changes[key].add((vendor, current))
    for key, candidates in changes.items():
        if len(candidates) == 1:
            vendor, current = next(iter(candidates))
            if current != vendor:
                groups[vendor].append(key)
    keys = [k for group in groups.values() for k in group]
    if not keys or len(keys) != len(set(keys)):
        raise ValueError('Empty or ambiguous brand lookup keys')
    data = {'asOf': as_of.isoformat(), 'catalogSize': len(catalog),
            'brands': {name: sorted(keys) for name, keys in sorted(groups.items())}}
    MAP.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    _index.cache_clear()
    brand_for_title.cache_clear()
    product_key.cache_clear()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', type=Path, required=True)
    parser.add_argument('--as-of', type=date.fromisoformat, required=True)
    parser.add_argument('--orders', type=Path, required=True)
    args = parser.parse_args()
    _refresh(args.refresh, args.as_of, args.orders)
