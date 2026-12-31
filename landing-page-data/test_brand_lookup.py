"""Regression tests independent of private order, catalog and GA4 files."""
from pathlib import Path
from datetime import date
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import brand_lookup as brands


WEEK = 'w51_2026-12-14'
HEADER = '商品名称,查看过的商品数,活跃用户\n'


class BrandLookupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        patcher = patch.object(brands, 'PAGEVIEWS', folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.file = folder / '电子商务购买_商品名称1214.csv'

    def write(self, content):
        self.file.write_text(content, encoding='utf-8-sig')
        return brands.weekly_brand_views([WEEK])

    def test_catalog_unique_ambiguous_and_new(self):
        self.assertEqual(brands.brand_for_title(' a499 - changed name '), 'Erovenus')
        self.assertEqual(brands.brand_for_title('F520 ambiguous'), '品牌待核')
        self.assertEqual(brands.brand_for_title('ZZ9999999 new'), '品牌待核')
        self.assertEqual(brands.brand_for_title(''), '品牌待核')

    def test_verified_title_precedes_code_and_normalizes_punctuation(self):
        index = {brands._digest('title', 'q123sample'): 'Historical',
                 brands._digest('sku', 'q123'): 'Current'}
        brands.brand_for_title.cache_clear()
        self.addCleanup(brands.brand_for_title.cache_clear)
        with patch.object(brands, '_index', return_value=index):
            self.assertEqual(brands.brand_for_title('Q123 | ＳＡＭＰＬＥ'), 'Historical')
            self.assertEqual(brands.brand_for_title('q123 other'), 'Current')

    def test_sale_uses_historical_brand_only_for_matching_day_and_item(self):
        index = {brands._digest('title', 'q123test'): 'Today',
                 brands._digest('sale', '2026-03-24|q123test'): 'At purchase'}
        brands.brand_for_title.cache_clear()
        self.addCleanup(brands.brand_for_title.cache_clear)
        with patch.object(brands, '_index', return_value=index):
            self.assertEqual(brands.brand_for_order('Q123-test', date(2026, 3, 24)), 'At purchase')
            self.assertEqual(brands.brand_for_order('Q123-test', '2026-03-25'), 'Today')
            self.assertEqual(brands.brand_for_order('Q123-other', '2026-03-24'), '品牌待核')
            self.assertEqual(brands.brand_for_title('Q123-test'), 'Today')

    def test_brand_views_across_years(self):
        week = 'w01_2027-01-04'
        self.file.write_text(HEADER + 'A499,30,1\n', encoding='utf-8-sig')
        other = self.file.with_name('电子商务购买_商品名称2027-01-04.csv')
        other.write_text(HEADER + 'A499,50,1\n', encoding='utf-8-sig')
        views = brands.weekly_brand_views([week, WEEK])
        self.assertEqual(list(views), [WEEK, week])
        self.assertEqual(views[week]['Erovenus'], 50)
        self.assertEqual(views[WEEK]['Erovenus'], 30)

    def test_all_rows_multiple_titles_and_fees(self):
        rows = ''.join(f'A499 item {i},2,99\n' for i in range(300))
        rows += '"A664 item, variant",7,98\nUnknown,4,89\nShipping Protection,8,90\n'
        self.assertEqual(self.write(HEADER + rows), {WEEK: {
            'Erovenus': 600, 'Judy Rona': 7, '品牌待核': 4,
        }})
        self.assertEqual(list(brands.weekly_brand_views(
            ['w50_2026-12-07', WEEK, WEEK, 'w51_2026-12-15'])), [WEEK])

    def test_product_keys_keep_variants_and_mask_uncertain_codes(self):
        for title, expected in [
            (' a599k - variant', ('a', 'A599K')),
            ('T507V', ('t', 'T507V')),
            ('F2319a model', ('f', 'F2319A')),
            ('F5312-T155cm product', ('f', 'F5312')),
            ('A599 / T665', ('a', '编码待核')),
            ('F520 shared code', ('f', '编码待核')),
            ('Item with no code', ('other', '编码待核')),
        ]:
            with self.subTest(title=title):
                self.assertEqual(brands.product_key(title), expected)

    def test_all_product_views_reconcile_and_never_include_titles(self):
        rows = ('A599 standard,5,100\nA599 second link,8,80\na599k variant,3,20\n'
                'F520 ambiguous,7,99\nNo code,4,100\nShipping Protection,55,8\n')
        by_brand = self.write(HEADER + rows)
        detail = brands.weekly_product_views(['w50_2026-12-07', WEEK])
        self.assertEqual(list(detail), [WEEK])
        self.assertCountEqual(detail[WEEK], [
            dict(brand='Climax Doll', type='a', sku='A599', views=13),
            dict(brand='Climax Doll', type='a', sku='A599K', views=3),
            dict(brand='品牌待核', type='f', sku='编码待核', views=7),
            dict(brand='品牌待核', type='other', sku='编码待核', views=4),
        ])
        for name, views in by_brand[WEEK].items():
            self.assertEqual(sum(row['views'] for row in detail[WEEK] if row['brand'] == name), views)

    def test_missing_or_bad_metric_is_not_zero(self):
        self.assertEqual(brands.weekly_brand_views([WEEK]), {})
        for data in ['', HEADER, '商品名称,活跃用户\nA499,1\n',
                     HEADER + 'A499,1,1\nA664,,1\n', HEADER + 'A499,-1,1\n',
                     HEADER + ',100,3\n', HEADER + 'A499,NaN,3\n']:
            with self.subTest(content=data):
                self.assertEqual(self.write(data), {})
                self.assertEqual(brands.weekly_product_views([WEEK]), {})
        self.assertEqual(self.write(HEADER + 'A499,0,1\n'), {WEEK: {}})
        self.assertEqual(brands.weekly_product_views([WEEK]), {WEEK: []})

    def test_reject_mislabeled_or_segmented_exports(self):
        data = ('# 媒体资源：linkdolls-new - GA4\n# 所有用户\n'
                '# 开始日期：20261214\n# 结束日期：20261220\n'
                + HEADER + 'A499,7,8\n')
        self.assertEqual(self.write(data), {WEEK: {'Erovenus': 7}})
        self.assertEqual(self.write(data.replace('20261220', '20261219')), {})
        self.assertEqual(self.write(data.replace('所有用户', '新用户')), {})
        self.assertEqual(self.write(data.replace('linkdolls-new', 'other')), {})


if __name__ == '__main__':
    unittest.main()
