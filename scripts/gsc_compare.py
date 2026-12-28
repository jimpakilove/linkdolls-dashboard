"""Compare seven GSC exports per page. Keep individual rows off public runners' logs."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import date
import csv
import hashlib
import json
import os
import re

from drive_snapshot import Drive, FIELDS, FOLDER
from gsc_collect import FILES, FILTER, TABLES, METRICS, dates


def children(drive, parent, names, folders):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', parent):
        raise ValueError('云盘目录 ID 不正确')
    result = {}
    params = dict(q=f"'{parent}' in parents and trashed = false", pageSize=1000,
                  fields=f'nextPageToken,incompleteSearch,files({FIELDS})',
                  supportsAllDrives=True, includeItemsFromAllDrives=True)
    while True:
        page = drive.get('files', **params).json()
        if page.get('incompleteSearch'):
            raise RuntimeError('云盘目录读取不完整')
        for item in page.get('files', []):
            name = item['name']
            if name not in names:
                continue
            if name in result or (item['mimeType'] == FOLDER) != folders:
                raise ValueError('对账目录含重名或格式错误的文件')
            result[name] = item
        if not page.get('nextPageToken'):
            return result
        params['pageToken'] = page['nextPageToken']


def download_week(week, urls, root):
    drive = Drive()
    base = 'landing-page-data'
    roots = os.getenv('DRIVE_FOLDER_IDS')
    parent = (json.loads(roots)[base] if roots else
              children(drive, os.environ['DRIVE_FOLDER_ID'], [base], True)[base]['id'])
    folders = children(drive, parent, urls, True)

    def load(slug):
        weeks = children(drive, folders[slug]['id'], [week], True)
        if week not in weeks:
            return
        folder = weeks[week]['id']
        before = children(drive, folder, FILES, False)
        path = root / base / slug / week
        path.mkdir(parents=True)
        for name, item in before.items():
            if not item.get('md5Checksum'):
                raise ValueError('云盘需要原始 CSV')
            content = drive.get('files/' + item['id'], alt='media', supportsAllDrives=True).content
            if hashlib.md5(content).hexdigest() != item['md5Checksum']:
                raise ValueError('云盘表下载校验失败')
            (path / name).write_bytes(content)
        if before != children(drive, folder, FILES, False):
            raise ValueError('对账期间原表发生变化，需重试')

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(load, folders))


def read_table(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        header = next(reader, [])
        rows = [r for r in reader if r]
    headers = {file: [title] + METRICS for file, title in TABLES.values()}
    headers[FILTER] = ['过滤器', '值']
    if header != headers[path.name] or any(len(r) != len(header) for r in rows):
        raise ValueError('列名或行长度异常')
    result = {}
    for key, *values in rows:
        if not key or key in result:
            raise ValueError('空键或重复键')
        if path.name == FILTER:
            result[key] = values[0]
        else:
            clicks, impressions, ctr, rank = values
            result[key] = (int(clicks), int(impressions), float(ctr.rstrip('%')) if ctr else None,
                           float(rank) if rank else None)
    return result


def compare(auto, manual):
    if not manual.is_file():
        return '缺表'
    try:
        a, b = read_table(auto), read_table(manual)
    except (ValueError, csv.Error):
        return '格式'
    if auto.name == FILTER:
        return '一致' if a == b else '范围'
    for key in a.keys() & b.keys():
        if a[key][:2] != b[key][:2]:
            return '计数'
    if set(a) != set(b):
        return '行集'
    for key, values in a.items():
        for left, right in zip(values[2:], b[key][2:]):
            if left != right and (left is None or right is None or abs(left - right) > .010001):
                return '比率或排名'
    return '一致'


def reconcile_days(auto, manual, week, urls):
    # Only publish counts of mismatches and combined deltas, never individual CSV rows.
    days = dates(date.fromisoformat(week.split('_')[1]))
    changed = Counter()
    delta = {day: [0, 0] for day in days}
    comparable = last_day = sum_ok = 0
    for slug in urls:
        rel = f'landing-page-data/{slug}/{week}'
        if compare(auto / rel / FILTER, manual / rel / FILTER) != '一致':
            continue
        try:
            a, b = [read_table(folder / rel / '图表.csv') for folder in (auto, manual)]
            page = read_table(manual / rel / '网页.csv')
        except (ValueError, csv.Error, FileNotFoundError):
            continue
        if set(a) != set(days) or set(b) != set(days) or set(page) != {urls[slug]}:
            continue
        comparable += 1
        sum_ok += all(sum(row[i] for row in b.values()) == page[urls[slug]][i] for i in (0, 1))
        diff = [day for day in days if a[day][:2] != b[day][:2]]
        last_day += diff == days[-1:]
        changed.update(diff)
        for day in diff:
            for i in (0, 1):
                delta[day][i] += a[day][i] - b[day][i]
    out = [f'逐日可比 {comparable}/{len(urls)} 页，人工日表与人工周表计数相符 {sum_ok} 页，'
           f'仅周日计数有差异 {last_day} 页。差额按接口定稿减人工导出计算。']
    if comparable:
        for day in days:
            out.append(f'{day} · 计数差异 {changed[day]} 页，点击 {delta[day][0]:+d}，展示 {delta[day][1]:+d}。')
        out.append(f'周合计差额 · 点击 {sum(r[0] for r in delta.values()):+d}，'
                   f'展示 {sum(r[1] for r in delta.values()):+d}。')
    return out


def scope_summary(filtered, control, week, urls):
    """Separate visible India rows from the non-additive page/country gap."""
    delta = [0, 0]
    india = [0, 0]
    unallocated = [0, 0]
    different = mismatch = 0
    for slug, url in urls.items():
        rel = f'landing-page-data/{slug}/{week}'
        countries = read_table(control / rel / '国家_地区.csv')
        remaining = read_table(filtered / rel / '国家_地区.csv')
        if '印度' in remaining:
            raise ValueError('过滤后仍发现印度')
        non_india = {k: v[:2] for k, v in countries.items() if k != '印度'}
        different += non_india != {k: v[:2] for k, v in remaining.items()}
        for i, path in enumerate((control / rel, filtered / rel)):
            rows = read_table(path / '网页.csv')
            if set(rows) != {url}:
                raise ValueError('对照网页范围错误')
            if i == 1:
                mismatch += any(rows[url][j] != sum(v[j] for v in non_india.values())
                                for j in (0, 1))
            for j in (0, 1):
                delta[j] += rows[url][j] * (1 if i == 0 else -1)
                if i == 0:
                    if '印度' in countries:
                        india[j] += countries['印度'][j]
                    unallocated[j] += rows[url][j] - sum(v[j] for v in countries.values())
    return (f'## {week} · 主采集排除印度（未发布）\n\n'
            f'{len(urls)} 个页面均已检查，过滤后国家表未出现印度。'
            f'全地区减排除印度的网页合计差额 · 点击 {delta[0]:+d}，展示 {delta[1]:+d}。\n\n'
            f'全地区定稿国家表中可见印度 · 点击 {india[0]}，展示 {india[1]}。'
            f'全地区网页与国家明细差额 · 点击 {unallocated[0]:+d}，展示 {unallocated[1]:+d}。'
            '此差额不能归到印度。\n\n'
            f'非印度国家明细计数变化 {different} 页，排除印度网页与原非印度明细合计不符 {mismatch} 页。'
            '跨期比较应使用相同的国家筛选条件。')


def audit(auto, manual, week, urls):
    results = {}
    for slug in urls:
        rel = f'landing-page-data/{slug}/{week}'
        scope = compare(auto / rel / FILTER, manual / rel / FILTER)
        results[slug] = [compare(auto / rel / f, manual / rel / f) if scope == '一致'
                         or f == FILTER else '不可比' for f in FILES]
    summary = [f'## {week} · 全地区对照与云盘人工表（未发布）',
               '比对顺序为文件、格式、计数、行集、点击率和排名。只列首个差异，自动查询行数可能超过人工导出。',
               '', '|页面|' + '|'.join(FILES) + '|', '|---' * (1 + len(FILES)) + '|']
    for slug, statuses in results.items():
        summary.append('|' + slug + '|' + '|'.join(statuses) + '|')
    for name, statuses in zip(FILES, zip(*results.values())):
        summary.append(f'\n{name} 一致 {statuses.count("一致")}/{len(urls)}，缺表 {statuses.count("缺表")}。')
    summary.extend('\n' + line for line in reconcile_days(auto, manual, week, urls))
    return '\n'.join(summary)
