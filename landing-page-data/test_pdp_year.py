"""Offline regressions for product exports and year-spanning orders."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aggregate_detail as detail
import update_pdp as pdp


class ProductYearTests(unittest.TestCase):
    def test_export_names_and_years(self):
        with TemporaryDirectory() as folder, patch.object(pdp, 'PAGEVIEWS_DIR', folder):
            def export(suffix):
                (Path(folder) / f'电子商务购买_商品名称{suffix}.csv').touch()

            export('20270308')
            export('0104')
            export('0302')
            export('2026-12-28')
            weeks, end = pdp.detect_weeks()
            self.assertEqual(weeks, [
                ('2026-W10', '0302', '2026-03-02'),
                ('2026-W53', '2026-12-28', '2026-12-28'),
                ('2027-W01', '0104', '2027-01-04'),
                ('2027-W10', '20270308', '2027-03-08'),
            ])
            self.assertEqual(end, '2027-03-15')
            export('20270104')
            with self.assertRaisesRegex(ValueError, '重复'):
                pdp.detect_weeks()

    def test_gap_and_boundaries(self):
        starts = ['2026-12-28', '2027-01-04', '2027-01-18']
        for day, expected in [('2026-12-27', -1), ('2027/1/3', 0), ('2027-01-04 01:00', 1),
                              ('2027-01-11', -1), ('2027-01-24', 2), ('2027-01-25', -1)]:
            self.assertEqual(pdp.date_to_week(day, starts, '2027-01-25'), expected, day)

    def test_overlapping_order_snapshots(self):
        starts = ['2026-12-28', '2027-01-04']
        with TemporaryDirectory() as folder, patch.object(detail, 'BASE_PATH', Path(folder) / 'landing-page-data'), \
                patch.multiple(pdp, WEEKS=[None, None], WEEK_STARTS=starts, WEEK_END='2027-01-11'):
            orders = Path(folder) / 'orders'
            orders.mkdir()
            (orders / '订单明细表2027-01-03.csv').write_text(
                '订单名称,天,产品标题,净销售额\nA,2026-12-31,A354,50\nB,2027-01-03,A354,70\n',
                encoding='utf-8')
            (orders / '订单明细表2027-01-10.csv').write_text(
                'Order name,Day,Product title,Net sales\nB,2027-01-03,A354,70\nC,2027-01-04,A354,90\n',
                encoding='utf-8')
            rows = detail.load_orders_all()
            products = {'a354': {}}
            pdp.step3_match_orders(products, {'a354'}, rows=rows)
            by_category = pdp.step3b_category_revenue(None, rows=rows)
            self.assertEqual(products['a354']['weeklyRevenue'], [120, 90])
            self.assertEqual(by_category['a']['weeklyRevenue'], [120, 90])
            self.assertEqual(by_category['a']['weeklyOrders'], [2, 1])


if __name__ == '__main__':
    unittest.main()
