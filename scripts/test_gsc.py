import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import gsc_collect as g
from gsc_compare import audit, compare, read_table, scope_summary
sys.path.insert(0, str(g.ROOT / 'landing-page-data'))
import aggregate_detail as dashboard

START = date(2026, 3, 2)
URL = g.ORIGIN
WEEK = 'w10_2026-03-02'


def fake_rows(start, dimension, url=None, *, exclude_india=True):
    if dimension == 'date':
        return {day: [1, 4, '25.00%', '2.40'] for day in g.dates(start)}
    if dimension == 'searchAppearance':
        return {}
    if dimension == 'query':
        return {'example': [5, 20, '25.00%', '2.40'], 'a, b': [2, 8, '25.00%', '2.40']}
    key = dict(page=url, country='usa', device='MOBILE')[dimension]
    return {key: [7, 28, '25.00%', '2.40']}


class GscTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'new'
        self.urls = {'linkdolls.com': URL}
        self.path = self.out / 'landing-page-data' / 'linkdolls.com' / WEEK
        self.client = Mock()
        self.client.rows.side_effect = fake_rows

    def test_scope(self):
        pages = g.pages()
        self.assertNotIn('sex-doll-videos', pages)
        self.assertEqual(pages['linkdolls.com'], URL)
        self.assertTrue(pages['in-stock-usa'].endswith('/in-stock-usa-1'))
        for slug, url in pages.items():
            self.assertTrue(dashboard.is_target_url(url, slug))

    def test_pagination(self):
        api = object.__new__(g.SearchConsole)
        api.endpoint = 'example'
        row = dict(keys=['abc'], clicks=2, impressions=8, ctr=.25, position=2.3456)
        api.request = Mock(side_effect=[dict(rows=[row], responseAggregationType='byPage'),
                                       dict(responseAggregationType='byPage')])
        with patch.object(g, 'LIMIT', 1):
            self.assertEqual(api.rows(START, 'query', URL)['abc'], [2, 8, '25.00%', '2.35'])
        body = api.request.call_args.args[1]
        self.assertEqual(body['startRow'], 1)
        self.assertEqual(body['dataState'], 'final')
        self.assertEqual(body['dimensionFilterGroups'][0]['filters'],
                         [dict(dimension='page', operator='equals', expression=URL),
                          dict(dimension='country', operator='notEquals', expression='IND')])

    def test_all_dimensions(self):
        api = object.__new__(g.SearchConsole)
        api.endpoint = 'example'
        api.request = Mock(return_value=dict(responseAggregationType='byPage'))
        for dimension in g.TABLES:
            for exclude in (True, False):
                api.rows(START, dimension, URL, exclude_india=exclude)
                group, = api.request.call_args.args[1]['dimensionFilterGroups']
                self.assertEqual(group['groupType'], 'and')
                self.assertEqual(group['filters'][0]['expression'], URL)
                self.assertEqual(group['filters'][1:], [
                    dict(dimension='country', operator='notEquals', expression='IND')
                ] if exclude else [])

    def test_reject_india_leak(self):
        def leaked(start, dim, url=None, **options):
            if dim == 'country':
                return {'ind': [1, 4, '25%', '2.4']}
            return fake_rows(start, dim, url, **options)
        self.client.rows.side_effect = leaked
        with self.assertRaisesRegex(RuntimeError, '仍包含印度'):
            g.collect(self.client, START, self.out, self.urls)
        self.assertFalse(self.out.exists())

    @patch.object(g, 'country_name', side_effect={'usa': '美国', 'ind': '印度'}.__getitem__)
    def test_separate_control(self, _):
        def worldwide(start, dim, url=None, *, exclude_india=True):
            rows = fake_rows(start, dim, url)
            if not exclude_india and dim == 'country':
                rows['ind'] = [2, 8, '25%', '2.40']
            if not exclude_india and dim in ('page', 'date'):
                for row in rows.values():
                    row[0] *= 2
                    row[1] *= 2
            return rows
        self.client.rows.side_effect = worldwide
        control = self.out.parent / 'worldwide'
        g.collect(self.client, START, self.out, self.urls)
        g.collect(self.client, START, control, self.urls, exclude_india=False)
        self.assertIn('排除印度', read_table(self.path / g.FILTER)['国家/地区'])
        self.assertNotIn('国家/地区', read_table(control / self.path.relative_to(self.out) / g.FILTER))
        report = scope_summary(self.out, control, WEEK, self.urls)
        self.assertIn('点击 +7，展示 +28', report)
        self.assertIn('可见印度 · 点击 2，展示 8', report)
        self.assertIn('网页与国家明细差额 · 点击 +5，展示 +20', report)
        self.assertIn('合计不符 0 页', report)
        self.assertIn('不可比', audit(control, self.out, WEEK, self.urls))

    def test_explicit_zero_day(self):
        api = object.__new__(g.SearchConsole)
        api.endpoint = 'example'
        row = dict(keys=[str(START)], clicks=0, impressions=0, position=0, ctr=0)
        api.request = Mock(return_value=dict(responseAggregationType='byPage', rows=[row]))
        self.assertEqual(api.rows(START, 'date', URL), {str(START): [0, 0, '', '']})
        with self.assertRaises(ValueError):
            api.rows(START, 'query', URL)

    def test_wrong_page(self):
        api = object.__new__(g.SearchConsole)
        api.endpoint = 'example'
        api.request = Mock(return_value=dict(responseAggregationType='byPage',
                                              rows=[dict(keys=[URL+'other'])]))
        with self.assertRaises(ValueError):
            api.rows(START, 'page', URL)

    def test_partial(self):
        self.client.rows.side_effect = None
        self.client.rows.return_value = {str(START): []}
        self.assertFalse(g.collect(self.client, START, self.out, self.urls))
        self.assertFalse(self.out.exists())

    def test_mismatch(self):
        def changed(start, dim, url=None, **options):
            rows = fake_rows(start, dim, url)
            if dim == 'date' and url:
                rows.pop(str(START))
            return rows
        self.client.rows.side_effect = changed
        with self.assertRaisesRegex(RuntimeError, '周合计'):
            g.collect(self.client, START, self.out, self.urls)
        self.assertFalse(self.out.exists())

    @patch.object(g, 'country_name', return_value='美国')
    def test_roundtrip(self, _):
        self.assertTrue(g.collect(self.client, START, self.out, self.urls))
        self.assertEqual(set(f.name for f in self.path.iterdir()), set(g.FILES))
        self.assertTrue(dashboard.gsc_scope_status(self.path, 'linkdolls.com')['available'])
        self.assertEqual(dashboard.parse_webpage(self.path / '网页.csv', 'linkdolls.com')['clicks'], 7)
        self.assertEqual(dashboard.parse_devices(self.path / '设备.csv')[0]['device'], 'mobile')
        self.assertEqual(dashboard.parse_queries(self.path / '查询数.csv')[0]['kw'], 'example')
        self.assertIn('a, b', read_table(self.path / '查询数.csv'))
        self.assertEqual(audit(self.out, self.out, WEEK, self.urls).count('一致 1/1'), 7)
        with self.assertRaises(ValueError):
            g.collect(self.client, START, self.out, self.urls)
        path = self.path / '网页.csv'
        manual = self.out / '网页.csv'
        self.assertEqual(compare(path, manual), '缺表')
        manual.write_text(path.read_text().replace('7,28', '6,28'))
        self.assertEqual(compare(path, manual), '计数')

    @patch.object(g, 'country_name', return_value='美国')
    def test_deltas(self, _):
        import shutil
        g.collect(self.client, START, self.out, self.urls)
        old = self.out.parent / 'reference'
        shutil.copytree(self.out, old)
        day = old / self.path.relative_to(self.out) / '图表.csv'
        day.write_text(day.read_text().replace('03-08,1,4', '03-08,0,2'))
        report = audit(self.out, old, WEEK, self.urls)
        self.assertIn('仅周日计数有差异 1 页', report)
        self.assertIn('周合计差额 · 点击 +1，展示 +2', report)
        self.assertNotIn('a, b', report)

    def test_invalid_week(self):
        with self.assertRaises(ValueError):
            g.week_name(date(2026, 3, 3))
