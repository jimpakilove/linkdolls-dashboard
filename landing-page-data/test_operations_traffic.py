"""Run from landing-page-data with python3 -B -m unittest test_operations_traffic."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import operations_traffic as ops


WEEK = 'w51_2026-12-14'
CONFIG = {name: {} for name in ('linkdolls.com', 'full-doll', 'in-stock-usa', 'sex-doll-videos')}
HEADER = ('登陆页面类型,登陆页面路径,访问,有商品添加到购物车的访问,到达结账页面的访问,'
          '完成结账的访问,到达并完成结账的访问,Sessions (20261214)\n')


class OperationsTrafficTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        patcher = patch.object(ops.source, 'BASE_PATH', root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = root / 'pageviews' / '按登陆页面-2026-12-14.csv'
        self.path.parent.mkdir()

    def read(self, csv_text):
        self.path.write_text(csv_text, encoding='utf-8-sig')
        return ops.weekly_traffic([WEEK], CONFIG)[WEEK]

    def test_distinct_session_counts_and_site_scope(self):
        data = self.read(HEADER +
                         'Homepage,/,1434,28,445,5,3,1434\n'
                         'Collection,/collections/full-doll,1091,33,23,1,1,1091\n'
                         'Product,/products/example,14,6,3,2,2,14\n'
                         'Checkout,/checkouts/private-path,10,0,10,1,1,10\n'
                         ',,1,0,0,0,0,1\n'
                         '总计,,2550,67,481,9,7,2550\n')
        self.assertEqual(data['@site'], dict(sessions=2550, addToCart=67, checkout=481,
                                             purchase=9, reachedAndCompleted=7))
        self.assertEqual(data['linkdolls.com']['sessions'], 1434)
        self.assertEqual(data['linkdolls.com']['reachedAndCompleted'], 3)
        self.assertEqual(data['full-doll']['purchase'], 1)
        self.assertEqual(set(data), {'@site', *CONFIG})
        self.assertNotIn('private-path', str(data))

    def test_aliases_and_duplicate_groups(self):
        data = self.read('Landing page type,Landing page path,Sessions,Sessions with cart additions\n'
                         'Collection,/collections/in-stock-usa,4,0\n'
                         'Collection,/collections/in-stock-usa,4,0\n'
                         'Collection,/collections/in-stock-usa-1,9,0\n'
                         'Page,/pages/sex-doll-videos,3,0\n'
                         'Collection,/collections/sex-doll-videos,6,1\n'
                         'Collection,/collections/full-doll-extra,33,1\n'
                         'Collection,/collections/full-doll ,4,0\n'
                         'Homepage,/en-ca,3,1\n'
                         ',/en-ca,8,1\n')
        self.assertEqual(data['@site']['sessions'], 70)
        self.assertEqual(data['in-stock-usa']['sessions'], 13)
        self.assertEqual(data['in-stock-usa']['addToCart'], 0)
        self.assertEqual(data['sex-doll-videos']['sessions'], 9)
        self.assertIsNone(data['full-doll']['sessions'])
        self.assertIsNone(data['linkdolls.com']['sessions'])
        self.assertIsNone(data['@site']['checkout'])

    def test_exact_dated_counts_take_priority_over_repeated_main_period(self):
        for week, visits, reached in [('w32_2026-08-03', 303, 1), ('w33_2026-08-10', 309, 0)]:
            with self.subTest(week=week):
                day = week[4:].replace('-', '')
                target = self.path.with_name(f'按登陆页面-{week[4:]}.csv')
                target.write_text(
                    '登陆页面路径,访问,有商品添加到购物车的访问,到达结账页面的访问,完成结账的访问,到达并完成结账的访问,'
                    f'Sessions ({day}),Sessions with cart additions ({day}),'
                    f'Sessions that reached checkout ({day}),Sessions that completed checkout ({day}),'
                    f'Sessions that reached and completed checkout ({day}),Sessions ({day}) \n'
                    f'/collections/black-sex-dolls,436,5,1,1,1,{visits},1,{reached},0,0,33\n',
                    encoding='utf-8')
                result = ops.weekly_traffic([week], {'black-sex-dolls': {}})[week]
                expected = dict(sessions=visits, addToCart=1, checkout=reached,
                                purchase=0, reachedAndCompleted=0)
                self.assertEqual(result['black-sex-dolls'], expected)
                self.assertEqual(result['@site'], expected)

    def test_other_dates_and_percent_changes_are_ignored(self):
        data = self.read('Landing page path,Sessions,Sessions (previous_week),'
                         'Sessions (20261207),Sessions (20261214) \n/,20,18,16,25\n')
        self.assertEqual(data['@site']['sessions'], 20)
        data = self.read('Landing page path,Sessions,Sessions (20261214)\n/,20,\n')
        self.assertIsNone(data['@site']['sessions'])

    def test_missing_or_conflicting_field_does_not_turn_into_zero(self):
        data = self.read(HEADER +
                         'Homepage,/,10,1,3,2,1,10\n'
                         'Homepage,/,10,1,3,1,1,10\n'
                         'Collection,/collections/full-doll,4,,-1,0,bad,4\n')
        self.assertEqual(data['@site']['sessions'], 14)
        self.assertIsNone(data['@site']['addToCart'])
        self.assertIsNone(data['@site']['checkout'])
        self.assertIsNone(data['@site']['purchase'])
        self.assertIsNone(data['@site']['reachedAndCompleted'])
        self.assertEqual(data['full-doll']['purchase'], 0)
        self.assertEqual(data['linkdolls.com']['checkout'], 3)

    def test_week_without_one_valid_export(self):
        missing = ops.weekly_traffic([WEEK], CONFIG)[WEEK]
        self.assertTrue(all(n is None for counts in missing.values() for n in counts.values()))
        self.assertEqual(self.read('访问\n12\n'), missing)
        self.assertEqual(self.read('登陆页面路径,访问\n/,12\n"unfinished,7'), missing)
        self.path.with_name('按登陆副本2026-12-14.csv').write_text(HEADER, encoding='utf-8')
        self.assertEqual(self.read('登陆页面路径,访问\n/,12\n'), missing)


if __name__ == '__main__':
    unittest.main()
