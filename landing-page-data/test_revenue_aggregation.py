#!/usr/bin/env python3
"""Regression checks for category-page revenue aggregation.

Run with: python3 test_revenue_aggregation.py
"""

import json
from unittest.mock import patch
from aggregate_detail import (
    calculate_revenue_by_category, deduplicate_order_rows, weekly_operations,
    first_landing_bucket, page_paths, quarter_targets,
)


def row(order, day, title, tag, qty, net, source):
    return {
        '订单名称': order,
        '小时': day,
        '产品标题': title,
        '订单标记': tag,
        '订购数量': str(qty),
        '毛销售额': str(net),
        '净销售额': str(net),
        '总销售额': str(net),
        '_source_file': source,
    }


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print(f'✓ {name}')


def check_operations():
    w1, w2 = 'w29_2026-07-13', 'w30_2026-07-20'
    slugs = ['linkdolls.com', 'black-sex-dolls', 'in-stock-usa', 'vajankle-foot-fetish-toys']
    config = {slug: {'owner': 'test'} for slug in slugs}
    config['black-sex-dolls']['targets'] = quarter_targets({
        'q1销售金额': '$1,000.50 ', 'q1订单数': '4', 'q2销售金额': '0', 'q2订单数': '0',
        'q3销售金额': '', 'q3订单数': '', 'q4销售金额': '2500', 'q4订单数': '8',
    })
    paths = {p: slug for slug in slugs for p in page_paths(slug)}
    for tag, slug in [
        ('linkdolls.com', 'linkdolls.com'),
        ('/en-ca', 'linkdolls.com'),
        ('/fr/collections/in-stock-usa-1', 'in-stock-usa'),
        ('/en-fi/collections/vajankle-foot', 'vajankle-foot-fetish-toys'),
        ('/collections/black-sex-dolls-other', '@collection'),
        ('/collections/foo/products/abc', '@pdp'),
        ('/checkouts/private', '@checkout'),
        ('/checkout', '@checkout'),
        ('/fr/1234567890/checkouts/private', '@checkout'),
        ('/orders/private', '@other'),
        ('/blogs/private', '@blog'),
        ('/en-ca/blog/private', '@blog'),
        ('/blogger', '@other'),
        ('/unknow', '@unknown'),
        ('#internal', '@unknown'),
    ]:
        check('exact first landing bucket ' + slug, first_landing_bucket([tag], paths) == slug)

    def sale(order, title, net, tag='', day='2026-07-19'):
        return row('#test' + str(order), day, title, tag, 1 if net > 0 else 0, net, 'sample.csv')

    first = sale(1, 'A1 product', 349.99, '/de/collections/black-sex-dolls/?private=x')
    records = [
        first, dict(first, _source_file='old.csv', 订单标记='internal'),
        sale(1, 'A2 product', 100.01), sale(1, 'B1 product', 100),
        sale(1, 'A2 product', -50, day='2026-07-20'),
        sale(1, 'A1 product', -300, day='2026-07-27'),
        sale(1, 'Shipping Protection', 10), sale(1, '', -10),
        sale(2, 'A1 product', 299), sale(2, 'A1 product', -299),
        sale(3, 'A2 product', 200), sale(3, '', -250),
        sale(4, 'Shipping Protection', 10), sale(5, '', 99),
        sale(6, 'B1 product', 1000, '/products/private', '2026-07-27'),
        sale(7, 'B2 product', 1500, '/products/private', '2026-07-12'),
        sale(8, 'B2 product', 200, '/collections/black-sex-dolls'),
        sale(8, 'B2 product', 200, 'linkdolls.com'),
    ]
    records.extend(sale(n, 'A product', amount, 'linkdolls.com')
                   for n, amount in enumerate([199.99, 200, 500, 1000, 1500, 2000], 10))
    def vendor(title, day):
        if day != '2026-07-19':
            raise AssertionError('Brand assignment must use original sale date')
        return title[0]

    def product(title):
        return title[0].lower(), title[:2] if title[1].isdigit() else '编码待核'

    # Same page, band and product set, different item order, line amounts and
    # titles. No order identifier or per-order rows are needed for filtering.
    combo = [sale(21, 'A1 private', 300, '/blogs/private'),
             sale(21, 'A1 alternate', 80), sale(21, 'B1 private', 150),
             sale(22, 'B1 private', 100, '/blogs/private'),
             sale(22, 'A1 private', 450), sale(23, 'A1 private', 120, '/checkouts/private')]
    views = {w1: [dict(brand='A', type='a', sku='A1', views=20)]}
    with patch('brand_lookup.brand_for_order', side_effect=vendor), \
            patch('brand_lookup.product_key', side_effect=product), \
            patch('brand_lookup.weekly_product_views', return_value=views), \
            patch('brand_lookup.weekly_brand_views', return_value={w1: {'A': 20}}), \
            patch('operations_traffic.weekly_traffic', return_value={}):
        result = weekly_operations(deduplicate_order_rows(records), config, [w2, w1])
        combined = weekly_operations(deduplicate_order_rows(combo), config, [w1])
    pages, brands = result['weeks'][w1], result['brands'][w1]
    check('first landing and whole-order band after later partial refund',
          {'page': 'black-sex-dolls', 'sales': 500, 'orders': 1, 'band': 2} in pages)
    check('conflicting first pages stay unattributed, counted once',
          {'page': '@unknown', 'sales': 200, 'orders': 1, 'band': 1} in pages)
    check('all six price boundaries', [p['band'] for p in pages if p['page'] == 'linkdolls.com'] == list(range(6)))
    check('non-product, zero, overlapping and out-of-window orders excluded',
          sum(p['orders'] for p in pages) == 8 and sum(round(p['sales'] * 100) for p in pages) == 609999)
    check('cross-brand sales split by line, orders deduplicated within brand',
          brands == [{'brand': 'A', 'sales': 5799.99, 'orders': 7}, {'brand': 'B', 'sales': 300, 'orders': 2}])
    check('no orders differs from no GA4 export',
          result['weeks'][w2] == result['brands'][w2] == [] and w2 not in result['views'])
    check('quarter goals keep missing separate from explicit zero',
          result['targets']['black-sex-dolls'] == [
              dict(sales=1000.50, orders=4), dict(sales=0, orders=0),
              dict(sales=None, orders=None), dict(sales=2500, orders=8)])
    check('product views compact, missing week absent',
          result['productViews'] == {w1: [['A', 'a', 'A1', 20]]} and not result['products'][w2])
    check('same combination consolidates, product amounts follow selected items',
          combined['products'][w1] == [
              dict(page='@blog', band=2, orders=2, items=[
                  dict(brand='A', type='a', sku='A1', sales=830),
                  dict(brand='B', type='b', sku='B1', sales=250)]),
              dict(page='@checkout', band=0, orders=1, items=[
                  dict(brand='A', type='a', sku='A1', sales=120)])])
    check('product combination totals reconcile after refunds',
          sum(group['orders'] for group in result['products'][w1]) == 8 and
          sum(round(item['sales'] * 100) for group in result['products'][w1]
              for item in group['items']) == 609999)
    payload = json.dumps([result, combined])
    check('only public aggregates', not any(s in payload for s in
          ('#test', 'private', 'internal', ' product', 'alternate', 'sample.csv', '2026-07-19')))


