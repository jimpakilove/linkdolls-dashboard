#!/usr/bin/env python3
"""
完整数据聚合脚本
- 读取各分类页的周数据（GSC/GA4等）
- 读取 config/target-YYYY.csv（年度目标、负责人）
- 读取 orders/ 下的订单快照，按 Order tag 归因
- 新增：按产品首字母+周汇总收入（输出 category_revenue.json）
- 经营周报：首访、客单价、品牌及访问漏斗（输出 operations_data.json）
"""

import os
import json
from pathlib import Path
import csv
import re
from collections import defaultdict
from datetime import datetime, timedelta
from urllib.parse import unquote, urlsplit
from bisect import bisect_right

BASE_PATH = Path(__file__).parent.resolve()

WEEK_FOLDER_PATTERN = re.compile(r'^w\d{2}_\d{4}-\d{2}-\d{2}$')
NON_PRODUCT_TITLES = ('shipping protection', 'route', 'extended warranty')

def page_paths(category):
    """Explicit source-path aliases; never confuse the homepage with a collection."""
    if category == 'linkdolls.com':
        return ['/']
    if category == 'in-stock-usa':
        return ['/collections/in-stock-usa', '/collections/in-stock-usa-1']
    if category == 'sex-doll-videos':
        return ['/pages/sex-doll-videos', '/collections/sex-doll-videos']
    return [f'/collections/{category}']

def is_target_url(url, category):
    parsed = urlsplit(url)
    return (parsed.hostname in ('linkdolls.com', 'www.linkdolls.com')
            and not parsed.query
            and (parsed.path.rstrip('/') or '/') in page_paths(category))

def gsc_scope_status(week_path, category):
    """Device/query exports cannot be split back into pages after aggregation."""
    rows = parse_csv(week_path / '网页.csv')
    urls = [r['排名靠前的网页'] for r in rows if r.get('排名靠前的网页')]
    if any(not is_target_url(url, category) for url in urls):
        return {'available': False, 'reason': '导出包含其他页面，需按当前页面完整网址精确筛选后重新导出'}
    filters = parse_csv(week_path / '过滤器.csv')
    page_filter = next((r.get('值', '') for r in filters if r.get('过滤器') == '网页'), '')
    if category == 'linkdolls.com' and page_filter.startswith('+'):
        return {'available': False, 'reason': '首页使用包含匹配，需精确筛选首页后重新导出'}
    if not urls:
        return {'available': False, 'reason': '缺少网页范围数据，无法核验设备统计范围'}
    return {'available': True, 'reason': ''}

def has_week_data_files(folder):
    """忽略 Finder 生成的 Icon 文件和没有 CSV 的未来占位周。"""
    return any(file.is_file() and file.suffix.lower() == '.csv' for file in folder.iterdir())

def parse_csv(filepath):
    """解析CSV文件"""
    data = []
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            header_line = None
            data_start = 0
            for i, line in enumerate(lines):
                if line.startswith('#') or not line.strip():
                    continue
                header_line = [h.strip() for h in line.strip().split(',')]
                data_start = i + 1
                break
            
            if header_line:
                for line in lines[data_start:]:
                    if line.strip() and not line.startswith('#'):
                        values = line.strip().split(',')
                        if len(values) >= len(header_line):
                            row = dict(zip(header_line, [v.strip() for v in values]))
                            data.append(row)
    except Exception as e:
        print(f"解析CSV失败 {filepath}: {e}")
    return data

def quarter_targets(row):
    """读取四季销售和订单目标，留空的目标不当作 0。"""
    def amount(key, integer=False):
        raw = str(row.get(key) or '').replace('$', '').replace(',', '').replace(' ', '')
        if not raw:
            return None
        value = float(raw)
        if integer and not value.is_integer():
            raise ValueError(f'{key} 应为整数')
        return int(value) if integer else round(value, 2)

    return [
        {'sales': amount(f'q{i}销售金额'), 'orders': amount(f'q{i}订单数', integer=True)}
        for i in range(1, 5)
    ]


