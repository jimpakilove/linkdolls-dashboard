"""Weekly counts of Shopify sessions. Keep unconfigured paths out of the output."""
import csv
import re

import aggregate_detail as source


FIELDS = {
    'sessions': ('访问', 'Sessions'),
    'addToCart': ('有商品添加到购物车的访问', 'Sessions with cart additions'),
    'checkout': ('到达结账页面的访问', 'Sessions that reached checkout'),
    'purchase': ('完成结账的访问', 'Sessions that completed checkout'),
    'reachedAndCompleted': ('到达并完成结账的访问', 'Sessions that reached and completed checkout'),
}
TOTALS = {'总计', '合计', 'total', 'totals', 'grand total'}
BUCKETS = ('@pdp', '@collection', '@blog', '@checkout', '@other', '@unknown')
PAGE_TYPES = {
    '@pdp': {'product', 'product page', '产品', '产品页面', '商品', '商品详情页'},
    '@collection': {'collection', 'list of collections', '产品系列', '产品系列列表', '分类页'},
    '@blog': {'blog article', 'blog index', 'blog', 'article', '博客文章', '博客索引', '博客'},
    '@checkout': {'checkout', '结账', '结账页', '结账页面'},
    '@other': {'homepage', 'custom page', 'search', 'cart', 'customer account',
               'app generated', '主页', '首页', '自定义页面', '搜索', '购物车', '客户账户'},
}
TYPE_BUCKET = {name: bucket for bucket, types in PAGE_TYPES.items() for name in types}


def _bucket(kind, path, paths):
    """Use the configured URL first, then Shopify's type, then the URL structure."""
    if path in paths:
        return paths[path]
    kind = kind.casefold()
    # Some exports omit the page type, notably on localized or nested URLs.
    # This fallback must not give additional paths to a configured owner.
    url = path.strip().casefold().split('?', 1)[0].split('#', 1)[0]
    url = re.sub(r'^/[a-z]{2}(?:-[a-z]{2})?/', '/', url)
    # Count direct checkout landings, not every visit that later reached checkout.
    if re.match(r'^/(?:[0-9]+/)?checkouts?(?:/|$)', url):
        return '@checkout'
    if kind in TYPE_BUCKET:
        return TYPE_BUCKET[kind]
    if re.match(r'^/(?:collections/[^/]+/)?products?/', url):
        return '@pdp'
    if re.match(r'^/collections(?:/|$)', url):
        return '@collection'
    if re.match(r'^/blogs?(?:/|$)', url):
        return '@blog'
    if not url.startswith('/') or url.rstrip('/') in ('/unknown', '/unknow', '/(not set)'):
        return '@unknown'
    return '@other'


def _columns(headers, monday):
    # Shopify can put the requested week in the comparison columns (e.g. W32
    # and W33). Match the exact date, preserving the trailing space Shopify uses
    # to distinguish percentage changes from counts. Ignore previous_week, etc.
    columns = {}
    for key, names in FIELDS.items():
        dated = tuple(f'{name} ({monday})' for name in names)
        label = next((s for s in (*dated, *names) if s in headers), None)
        columns[key] = label if label and headers.count(label) == 1 else None
    return columns


def _count(raw):
    raw = (raw or '').strip()
    return int(raw) if raw.isdecimal() else None


def _read_week(week, paths):
    if not source.WEEK_FOLDER_PATTERN.fullmatch(week):
        return {}
    files = list((source.BASE_PATH / 'pageviews').glob(f'按登陆*{week[4:]}.csv'))
    if len(files) != 1:
        return {}

    # The export groups on both type and path. Separate types can legitimately
    # share a path. An identical repeated group must never inflate the result.
    groups = {}
    with files[0].open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        columns = _columns(reader.fieldnames or [], week[4:].replace('-', ''))
        for row in reader:
            raw_path = row.get('登陆页面路径', row.get('Landing page path'))
            if raw_path is None or None in row:
                return {}
            # Shopify reports trailing-space URLs separately from canonical paths.
            # Keep both in site traffic, but match only the configured exact path.
            path = raw_path
            kind = (row.get('登陆页面类型', row.get('Landing page type')) or '').strip()
            if path.casefold() in TOTALS or kind.casefold() in TOTALS:
                continue
            counts = {key: _count(row.get(label)) for key, label in columns.items()}
            previous = groups.get((kind, path))
            if previous:
                # Conflicting duplicate figures cannot be reconciled reliably.
                for key in FIELDS:
                    if counts[key] != previous[key]:
                        counts[key] = None
            groups[kind, path] = counts

    totals = {}
    for (kind, path), counts in groups.items():
        # Each session belongs to one landing page bucket, even when no URL is known.
        for name in ('@site', _bucket(kind, path, paths)):
            row = totals.setdefault(name, dict.fromkeys(FIELDS, 0))
            for key, value in counts.items():
                if value is None or row[key] is None:
                    row[key] = None
                else:
                    row[key] += value
    if totals:
        # Absent residual types on a measured week are zero. Don't fill missing
        # columns or configured paths, whose coverage is tracked independently.
        for bucket in BUCKETS:
            totals.setdefault(bucket, {k: 0 if v is not None else None
                                       for k, v in totals['@site'].items()})
    return totals


def weekly_traffic(weeks, config):
    """Return site traffic, configured landing pages, and disjoint remaining types."""
    paths = {path: slug for slug in config for path in source.page_paths(slug)}
    output = {}
    for week in sorted(set(weeks), key=lambda w: w[4:]):
        try:
            totals = _read_week(week, paths)
        except (OSError, csv.Error, ValueError):
            totals = {}
        output[week] = {slug: totals.get(slug, dict.fromkeys(FIELDS))
                        for slug in ('@site', *config, *BUCKETS)}
    return output
