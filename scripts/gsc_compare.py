"""Compare seven GSC exports per page. Keep individual rows off public runners' logs."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
import re

from drive_snapshot import Drive, FIELDS, FOLDER
from gsc_collect import FILES, FILTER, TABLES, METRICS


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


def audit(auto, manual, week, urls):
    results = {}
    for slug in urls:
        rel = f'landing-page-data/{slug}/{week}'
        results[slug] = [compare(auto / rel / f, manual / rel / f) for f in FILES]
    summary = [f'## {week} · GSC 只读试运行（未发布）',
               '比对顺序为文件、格式、计数、行集、点击率和排名。只列首个差异，自动查询行数可能超过人工导出。',
               '', '|页面|' + '|'.join(FILES) + '|', '|---' * (1 + len(FILES)) + '|']
    for slug, statuses in results.items():
        summary.append('|' + slug + '|' + '|'.join(statuses) + '|')
    for name, statuses in zip(FILES, zip(*results.values())):
        summary.append(f'\n{name} 一致 {statuses.count("一致")}/{len(urls)}，缺表 {statuses.count("缺表")}。')
    return '\n'.join(summary)
