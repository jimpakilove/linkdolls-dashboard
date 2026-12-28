"""Collect a finalized GSC week into a new private folder. No uploads or publication."""
import argparse
import csv
from datetime import date, timedelta
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import quote

from build_cloud_dashboard import last_complete_week

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://linkdolls.com/'
SITES = (ORIGIN,)
API = 'https://www.googleapis.com/webmasters/v3/sites'
SCOPE = 'https://www.googleapis.com/auth/webmasters.readonly'
EXCLUDED_COUNTRY = 'IND'
TABLES = {
    'page': ('网页.csv', '排名靠前的网页'),
    'date': ('图表.csv', '日期'),
    'device': ('设备.csv', '设备'),
    'country': ('国家_地区.csv', '国家/地区'),
    'query': ('查询数.csv', '热门查询'),
    'searchAppearance': ('搜索结果呈现.csv', '搜索结果呈现'),
}
FILTER = '过滤器.csv'
FILES = [name for name, _ in TABLES.values()] + [FILTER]
METRICS = ['点击次数', '展示', '点击率', '排名']
DEVICE = {'MOBILE': '移动设备', 'DESKTOP': '桌面', 'TABLET': '平板电脑'}
APPEARANCE = {'PRODUCT_SNIPPETS': '产品摘要', 'MERCHANT_LISTINGS': '商家信息'}
LIMIT = 25000


def pages():
    config = json.loads((ROOT / 'config/cloud-publish-policy.json').read_text())
    urls = {}
    for category in config['required_categories']:
        if category == 'sex-doll-videos':
            continue
        if not re.fullmatch('[a-z0-9][a-z0-9.-]*', category) or category in urls:
            raise ValueError('无效或重复的分类')
        slug = 'in-stock-usa-1' if category == 'in-stock-usa' else category
        urls[category] = ORIGIN if category == 'linkdolls.com' else ORIGIN + 'collections/' + slug
    if not urls or len(set(urls.values())) != len(urls):
        raise ValueError('网址清单为空或包含重复网址')
    return urls


def week_name(start):
    if start.weekday() or start > last_complete_week():
        raise ValueError('请选择已结束自然周的周一')
    return f'w{start.isocalendar().week:02d}_{start}'


def dates(start):
    return [(start + timedelta(days=i)).isoformat() for i in range(7)]


def filters(start, url, *, exclude_india=True):
    def fmt(d):
        return f'{d.year}年{d.month}月{d.day}日'
    rows = [['过滤器', '值'], ['搜索类型', '网页（基于文本）'],
            ['日期', fmt(start) + '-' + fmt(start + timedelta(days=6))], ['网页', url]]
    if exclude_india:
        rows.append(['国家/地区', '排除印度（IND）'])
    return rows


@lru_cache(maxsize=None)
def country_name(code):
    import pycountry
    from babel import Locale
    record = pycountry.countries.get(alpha_3=code.upper())
    return Locale.parse('zh_Hans').territories.get(record.alpha_2, code) if record else code


class SearchConsole:
    def __init__(self):
        import google.auth
        from google.auth.transport.requests import AuthorizedSession
        credentials, _ = google.auth.default(scopes=[SCOPE])
        self.session = AuthorizedSession(credentials)
        sites = self.request(API).get('siteEntry', [])
        accessible = {s['siteUrl'] for s in sites if s.get('permissionLevel') in
                      ('siteOwner', 'siteFullUser', 'siteRestrictedUser')}
        site = next((s for s in SITES if s in accessible), None)
        if not site:
            raise RuntimeError('未找到可读取的 linkdolls.com 资源，请检查 GSC 用户和权限')
        self.endpoint = API + '/' + quote(site, safe='') + '/searchAnalytics/query'

    def request(self, url, body=None):
        from requests.exceptions import RequestException
        from google.auth.exceptions import GoogleAuthError
        for attempt in range(6):
            try:
                response = self.session.request('POST' if body else 'GET', url,
                                                json=body, timeout=60)
            except GoogleAuthError:
                raise RuntimeError('GSC 只读身份授权失败') from None
            except RequestException:
                if attempt == 5:
                    raise RuntimeError('GSC 网络请求失败') from None
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f'GSC 请求返回 HTTP {response.status_code}，请检查 API、站点权限和查询条件')
            time.sleep(2 ** attempt)
        raise RuntimeError('GSC 限流或临时不可用，已重试')

    def rows(self, start, dimension, url=None, *, exclude_india=True):
        body = dict(startDate=str(start), endDate=dates(start)[-1], type='web',
                    dimensions=[dimension], dataState='final', rowLimit=LIMIT)
        if url:
            conditions = [dict(dimension='page', operator='equals', expression=url)]
            if exclude_india:
                conditions.append(dict(dimension='country', operator='notEquals',
                                       expression=EXCLUDED_COUNTRY))
            body['dimensionFilterGroups'] = [{'groupType': 'and', 'filters': conditions}]
            body['aggregationType'] = 'byPage'
        result = {}
        while True:
            data = self.request(self.endpoint, dict(body, startRow=len(result)))
            if url and data.get('responseAggregationType') != 'byPage':
                raise ValueError('响应非按页汇总')
            rows = data.get('rows', [])
            for row in rows:
                key, = row['keys']
                if not key or key in result or (dimension == 'page' and key != url):
                    raise ValueError('GSC 键为空、重复或网页范围错误')
                # An explicit empty day differs from a missing date. No CTR/rank exists.
                if dimension == 'date' and row['clicks'] == row['impressions'] == 0:
                    result[key] = [0, 0, '', '']
                    continue
                values = [row[k] for k in ('clicks', 'impressions', 'ctr', 'position')]
                if not all(math.isfinite(v) and v >= 0 for v in values):
                    raise ValueError('GSC 指标无效')
                clicks, impressions, ctr, position = values
                if clicks != int(clicks) or impressions != int(impressions) or not impressions:
                    raise ValueError('GSC 计数无效')
                # The UI exports one decimal place for daily position, two elsewhere.
                rank = f'{position:.1f}' if dimension == 'date' else f'{position:.2f}'
                result[key] = [int(clicks), int(impressions), f'{ctr*100:.2f}%', rank]
            if len(rows) < LIMIT:
                return result


