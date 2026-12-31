"""Exercise the full collection and operations ETL with isolated year-boundary CSVs."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aggregate_detail as detail


class YearDetailTest(unittest.TestCase):
    weeks = ['w02_2026-01-05', 'w53_2026-12-28', 'w01_2027-01-04', 'w02_2027-01-11']

    def test_week_mapping(self):
        self.assertEqual(detail.build_week_mapping(['w52_2027-12-27']),
                         {'W52': ('2027-12-27', '2028-01-02')})
        for name in ('w01_2027-01-01', 'w02_2027-01-04'):
            with self.assertRaises(ValueError):
                detail.build_week_mapping([name])

    def build(self, with_targets=False, last=3):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / 'landing-page-data'
            config = root / 'config'
            config.mkdir()
            fields = '着陆页,负责人,q1流量目标,q1销售金额,q1订单数\n'
            (config / 'target-2026.csv').write_text(
                fields + '/collections/all,team,900,600,3\n', encoding='utf-8')
            if with_targets:
                (config / 'target-2027.csv').write_text(
                    fields + '/collections/all,new,1200,700.50,0\n', encoding='utf-8')
            for pos, week in enumerate(self.weeks):
                folder = base / 'all' / week
                folder.mkdir(parents=True)
                if pos <= last:
                    (folder / '网页.csv').write_text(
                        f'排名靠前的网页,点击次数\nhttps://linkdolls.com/collections/all,{pos+1}\n',
                        encoding='utf-8')
            orders = root / 'orders'
            orders.mkdir()
            (orders / '订单明细表导出2027-01-17.csv').write_text(
                '订单名称,天,产品标题,订单标记,净销售额\n'
                '1,2026-01-05,A1 sample,/collections/all,100\n'
                '2,2026-12-31,A2 sample,/collections/all,200\n'
                '2,2027/1/1,A3 sample,/collections/all,30\n'
                '3,2027-01-03,A4 sample,/collections/all,40\n'
                '4,2027-01-11,A5 sample,/collections/all,50\n'
                '5,2027-01-18,A6 sample,/collections/all,999\n', encoding='utf-8')
            env = {'DASHBOARD_TARGET_WEEK': self.weeks[last], 'DASHBOARD_PLACEHOLDERS': '{}'}
            with patch.object(detail, 'BASE_PATH', base), patch.dict(os.environ, env), \
                    patch('brand_lookup.PAGEVIEWS', base / 'pageviews'), \
                    redirect_stdout(StringIO()):
                detail.main()
            return [json.loads((base / f'{name}.json').read_text(encoding='utf-8'))
                    for name in ['dashboard_detail', 'operations_data', 'category_revenue']]

    def test_cross_year_week(self):
        data, _, _ = self.build(last=1)
        self.assertEqual(data['stats']['weeks'], self.weeks[:2])
        self.assertEqual(data['data']['all'][self.weeks[1]]['weeklyOrders'], 2)
        revenue = data['revenueByYear']
        self.assertEqual(revenue['2026']['all']['Q4']['totalSales'], 200)
        jan = revenue['2027']['all']['Q1']
        self.assertEqual(jan['totalSales'], 70)
        self.assertEqual(jan['monthlySales']['01'], 70)
        self.assertEqual(jan['weeklySales'], {self.weeks[1]: 70})

    def test_repeated_week_number_and_no_new_goals(self):
        data, ops, prefixes = self.build()
        self.assertEqual(data['stats']['weeks'], self.weeks)
        self.assertEqual(list(ops['weeks']), self.weeks)
        self.assertEqual(list(ops['traffic']), self.weeks)
        records = data['data']['all']
        self.assertEqual([r['gsc']['clicks'] for r in records.values()], [1, 2, 3, 4])
        self.assertEqual(records[self.weeks[2]]['weeklyOrders'], 0)
        self.assertEqual(records[self.weeks[0]]['revenue']['Q1']['totalSales'], 100)
        self.assertEqual(records[self.weeks[-1]]['revenue']['Q1']['totalSales'], 120)
        self.assertEqual(data['config']['all']['owner'], 'team')
        self.assertIsNone(records[self.weeks[-1]]['config']['q1_revenue_goal'])
        self.assertIsNone(ops['targetsByYear']['2027']['all'][0]['sales'])
        self.assertEqual(ops['targets']['all'][0]['sales'], 600)
        self.assertEqual(prefixes['weeks'], ['2026-W02', '2026-W53', '2027-W01', '2027-W02'])
        self.assertEqual(prefixes['categories'][0]['weeklyRevenue'], [100, 270, 0, 50])

    def test_new_targets_are_separate(self):
        data, ops, _ = self.build(with_targets=True)
        self.assertEqual(data['configByYear']['2026']['all']['q1_traffic_goal'], 900)
        self.assertEqual(data['configByYear']['2027']['all']['q1_traffic_goal'], 1200)
        self.assertEqual(ops['targetsByYear']['2027']['all'][0], {'sales': 700.5, 'orders': 0})
        self.assertEqual(ops['owners']['all'], 'new')


if __name__ == '__main__':
    unittest.main()
