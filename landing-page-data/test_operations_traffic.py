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
        self.assertEqual(set(data), {'@site', *CONFIG, '@pdp', '@collection', '@blog',
                                    '@checkout', '@other', '@unknown'})
        self.assertEqual(data['@pdp']['sessions'], 14)
        self.assertEqual(data['@checkout']['checkout'], 10)
        self.assertEqual(data['@other']['checkout'], 0)
        self.assertEqual(data['@unknown']['sessions'], 1)
        self.assertEqual(data['@blog']['sessions'], 0)
        for field in ops.FIELDS:
            self.assertEqual(sum(row[field] or 0 for name, row in data.items() if name != '@site'),
                             data['@site'][field])
        self.assertNotIn('private-path', str(data))

    def test_checkout_landing_is_not_checkout_behavior(self):
        data = self.read(HEADER +
                         'Checkout,/orders/private,4,0,2,1,1,4\n'
                         ',/fr/checkout?currency=EUR,3,0,3,1,1,3\n'
                         ',/12345/checkouts/test,6,1,4,1,1,6\n'
                         'Cart,/cart,7,1,5,2,2,7\n'
                         'Product,/products/checkout,8,1,4,1,1,8\n'
                         ',/orders/private,2,0,0,0,0,2\n')
        self.assertEqual(data['@checkout'], dict(sessions=13, addToCart=1, checkout=9,
                                                 purchase=3, reachedAndCompleted=3))
        self.assertEqual(data['@other']['sessions'], 9)
        self.assertEqual(data['@other']['checkout'], 5)
        self.assertEqual(data['@pdp']['sessions'], 8)
        self.assertEqual(data['@site']['sessions'], 30)
        self.assertEqual(data['@site']['checkout'], 18)
        self.assertNotIn('private', str(data))

    def test_unconfigured_types_and_localized_path_fallback(self):
        data = self.read(HEADER +
                         'Collection,/collections/in-stock-usa-1,10,1,1,1,1,10\n'
                         'Product,,5,2,1,1,1,5\n'
                         ',/de/collections/hats/products/a,9,2,4,3,2,9\n'
                         'List of Collections,/collections,6,1,0,0,0,6\n'
                         ',/en-ca/collections/full-doll,8,0,1,1,0,8\n'
                         'Blog Index,/blogs/news,7,3,0,0,0,7\n'
                         'Blog Article,/blogs/news/collections,11,5,3,2,1,11\n'
                         ',/fr/blogs/article,2,0,0,0,0,2\n'
                         'Custom Page,/pages/blog,6,1,0,0,0,6\n'
                         ',/pages/a?path=/products/b,3,0,0,0,0,3\n'
                         ',/unknown,4,1,0,0,0,4\n'
                         ',,1,0,0,0,0,1\n')
        self.assertEqual(data['in-stock-usa']['sessions'], 10)
        self.assertIsNone(data['full-doll']['sessions'])
        self.assertEqual(data['@pdp']['sessions'], 14)
        self.assertEqual(data['@collection']['sessions'], 14)
        self.assertEqual(data['@blog']['sessions'], 20)
        self.assertEqual(data['@other']['sessions'], 9)
        self.assertEqual(data['@unknown']['sessions'], 5)
        self.assertEqual(data['@site']['sessions'], 72)
        for field in ops.FIELDS:
            self.assertEqual(sum(row[field] or 0 for name, row in data.items() if name != '@site'),
                             data['@site'][field])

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
        self.assertEqual(data['@collection']['sessions'], 37)
        self.assertEqual(data['@other']['sessions'], 11)
        self.assertEqual(data['@unknown']['sessions'], 0)
        self.assertIsNone(data['@unknown']['checkout'])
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