def collect_page(client, start, url, *, exclude_india=True):
    tables = {FILTER: filters(start, url, exclude_india=exclude_india)}
    raw = {}
    for dim, (file, title) in TABLES.items():
        rows = raw[dim] = client.rows(start, dim, url, exclude_india=exclude_india)
        if dim == 'page' and set(rows) != {url}:
            raise ValueError('目标网页无有效汇总，保留缺失')
        if dim == 'date':
            if not set(rows) <= set(dates(start)):
                raise ValueError('日期超出目标周')
            if any(sum(row[i] for row in rows.values()) != raw['page'][url][i] for i in (0, 1)):
                raise ValueError('每日点击或展示与网页周合计不一致')
            rows = dict(sorted(rows.items()))
        table = [[title] + METRICS]
        for key, metrics in rows.items():
            if dim == 'country':
                if exclude_india and key.upper() == EXCLUDED_COUNTRY:
                    raise ValueError('过滤后的国家表仍包含印度，停止生成')
                key = country_name(key)
            elif dim == 'device':
                key = DEVICE.get(key.upper(), key)
            elif dim == 'searchAppearance':
                key = APPEARANCE.get(key, key)
            table.append([key] + metrics)
        tables[file] = table
    return tables


def collect(client, start, destination, urls, *, exclude_india=True):
    week = week_name(start)
    if destination.exists():
        raise ValueError('必须使用新的输出目录，禁止覆盖原表')
    # Only the property-level readiness check is independent of country filters.
    finalized = client.rows(start, 'date')
    if set(finalized) != set(dates(start)):
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / 'result'
        for slug, url in urls.items():
            try:
                tables = collect_page(client, start, url, exclude_india=exclude_india)
            except (RuntimeError, ValueError) as exc:
                raise RuntimeError(f'{slug} · {exc}') from None
            folder = stage / 'landing-page-data' / slug / week
            folder.mkdir(parents=True)
            for file, rows in tables.items():
                with (folder / file).open('x', encoding='utf-8', newline='') as f:
                    csv.writer(f).writerows(rows)
        stage.rename(destination)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--week-start', type=date.fromisoformat, default=last_complete_week())
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--compare-drive', action='store_true')
    parser.add_argument('--expect-final', action='store_true')
    args = parser.parse_args()
    week = week_name(args.week_start)
    urls = pages()
    client = SearchConsole()
    if not collect(client, args.week_start, args.destination, urls):
        print(f'{week} 尚未取得七天已定稿数据，未写文件，未补零。')
        if args.expect_final:
            raise RuntimeError('请稍后复查 GSC 数据覆盖')
        return
    print(f'{week} · 排除印度 · {len(urls)} 页，已生成 {len(urls)*len(FILES)} 份临时 CSV。')
    if args.compare_drive:
        from gsc_compare import audit, download_week, scope_summary
        with tempfile.TemporaryDirectory() as reference:
            # Historical Drive exports include India. Fetch their matching control
            # separately so differences in geography never look like missing traffic.
            control = Path(reference) / 'worldwide'
            if not collect(client, args.week_start, control, urls, exclude_india=False):
                raise RuntimeError('全地区对照数据尚未定稿')
            download_week(week, urls, Path(reference))
            summary = scope_summary(args.destination, control, week, urls)
            summary += '\n\n' + audit(control, Path(reference), week, urls)
        print(summary)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
                out.write(summary + '\n')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error))