def load_page_config(year='2026'):
    """读取页面配置"""
    config = {}
    config_path = BASE_PATH.parent / 'config' / f'target-{year}.csv'
    
    if not config_path.exists():
        print(f"配置文件不存在: {config_path}")
        return config
    
    with open(config_path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 字段名是中文
            url = row.get('着陆页', '').strip()
            if not url:
                continue
            
            # 从URL提取category名称
            if url.startswith('/collections/'):
                cat = url.replace('/collections/', '')
            elif url == '/linkdolls.com':
                cat = 'linkdolls.com'
            elif url.startswith('/pages/'):
                cat = url.replace('/pages/', '')
            else:
                cat = url.strip('/')
            
            targets = quarter_targets(row)
            cfg = {'owner': row.get('负责人', '-').strip(), 'targets': targets}
            for i, target in enumerate(targets, 1):
                traffic = (row.get(f'q{i}流量目标') or '').strip().replace(',', '')
                cfg[f'q{i}_traffic_goal'] = int(float(traffic)) if traffic else None
                cfg[f'q{i}_revenue_goal'] = target['sales']
            config[cat] = cfg
    
    print(f"📋 加载配置: {len(config)} 个页面")
    return config


def annual_plans(baseline, years):
    """沿用已配置的页面和负责人。缺少新年配置或单个页面时，目标保持空值。"""
    plans = {'2026': baseline}
    for year in sorted(set(years) - {'2026'}):
        rows = load_page_config(year)
        plans[year] = {}
        for slug, original in baseline.items():
            cfg = rows.get(slug, {})
            plans[year][slug] = {
                **dict.fromkeys(original),
                **cfg,
                'owner': cfg.get('owner') or original['owner'],
                'targets': cfg.get('targets') or quarter_targets({}),
            }
    return plans

def load_orders_all():
    """读取全部订单快照，并合并重叠导出中的同一商品行。"""
    orders_dir = BASE_PATH.parent / 'orders'
    
    if not orders_dir.exists():
        print(f"订单目录不存在: {orders_dir}")
        return []
    
    import glob
    # 三种文件命名规范
    pattern1 = str(orders_dir / 'orders_detail_*_tags.csv')
    pattern2 = str(orders_dir / '订单明细表导出*.csv')
    pattern3 = str(orders_dir / '订单明细表*.csv')
    
    files = sorted(set(glob.glob(pattern1) + glob.glob(pattern2) + glob.glob(pattern3)), reverse=True)
    
    if not files:
        print(f"没有找到订单文件")
        all_files = list(orders_dir.iterdir())
        print(f"目录中的文件: {[f.name for f in all_files]}")
        return []
    
    # 每一份 Shopify 导出都是历史快照，直接拼接会重复计算同一笔订单。
    # 当前导出没有 line item id，故使用订单号、日期、产品、数量和金额作为
    # 过渡去重键；同时合并同一商品行出现的多个归因 tag。
    raw_orders = []
    raw_rows = 0
    for filepath in files:
        orders_path = Path(filepath)
        print(f"📦 读取订单文件: {orders_path.name}")
        # 使用 utf-8-sig 自动处理 BOM，兼容 Excel/Numbers 导出的 CSV
        with open(orders_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                raw_rows += 1
                row['_source_file'] = orders_path.name
                raw_orders.append(row)

    orders = deduplicate_order_rows(raw_orders)

    print(
        f"📦 订单行: 原始 {raw_rows} → 去重 {len(orders)} "
        f"（{len(files)} 个文件，移除 {raw_rows - len(orders)} 条重叠行）"
    )
    return orders

# 全局缓存：row id → normalized keys 映射
_field_cache = {}

def get_field(row, field, default=''):
    """兼容中英文字段名，自动处理 BOM、空格、大小写"""
    mapping = {
        'Order name': '订单名称',
        'Product title': '产品标题',
        'Order tag': '订单标记',
        'Net sales': '净销售额',
        'Day': '小时',  # 新版Shopify导出表用'小时'代替'天'
        'Gross sales': '毛销售额',
        'Total sales': '总销售额'
    }

    # 构建标准化的字段名查找表（去空格、去 BOM、转小写）
    row_id = id(row)
    if row_id not in _field_cache:
        _field_cache[row_id] = {k.strip().strip('\ufeff').lower(): k for k in row.keys()}
    normalized_keys = _field_cache[row_id]

    # 1. 精确匹配
    if field in row:
        return row.get(field, default)

    # 2. 标准化匹配（去空格、去 BOM、忽略大小写）
    normalized_field = field.strip().strip('\ufeff').lower()
    if normalized_field in normalized_keys:
        return row.get(normalized_keys[normalized_field], default)

    # 3. 映射后的中文名匹配
    cn_field = mapping.get(field, field)
    if cn_field in row:
        return row.get(cn_field, default)
    if field == 'Day' and '天' in row:
        return row.get('天', default)

    # 4. 兼容旧字段名（月→天）
    fallback = {'天': '月', '月': '天'}
    if cn_field in fallback and fallback[cn_field] in row:
        return row.get(fallback[cn_field], default)

    return default

def parse_money(value):
    """将 Shopify 的金额字段安全转换为浮点数。"""
    try:
        return float(str(value or 0).replace('$', '').replace(',', '').strip() or 0)
    except (TypeError, ValueError):
        return 0.0

def parse_quantity(value):
    """将订单数量转为整数；缺失数量按一件处理。"""
    try:
        return int(float(str(value or 1).replace(',', '').strip() or 1))
    except (TypeError, ValueError):
        return 1

def split_order_tags(value):
    """将可能合并在一个字段中的 tag 拆开并标准化。"""
    return {
        normalize_order_tag(tag)
        for tag in re.split(r'[,;|]', str(value or ''))
        if tag.strip()
    }

def get_order_tags(row):
    """读取合并后 tag；兼容尚未经过导入去重的行。"""
    tags = row.get('_order_tags')
    return tags if tags is not None else split_order_tags(get_field(row, 'Order tag'))

def order_line_key(row):
    """生成 Shopify 缺少 line item id 时使用的稳定行键。"""
    return (
        get_field(row, 'Order name', '').strip(),
        normalize_date(get_field(row, 'Day', '')),
        get_field(row, 'Product title', '').strip().casefold(),
        parse_quantity(get_field(row, '订购数量', '1')),
        round(parse_money(get_field(row, 'Net sales', 0)), 2),
        round(parse_money(get_field(row, 'Gross sales', 0)), 2),
        round(parse_money(get_field(row, 'Total sales', 0)), 2),
    )

def deduplicate_order_rows(rows):
    """合并重叠导出及同一商品行的多 tag 记录。"""
    orders_by_key = {}
    for row in rows:
        key = order_line_key(row)
        if key not in orders_by_key:
            merged = dict(row)
            merged['_order_tags'] = set(split_order_tags(get_field(row, 'Order tag')))
            merged['_source_files'] = {row.get('_source_file', '')} - {''}
            orders_by_key[key] = merged
        else:
            merged = orders_by_key[key]
            merged['_order_tags'].update(split_order_tags(get_field(row, 'Order tag')))
            source_file = row.get('_source_file', '')
            if source_file:
                merged['_source_files'].add(source_file)
    return list(orders_by_key.values())

def is_product_sale(row):
    """仅保留可归因到商品的销售行，排除空行和保障/运费类项目。"""
    title = get_field(row, 'Product title', '').strip()
    if not title:
        return False
    title_lower = title.casefold()
    return not any(excluded in title_lower for excluded in NON_PRODUCT_TITLES)

def normalize_order_tag(tag):
    """去掉 Order tag 中的语言前缀，处理 Shopify 截断的特殊映射"""
    tag = tag.strip()
    # 去掉语言前缀
    normalized = re.sub(r'^/(en-ca|de|ja|fr|es|pt|it|ko|zh|en|nl|sv|da|no|fi|pl|ru|ar|th|vi|id|ms|tr|he|cs|hu|ro|uk|el|bg|hr|sk|sl|et|lv|lt)/', '/', tag)
    
    # Shopify Order tag 长度限制导致的截断映射
    # 被截断的短名称 -> 完整分类名
    TRUNCATED_MAP = {
        '/collections/sex-doll-torso-dildo': '/collections/sex-doll-torso-dildo-for-woman',
        '/collections/fake-pussy-fake-vagina': '/collections/fake-pussy-fake-vagina-sex-toys',
    }
    if normalized in TRUNCATED_MAP:
        normalized = TRUNCATED_MAP[normalized]
    
    return normalized

def calculate_revenue_by_category(orders_all, category, week_order_ids=None):
    """输入同一自然年的订单，按季归因。跨季、跨年周另按整周去重。"""
    url_path = f"/collections/{category}"
    if category == 'linkdolls.com':
        url_path = 'linkdolls.com'
    
    filtered = [
        o for o in orders_all
        if is_product_sale(o) and url_path in get_order_tags(o)
    ]
    
    quarter_months = {
        'Q1': ['01', '02', '03'],
        'Q2': ['04', '05', '06'],
        'Q3': ['07', '08', '09'],
        'Q4': ['10', '11', '12']
    }
    
    result = {}
    for q, months in quarter_months.items():
        q_orders = []
        for o in filtered:
            day_raw = get_field(o, 'Day', '').strip()
            day = normalize_date(day_raw)
            if len(day) >= 7:
                month = day[5:7]
                if month in months:
                    q_orders.append(o)
        
        if not q_orders:
            result[q] = {
                'orders': 0,
                'totalSales': 0,
                'avgPrice': 0,
                'products': [],
                'monthlySales': {m: 0 for m in months}
            }
            continue
        
        total_sales = sum(parse_money(get_field(o, 'Net sales', 0)) for o in q_orders)
        unique_orders = set(get_field(o, 'Order name', '') for o in q_orders)
        order_count = len(unique_orders)
        avg_price = round(total_sales / order_count, 2) if order_count > 0 else 0
        
        product_sales = defaultdict(lambda: {'quantity': 0, 'sales': 0})
        weekly_sales = defaultdict(float)
        weekly_orders = defaultdict(set)
        for o in q_orders:
            product_title = get_field(o, 'Product title', '').strip()
            net_sales = parse_money(get_field(o, 'Net sales', 0))
            product_sales[product_title]['quantity'] += parse_quantity(get_field(o, '订购数量', 1))
            product_sales[product_title]['sales'] += net_sales

            day = normalize_date(get_field(o, 'Day', ''))
            if day:
                try:
                    day_value = datetime.strptime(day, '%Y-%m-%d')
                except ValueError:
                    day_value = None
                if day_value:
                    week_start = day_value - timedelta(days=day_value.weekday())
                    week_folder = f"w{week_start.isocalendar().week:02d}_{week_start:%Y-%m-%d}"
                    weekly_sales[week_folder] += net_sales
                    order_name = get_field(o, 'Order name', '').strip()
                    weekly_orders[week_folder].add(order_name)
                    if week_order_ids is not None:
                        week_order_ids[week_folder].add(order_name)
        
        products = sorted(
            [{'name': k, 'quantity': v['quantity'], 'sales': round(v['sales'], 2)} for k, v in product_sales.items()],
            key=lambda x: x['sales'],
            reverse=True
        )[:10]
        
        monthly_sales = defaultdict(float)
        for o in q_orders:
            day = normalize_date(get_field(o, 'Day', ''))
            if len(day) >= 7:
                month = day[5:7]
                monthly_sales[month] += parse_money(get_field(o, 'Net sales', 0))
        
        result[q] = {
            'orders': order_count,
            'totalSales': round(total_sales, 2),
            'avgPrice': avg_price,
            'products': products,
            'monthlySales': {m: round(monthly_sales.get(m, 0), 2) for m in months},
            'weeklySales': {week: round(sales, 2) for week, sales in weekly_sales.items()},
            'weeklyOrders': {week: len(orders) for week, orders in weekly_orders.items()},
        }
    
    return result

# ==================== 新增：按产品首字母+周汇总 ====================

def extract_prefix_from_title(title):
    """
    从产品标题中提取首字母分类
    "A599 (83lb) Sucking Doggy Style..." → "a"
    "F555-161cm(5ft3)/52.5kg H Cup..." → "f"
    "T908K - 94.8 lbs Cinnamon-TPE Gel..." → "t"
    """
    title = title.strip()
    # 匹配开头的字母+数字组合
    match = re.match(r'^([A-Za-z]+)\d', title)
    if match:
        return match.group(1).lower()[0]  # 取首字母小写
    return 'other'


def build_week_mapping(weeks_set):
    """按周一起始日期排列。跨年时显示 ISO 周所属年，避免同名周覆盖。"""
    mapping = {}
    weeks = sorted(weeks_set, key=lambda w: w[4:])
    multi_year = len({w[4:8] for w in weeks}) > 1
    for week in weeks:
        start_date = datetime.strptime(week[4:], '%Y-%m-%d')
        if start_date.weekday() or start_date.isocalendar().week != int(week[1:3]):
            raise ValueError(f'周目录的周一日期与 ISO 周次不符：{week}')
        end_date = start_date + timedelta(days=6)
        label = (f'{start_date.isocalendar().year}-W{week[1:3]}' if multi_year
                 else f'W{int(week[1:3])}')
        mapping[label] = (week[4:], end_date.strftime('%Y-%m-%d'))
    return mapping


def normalize_date(date_str):
    """
    将日期格式统一转换为 YYYY-MM-DD
    支持: 2026/5/4, 2026/05/04, 2026-5-4, 2026-05-04, 2026-05-15 13:00:00
    """
    if not date_str:
        return ''
    date_str = date_str.strip()
    # 处理 datetime 格式 (如 2026-05-15 13:00:00)
    if ' ' in date_str:
        date_str = date_str.split(' ')[0]
    # 统一用 - 替换 /
    date_str = date_str.replace('/', '-')
    parts = date_str.split('-')
    if len(parts) == 3:
        try:
            year = parts[0]
            month = int(parts[1])
            day = int(parts[2])
            return f"{year}-{month:02d}-{day:02d}"
        except (ValueError, IndexError):
            return ''
    return date_str


# 经营周报沿用复盘的整单净销售额分档，金额在汇总完成前始终使用美分。
ORDER_BANDS = ['低于 $200', '$200–<500', '$500–<1,000', '$1,000–<1,500',
               '$1,500–<2,000', '$2,000 及以上']
ORDER_BOUNDS = [20000, 50000, 100000, 150000, 200000]


def first_landing_bucket(tags, configured_paths):
    """只返回配置中的页面或固定分组。订单标记不进入发布数据。"""
    paths = set()
    for tag in tags:
        path = unquote(tag).strip().lower().split('?', 1)[0].split('#', 1)[0]
        if not path:
            continue
        path = re.sub(r'^(?:https?://)?(?:www\.)?linkdolls\.com(?=/|$)', '', path) or '/'
        if not path.startswith('/'):
            continue
        path = path.rstrip('/') or '/'
        if path == '/linkdolls.com' or re.fullmatch(r'/[a-z]{2}(?:-[a-z]{2})?', path):
            path = '/'
        path = re.sub(r'^/[a-z]{2}(?:-[a-z]{2})?/', '/', path)
        # 仅采用复盘逐单核实过的截断写法，不能按包含关系推测归属。
        path = {
            '/collections/vajankle-foot': '/collections/vajankle-foot-fetish-toys',
            '/collections/vajankle-foot-fetish': '/collections/vajankle-foot-fetish-toys',
            '/collections/shemale-sex-doll': '/collections/shemale-sex-doll-torso-1',
        }.get(path, normalize_order_tag(path))
        paths.add(configured_paths.get(path, path))
    if len(paths) != 1:
        return '@unknown'
    path = paths.pop()
    if not path.startswith('/'):
        return path
    if path in ('/unknow', '/unknown'):
        return '@unknown'
    if re.match(r'^/blogs?(?:/|$)', path):
        return '@blog'
    if re.match(r'^/(?:[0-9]+/)?checkouts?(?:/|$)', path):
        return '@checkout'
    if '/products/' in path:
        return '@pdp'
    if path.startswith('/collections/'):
        return '@collection'
    return '@other'


def physical_orders(orders_all, through):
    """按订单归并已去重的商品行，退款回计下单日。只用观察截止日及以前的记录。"""
    groups = defaultdict(list)
    for row in orders_all:
        order = get_field(row, 'Order name').strip()
        day = normalize_date(get_field(row, 'Day'))
        if order and day and day <= through:
            groups[order].append((day, row))
    for records in groups.values():
        days = []
        tags = set()
        items = defaultdict(int)
        total = 0
        for day, row in records:
            cents = round(parse_money(get_field(row, 'Net sales')) * 100)
            total += cents
            tags.update(get_order_tags(row))
            if not is_product_sale(row):
                continue
            if cents > 0:
                days.append(day)
            items[get_field(row, 'Product title').strip()] += cents
        # 完全退款、纯补款、运保及无商品的售后不计实物订单。
        # 空标题调整只用于识别整单是否已退，不向具体商品分摊。
        if total > 0 and days and sum(items.values()) > 0:
            yield min(days), tags, items


def weekly_operations(orders_all, page_config, weeks, plans=None):
    """同一实物订单仅归一个首访入口与客单价档。跨品牌销售按商品拆分。"""
    from brand_lookup import brand_for_order, product_key, weekly_brand_views, weekly_product_views
    from operations_traffic import weekly_traffic

    weeks = sorted(weeks, key=lambda w: w.split('_')[1])
    plans = plans or {'2026': page_config}
    targets = {
        year: {slug: cfg.get('targets') or quarter_targets({}) for slug, cfg in plan.items()}
        for year, plan in plans.items()
    }
    result = {
        'bands': ORDER_BANDS,
        'weeks': {week: [] for week in weeks},
        'brands': {week: [] for week in weeks},
        'products': {week: [] for week in weeks},
        'views': weekly_brand_views(weeks),
        'productViews': {
            week: [[r['brand'], r['type'], r['sku'], r['views']] for r in rows]
            for week, rows in weekly_product_views(weeks).items()
        },
        'owners': {slug: cfg['owner'] for slug, cfg in page_config.items()},
        'targets': targets['2026'],
        'targetsByYear': targets,
        'traffic': weekly_traffic(weeks, page_config),
    }
    if not weeks:
        return result
    day_to_week = {}
    for week in weeks:
        start = datetime.strptime(week.split('_')[1], '%Y-%m-%d')
        for offset in range(7):
            day_to_week[(start + timedelta(days=offset)).strftime('%Y-%m-%d')] = week
    paths = {path: slug for slug in page_config for path in page_paths(slug)}
    pages = defaultdict(lambda: [0, 0])
    brands = defaultdict(lambda: [0, 0])
    combinations = defaultdict(lambda: [0, defaultdict(int)])
    for day, tags, items in physical_orders(orders_all, max(day_to_week)):
        week = day_to_week.get(day)
        if not week:
            continue
        net = sum(items.values())
        page = first_landing_bucket(tags, paths)
        band = bisect_right(ORDER_BOUNDS, net)
        entry = pages[week, page, band]
        entry[0] += 1
        entry[1] += net
        by_brand = defaultdict(int)
        by_product = defaultdict(int)
        for title, cents in items.items():
            if cents:
                brand = brand_for_order(title, day)
                by_brand[brand] += cents
                kind, sku = product_key(title)
                by_product[brand, kind, sku] += cents
        for brand, cents in by_brand.items():
            if cents:
                entry = brands[week, brand]
                entry[0] += int(cents > 0)
                entry[1] += cents
        # 同组合的多笔订单合并，保留各商品净额。前端每个组合只计一次订单数，
        # 可跨品牌、品类和 SKU 筛选，无需向浏览器传递订单号或原始商品标题。
        signature = tuple(sorted(key for key, cents in by_product.items() if cents))
        entry = combinations[week, page, band, signature]
        entry[0] += 1
        for key in signature:
            entry[1][key] += by_product[key]
    for (week, page, band), (orders, cents) in sorted(pages.items()):
        result['weeks'][week].append(dict(page=page, band=band, orders=orders, sales=cents / 100))
    for (week, brand), (orders, cents) in sorted(brands.items()):
        result['brands'][week].append(dict(brand=brand, orders=orders, sales=cents / 100))
    for (week, page, band, signature), (orders, totals) in sorted(combinations.items()):
        items = [dict(brand=brand, type=kind, sku=sku, sales=totals[brand, kind, sku] / 100)
                 for brand, kind, sku in signature]
        result['products'][week].append(dict(page=page, band=band, orders=orders, items=items))
    return result


def calculate_category_weekly_revenue(orders_all, week_mapping):
    """
    按产品首字母 + 周 汇总订单数据
    返回: {
        'a': {'W10': {'orders': 3, 'revenue': 4536.34}, 'W11': {...}, ...},
        'f': {...},
        ...
    }
    """
    result = defaultdict(lambda: defaultdict(lambda: {'orders': 0, 'revenue': 0.0}))

    for order in orders_all:
        title = get_field(order, 'Product title', '')
        if not title or 'Shipping' in title:
            continue

        prefix = extract_prefix_from_title(title)
        day_raw = get_field(order, 'Day', '').strip()
        day = normalize_date(day_raw)

        if not day:
            continue

        # 确定属于哪一周
        matched_week = None
        for week, (start_str, end_str) in week_mapping.items():
            if start_str <= day <= end_str:
                matched_week = week
                break

        if not matched_week:
            continue

        net_sales = float(get_field(order, 'Net sales', 0) or 0)
        result[prefix][matched_week]['orders'] += 1
        result[prefix][matched_week]['revenue'] += net_sales

    return result

# ==================== 其他辅助函数（保持原样）====================

def parse_clicks_global(week_folder):
    # ... 保持不变 ...
    result = []
    clicks_dir = BASE_PATH / 'clicks'
    if not clicks_dir.exists():
        return result
    match = re.match(r'w\d+_(\d{4}-\d{2}-\d{2})', week_folder)
    if not match:
        return result
    target_date = match.group(1)
    target_file = clicks_dir / f'页面元素点击数{target_date}.csv'
    if not target_file.exists():
        return result
    rank = 0
    try:
        with open(target_file, 'r', encoding='utf-8') as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith('#') or 'Click_URL' in s or '总计' in s:
                    continue
                parts = s.split(',')
                if len(parts) >= 2 and parts[0].strip().startswith('http'):
                    rank += 1
                    url = parts[0].strip()
                    events = int(parts[1] or 0)
                    is_filter = '?' in url and '/products/' not in url
                    if '/products/' in url:
                        name = "产品：" + url.split('/products/')[-1].split('?')[0][:35]
                    elif '?' in url:
                        name = "筛选：" + url.split('?')[-1][:25]
                    else:
                        name = url.split('//')[-1][:35]
                    result.append({'rank': rank, 'type': 'f' if is_filter else 'p', 'name': name, 'clicks': events, 'url': url})
    except Exception as e:
        print(f"读取页面元素点击数失败: {e}")
    return result

def parse_clicks(filepath):
    # ... 保持不变 ...
    clicks = []
    rank = 0
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith('#') or not line.strip() or 'Click_URL' in line or '总计' in line:
                    continue
                parts = line.strip().split(',')
                if len(parts) >= 2 and parts[0].strip().startswith('http'):
                    rank += 1
                    url = parts[0].strip()
                    events = int(parts[1] or 0)
                    if '?' in url and '/products/' not in url:
                        link_type = 'f'
                        name = "筛选：" + url.split('?')[-1][:25]
                    elif '/products/' in url:
                        link_type = 'p'
                        name = "产品：" + url.split('/products/')[-1].split('?')[0][:35]
                    elif '/collections/' in url:
                        link_type = 'n'
                        name = "导航：" + url.split('/collections/')[-1].split('?')[0][:35]
                    else:
                        link_type = 'n'
                        name = url.split('//')[-1][:35]
                    clicks.append({'rank': rank, 'type': link_type, 'name': name, 'clicks': events, 'url': url})
    except:
        pass
    return clicks

def parse_conversion(filepath):
    # ... 保持不变 ...
    conversion = {}
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith('#') or not line.strip():
                    continue
                parts = line.strip().split(',')
                if len(parts) >= 6:
                    device = parts[0].strip().lower()
                    if device in ['mobile', 'desktop', 'tablet']:
                        conversion[device] = {
                            'sessions': int(parts[1] or 0),
                            'viewProduct': int(parts[2] or 0),
                            'addToCart': int(parts[3] or 0),
                            'checkout': int(parts[4] or 0),
                            'purchase': int(parts[5] or 0)
                        }
    except:
        pass
    return conversion

def parse_devices(filepath):
    # ... 保持不变 ...
    devices = []
    for row in parse_csv(filepath):
        if row.get('设备'):
            devices.append({
                'device': {'移动设备': 'mobile', '桌面': 'desktop', '平板电脑': 'tablet'}.get(row['设备'], row['设备']),
                'clicks': int(row.get('点击次数', 0) or 0),
                'impressions': int(row.get('展示', 0) or 0),
                'ctr': row.get('点击率', '0%'),
                'rank': float(row.get('排名', 0) or 0)
            })
    return devices

def parse_queries(filepath):
    # ... 保持不变 ...
    queries = []
    for row in parse_csv(filepath):
        if row.get('热门查询'):
            try:
                rank = float(str(row.get('排名', 999) or 999).replace('%', ''))
                clicks = int(row.get('点击次数', 0) or 0)
                ctr_str = row.get('点击率', '0%') or '0%'
                ctr = float(ctr_str.replace('%', ''))
                imp = int(row.get('展示', 0) or 0)
            except:
                continue
            if rank <= 3:
                tag = 'top3'
            elif rank <= 10:
                tag = 'top10'
            elif rank <= 20:
                tag = 'opp'
            elif clicks == 0:
                tag = 'zero'
            else:
                tag = 'ctr'
            queries.append({'kw': row['热门查询'], 'rank': round(rank, 2), 'clicks': clicks, 'imp': imp, 'ctr': round(ctr, 1), 'tag': tag})
    return queries

def parse_webpage(filepath, category):
    # ... 保持不变 ...
    result = {'clicks': 0, 'impressions': 0, 'ctr': 0, 'rank': 0, 'url': '',
              'available': False, 'reason': '缺少网页.csv' if not filepath.exists() else '网页.csv 未匹配到当前页面网址'}
    for row in parse_csv(filepath):
        if row.get('排名靠前的网页') and is_target_url(row['排名靠前的网页'], category):
            result['url'] = row['排名靠前的网页']
            result['clicks'] = int(row.get('点击次数', 0) or 0)
            result['impressions'] = int(row.get('展示', 0) or 0)
            ctr_str = row.get('点击率', '0%') or '0%'
            result['ctr'] = float(ctr_str.replace('%', ''))
            result['rank'] = float(row.get('排名', 0) or 0)
            result.update(available=True, reason='')
            break
    return result

def _get_landing_field(row, cn_field, en_field):
    """兼容中英文表头"""
    val = row.get(cn_field, '')
    if val == '' or val is None:
        val = row.get(en_field, '')
    return val


def parse_landing_page_stats(week_folder, category):
    # ... 保持不变 ...
    result = {'available': False, 'reason': '缺少该周着陆页访问表', 'missingFields': {}}
    stats_dir = BASE_PATH / 'pageviews'
    if not stats_dir.exists():
        return result
    match = re.match(r'w\d+_(\d{4}-\d{2}-\d{2})', week_folder)
    if not match:
        return result
    target_date = match.group(1)
    import glob
    pattern = str(stats_dir / f'按登陆*{target_date}.csv')
    files = glob.glob(pattern)
    if not files:
        return result
    if len(files) != 1:
        result['reason'] = '同周存在多份着陆页访问表，需确认数据来源'
        return result
    target_file = files[0]
    target_paths = page_paths(category)
    result['reason'] = '着陆页访问表未匹配到当前页面路径'
    try:
        with open(target_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                page_path = _get_landing_field(row, '登陆页面路径', 'Landing page path').strip()
                if page_path in target_paths:
                    result.update(available=True, reason='', path=page_path)
                    fields = [
                        ('sessions', '访问', 'Sessions', int),
                        ('visitors', '在线商店访客', 'Online store visitors', int),
                        ('bounceRate', '跳出率', 'Bounce rate', float),
                        ('pageviewsPerSession', '每次访问的页面浏览量', 'Pageviews per session', float),
                        ('avgSessionDuration', '平均访问持续时间', 'Average session duration', float),
                        ('addToCart', '有商品添加到购物车的访问', 'Sessions with cart additions', int),
                        ('checkout', '到达结账页面的访问', 'Sessions that reached checkout', int),
                        ('purchase', '完成结账的访问', 'Sessions that completed checkout', int)]
                    for key, cn, en, cast in fields:
                        value = _get_landing_field(row, cn, en)
                        try:
                            result[key] = cast(value) if value not in ('', None) else None
                            if result[key] is None:
                                result['missingFields'][key] = f'原表缺少“{cn}”字段或数值'
                        except (ValueError, TypeError):
                            result[key] = None
                            result['missingFields'][key] = f'原表“{cn}”数值格式异常'
                    break
    except Exception as e:
        print(f"读取着陆页数据失败：{e}")
        result.update(available=False, reason='着陆页访问表读取失败')
    return result

def parse_cart_adds(week_path):
    """Fail closed on corrupt exports; an unreadable file is not zero cart adds."""
    result = {'items': [], 'available': False, 'reason': '缺少该周加购商品表', 'source': ''}
    files = sorted(week_path.glob('电子商务购买_商品名称*.csv'))
    if not files:
        return result
    if len(files) != 1:
        result['reason'] = '同周存在多份加购商品表，请确认保留哪份数据'
        return result
    target_file = files[0]
    result['source'] = '/'.join(target_file.parts[-3:])
    try:
        with open(target_file, 'r', encoding='utf-8-sig') as f:
            lines = [line for line in f if not line.strip().startswith('#') and line.strip()]
            if not lines:
                result['reason'] = '加购商品表为空，请重新导出'
                return result
            from io import StringIO
            reader = csv.DictReader(StringIO(''.join(lines)), strict=True)
            required = {'商品名称', '加入购物车的商品数'}
            if not required.issubset(reader.fieldnames or []):
                result['reason'] = '加购商品表缺少商品名称或加入购物车的商品数字段，请重新导出'
                return result
            items = []
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError('字段数量与表头不一致')
                product_name = row.get('商品名称', '').strip()
                if not product_name:
                    continue
                cart_adds = int(row['加入购物车的商品数'])
                if cart_adds < 0:
                    raise ValueError('加购次数为负数')
                if cart_adds > 0:
                    items.append({'name': product_name[:80], 'cartAdds': cart_adds})
            result.update(items=sorted(items, key=lambda x: x['cartAdds'], reverse=True),
                          available=True, reason='')
    except UnicodeError:
        result['reason'] = '加购商品表编码损坏，无法可靠读取，请重新导出 UTF-8 CSV 原文件'
    except (csv.Error, ValueError):
        result['reason'] = '加购商品表结构或数值损坏，无法可靠读取，请重新导出'
    except OSError:
        result['reason'] = '加购商品表无法读取，请检查文件权限或重新导出'
    return result

def parse_pageviews_global(week_folder, page_config=None):
    # ... 保持不变 ...
    result = {}
    pageviews_dir = BASE_PATH / 'pageviews'
    if not pageviews_dir.exists():
        return result
    match = re.match(r'w\d+_(\d{4}-\d{2}-\d{2})', week_folder)
    if not match:
        return result
    target_date = match.group(1)
    target_file = pageviews_dir / f'页面浏览数{target_date}.csv'
    if not target_file.exists():
        return result
    path_to_cat = {}
    if page_config:
        for cat, cfg in page_config.items():
            for landing_page in page_paths(cat):
                path_to_cat[landing_page] = cat
    try:
        with open(target_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            for line in lines:
                if line.startswith('#') or not line.strip():
                    continue
                parts = line.strip().split(',')
                if len(parts) >= 3 and parts[0].strip() and parts[0].startswith('/'):
                    path = parts[0].strip()
                    if path in path_to_cat:
                        cat = path_to_cat[path]
                        result[cat] = {'pageviews': int(parts[1] or 0), 'activeUsers': int(parts[2] or 0), 'available': True}
    except Exception as e:
        print(f"读取页面浏览数失败: {e}")
    return result

def find_file(directory, keyword):
    # ... 保持不变 ...
    try:
        for f in Path(directory).iterdir():
            if f.is_file() and keyword in f.name:
                return f
    except Exception:
        pass
    return None

def aggregate_week(category, week_folder):
    # ... 保持不变（略，与原始文件相同），此处省略以节省篇幅，实际实现需保留 ...
    week_path = BASE_PATH / category / week_folder
    match = re.match(r'w(\d+)_(\d{4}-\d{2}-\d{2})', week_folder)
    week_num = int(match.group(1)) if match else 0
    date_str = match.group(2) if match else ''
    result = {
        'category': category,
        'week': f'W{week_num}',
        'weekFolder': week_folder,
        'date': date_str,
        'hasData': False,
        'cloudPlaceholder': not week_path.is_dir() or not has_week_data_files(week_path),
        'gsc': {'clicks': 0, 'impressions': 0, 'ctr': 0, 'rank': 0, 'url': ''},
        'ga4': {'pageviews': 0, 'activeUsers': 0, 'available': False, 'reason': '该周页面浏览表缺失或未匹配到当前页面'},
        'landingPage': {'available': False, 'reason': '缺少该周着陆页访问表', 'missingFields': {}},
        'queries': [],
        'devices': [],
        'countries': [],
        'clicks': [],
        # 区分“该周没有任何产品点击”与“该周未导入页面点击数据”。
        # 点击率目标报表不能把缺失数据误判为 0%。
        'clickDataAvailable': False,
        'conversion': {}
    }
    webpage = parse_webpage(week_path / '网页.csv', category)
    result['gsc'] = webpage
    result['queries'] = parse_queries(week_path / '查询数.csv')
    result['queryStatus'] = {'available': (week_path / '查询数.csv').is_file(), 'reason': '缺少查询数.csv'}
    result['devices'] = parse_devices(week_path / '设备.csv')
    result['gscScope'] = gsc_scope_status(week_path, category)
    result['deviceStatus'] = dict(result['gscScope'])
    if not result['devices']:
        result['deviceStatus'] = {'available': False, 'reason': '缺少设备.csv 或无有效设备记录'}
    result['countries'] = parse_devices(week_path / '国家_地区.csv')
    click_file = week_path / '页面点击数.csv'
    result['clickDataAvailable'] = click_file.exists()
    result['clicks'] = parse_clicks(click_file)
    conv_file = find_file(week_path, '购买历程_设备类别')
    result['conversionStatus'] = {'available': bool(conv_file), 'reason': '缺少购买历程_设备类别*.csv'}
    if conv_file:
        result['conversion'] = parse_conversion(conv_file)
    if result['gsc']['clicks'] > 0:
        result['hasData'] = True
    landing_data = parse_landing_page_stats(week_folder, category)
    if landing_data:
        result['landingPage'] = landing_data
    cart_data = parse_cart_adds(week_path)
    result['cartAdds'] = cart_data.pop('items')[:20]
    result['cartStatus'] = cart_data
    result['missingSources'] = [name for name, available in [
        ('网页.csv', (week_path / '网页.csv').is_file()),
        ('查询数.csv', result['queryStatus']['available']),
        ('页面点击数.csv', result['clickDataAvailable']),
        ('购买历程_设备类别*.csv', bool(conv_file)),
        ('电子商务购买_商品名称*.csv', bool(cart_data.get('source'))),
    ] if not available]
    result['hasData'] = any((webpage.get('available'), result['queryStatus']['available'],
                             result['clickDataAvailable'], bool(conv_file),
                             landing_data.get('available'), cart_data.get('available')))
    return result

# ==================== main ====================

def main():
    baseline = load_page_config()
    orders_all = load_orders_all()
    
    # 只聚合配置中声明的分类，避免把缓存/空目录当成业务分类。
    categories = sorted(
        category for category in baseline
        if (BASE_PATH / category).is_dir()
    )
    
    # 聚合数据
    all_data = {}
    weeks = set()
    target_week = os.environ.get('DASHBOARD_TARGET_WEEK', '')
    placeholders = json.loads(os.environ.get('DASHBOARD_PLACEHOLDERS', '{}'))
    if target_week and not WEEK_FOLDER_PATTERN.fullmatch(target_week):
        raise ValueError('无效的云端观察周')
    if target_week:
        weeks.add(target_week)
    for entries in placeholders.values():
        for week in entries:
            if not WEEK_FOLDER_PATTERN.fullmatch(week):
                raise ValueError('无效的历史待补齐周次')
            weeks.add(week)
    
    # 先收集所有周
    for category in categories:
        cat_path = BASE_PATH / category
        for week_folder in cat_path.iterdir():
            if (
                week_folder.is_dir()
                and WEEK_FOLDER_PATTERN.match(week_folder.name)
                and has_week_data_files(week_folder)
            ):
                weeks.add(week_folder.name)
    
    # 订单按交易日分年：跨年周的两段分别归入各自的自然年/季度。
    week_mapping = build_week_mapping(weeks)
    years = {day[:4] for period in week_mapping.values() for day in period}
    orders_by_year = defaultdict(list)
    through = max((end for _, end in week_mapping.values()), default='')
    for order in orders_all:
        day = normalize_date(get_field(order, 'Day'))
        if day and day <= through:
            orders_by_year[day[:4]].append(order)
    plans = annual_plans(baseline, years)
    config_by_year = {
        year: {slug: {k: v for k, v in cfg.items() if k != 'targets'} for slug, cfg in plan.items()}
        for year, plan in plans.items()
    }
    revenue_by_year = {year: {} for year in plans}
    latest_year = max((w[4:8] for w in weeks), default='2026')
    page_config = config_by_year[latest_year]

    # 批量读取每个周的页面浏览数（所有分类共用，按精确路径匹配）
    pageviews_cache = {}
    for week in weeks:
        pageviews_cache[week] = parse_pageviews_global(week, page_config)
    
    print(f"📊 页面浏览数缓存: {len(pageviews_cache)} 周")
    
    for category in categories:
        all_data[category] = {}
        cat_path = BASE_PATH / category
        
        week_order_ids = defaultdict(set)
        for year, revenue in revenue_by_year.items():
            revenue[category] = calculate_revenue_by_category(orders_by_year[year], category, week_order_ids)
        
        category_weeks = {p.name for p in cat_path.iterdir() if p.is_dir()
                          and WEEK_FOLDER_PATTERN.match(p.name) and has_week_data_files(p)}
        if target_week:
            category_weeks.add(target_week)
        category_weeks.update(placeholders.get(category, []))
        for week_name in sorted(category_weeks, key=lambda w: w[4:]):
            data = aggregate_week(category, week_name)
            year = week_name[4:8]
            data['config'] = config_by_year[year][category]
            data['revenue'] = revenue_by_year[year][category]
            data['weeklyOrders'] = len(week_order_ids[week_name])
            cached = pageviews_cache[week_name].get(category, {})
            if cached:
                data['ga4'] = cached
                if cached['pageviews'] > 0:
                    data['hasData'] = True
            all_data[category][week_name] = data
    
    # 输出原有 dashboard_detail.json
    output = {
        'stats': {
            'categories': sorted(categories),
            'weeks': sorted(weeks, key=lambda w: w[4:]),
            'totalCategories': len(categories),
            'totalWeeks': len(weeks),
            'pagesWithConfig': len(page_config)
        },
        'config': page_config,
        'configByYear': config_by_year,
        'revenueByYear': revenue_by_year,
        'data': all_data
    }
    
    output_path = BASE_PATH / 'dashboard_detail.json'
    with open(output_path, 'w', encoding='utf-8') as f:
        # Keep the growing dashboard payload compact without changing its data.
        json.dump(output, f, ensure_ascii=False, separators=(',', ':'))

    operations = weekly_operations(orders_all, plans[latest_year], weeks, plans)
    with (BASE_PATH / 'operations_data.json').open('w', encoding='utf-8') as f:
        json.dump(operations, f, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    
    # ===== 新增：按产品首字母 + 按周汇总收入 =====
    prefix_weekly_revenue = calculate_category_weekly_revenue(orders_all, week_mapping)

    prefix_names = {
        'a': 'Ass 臀部', 'b': 'Boob 胸部', 'd': 'Dildo 假阳具',
        'f': 'Full Doll 完整娃', 'h': 'Head 头部', 'l': 'Legs 腿部',
        'm': 'Male 男性', 'p': 'Pussy 内部', 't': 'Torso 躯干',
        'v': 'Vajankle 足踝', 'other': 'Other 其他'
    }

    # 按周文件夹顺序生成周标签列表
    week_labels = list(week_mapping)

    cat_data_categories = []
    for prefix in sorted(prefix_weekly_revenue.keys()):
        weekly_data = prefix_weekly_revenue[prefix]
        weekly_orders = [weekly_data.get(w, {}).get('orders', 0) for w in week_labels]
        weekly_rev = [round(weekly_data.get(w, {}).get('revenue', 0), 2) for w in week_labels]

        cat_data_categories.append({
            'key': prefix,
            'name': prefix_names.get(prefix, prefix.upper()),
            'weeklyRevenue': weekly_rev,
            'weeklyOrders': weekly_orders,
            'totalRevenue': round(sum(weekly_rev), 2),
            'totalOrders': sum(weekly_orders)
        })

    cat_output = {
        'weeks': week_labels,
        'categories': cat_data_categories,
        'weekMapping': {w: list(week_mapping.get(w, ('', ''))) for w in week_labels}
    }

    cat_output_path = BASE_PATH / 'category_revenue.json'
    with open(cat_output_path, 'w', encoding='utf-8') as f:
        json.dump(cat_output, f, ensure_ascii=False, indent=2)

    # 统计
    with_data = sum(1 for cat in all_data.values() for w in cat.values() if w['hasData'])
    with_revenue = sum(1 for cat in all_data.values() for w in cat.values() 
                       if any(w.get('revenue', {}).get(q, {}).get('orders', 0) > 0 for q in ['Q1','Q2','Q3','Q4']))
    
    print(f"\n✅ 聚合完成！")
    print(f"   分类数: {len(categories)}")
    print(f"   周数: {len(weeks)}")
    print(f"   有流量数据: {with_data}")
    print(f"   有收入数据: {with_revenue}")
    print(f"   输出 dashboard_detail.json: {output_path}")
    print(f"   输出 category_revenue.json: {cat_output_path}")
    print(f"   输出 operations_data.json: {BASE_PATH / 'operations_data.json'}")

if __name__ == '__main__':
    main()
