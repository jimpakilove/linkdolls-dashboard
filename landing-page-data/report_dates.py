"""Resolve the global GA4 item export consistently across all dashboard views."""
from datetime import date
import re

SUPPORTED_YEARS = (2026, 2027)
PRODUCT_PREFIX = '电子商务购买_商品名称'


def product_monday(name):
    """Accept legacy MMDD (unique Monday), YYYYMMDD and YYYY-MM-DD."""
    match = re.fullmatch(PRODUCT_PREFIX + r'(\d{4}|\d{8}|\d{4}-\d\d-\d\d)\.csv', name)
    if not match:
        return None
    suffix = match[1].replace('-', '')
    candidates = [str(year) + suffix for year in SUPPORTED_YEARS] if len(suffix) == 4 else [suffix]
    mondays = []
    for value in candidates:
        try:
            day = date(int(value[:4]), int(value[4:6]), int(value[6:]))
        except ValueError:
            continue
        if day.weekday() == 0 and day.year in SUPPORTED_YEARS:
            mondays.append(day)
    if len(mondays) != 1:
        raise ValueError(f'{name} 无法确定唯一的周一，请核对并使用 YYYY-MM-DD')
    return mondays[0]


def product_files(folder):
    """Index by the actual Monday, rejecting duplicates even across formats."""
    result = {}
    for path in sorted(folder.glob(PRODUCT_PREFIX + '*.csv')):
        monday = product_monday(path.name)
        if monday is None:
            continue
        if monday in result:
            raise ValueError(f'{monday} 的公共商品表重复：{result[monday].name}、{path.name}')
        result[monday] = path
    return result