def main():
    duplicate = row(
        '#1001', '2026-07-14 09:00:00', 'B45 Breast Toy',
        '/collections/boob-job-sex-toys', 1, 699, '2026-08-09.csv'
    )
    later_snapshot = dict(duplicate, _source_file='2026-08-16.csv')
    other_line_same_order = row(
        '#1001', '2026-07-14 09:00:00', 'T71 Torso',
        '/collections/boob-job-sex-toys', 1, 399, '2026-08-16.csv'
    )
    cross_quarter = row(
        '#1002', '2026-04-01 10:00:00', 'B71 Breast Toy',
        '/collections/boob-job-sex-toys', 2, 724, '2026-08-16.csv'
    )
    shipping = row(
        '#1003', '2026-07-15 10:00:00', 'Shipping Protection',
        '/collections/boob-job-sex-toys', 1, 20, '2026-08-16.csv'
    )

    orders = deduplicate_order_rows([
        duplicate, later_snapshot, other_line_same_order, cross_quarter, shipping,
    ])
    q1_q2_q3_q4 = calculate_revenue_by_category(orders, 'boob-job-sex-toys')

    q3 = q1_q2_q3_q4['Q3']
    q2 = q1_q2_q3_q4['Q2']
    check('overlapping snapshots are deduplicated', q3['totalSales'] == 1098)
    check('multiple lines in one order keep one order count', q3['orders'] == 1)
    check('shipping protection is excluded', q3['totalSales'] != 1118)
    check('quarter boundary uses order date', q2['totalSales'] == 724)
    check('quantity is preserved for product table', q2['products'][0]['quantity'] == 2)
    check('weekly revenue uses the date-derived Monday', q3['weeklySales']['w29_2026-07-13'] == 1098)
    check_operations()


if __name__ == '__main__':
    main()
