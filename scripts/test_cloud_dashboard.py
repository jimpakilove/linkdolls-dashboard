import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from build_cloud_dashboard import (last_complete_week, package_site, PAGES, JSON_FILES, ASSETS,
                                   validate_output, validate_sources, prevent_history_loss, select_inputs, input_week)
from report_dates import product_monday, PRODUCT_PREFIX
from drive_snapshot import Drive, allowed, FOLDER


class CloudSafetyTests(unittest.TestCase):
    def test_parallel_inventory_preserves_pagination_and_legacy_weeks(self):
        drive = Drive()
        def folder(id, name):
            return {'id':id, 'name':name, 'mimeType':FOLDER}
        def csv(id):
            return {'id':id, 'name':'页面点击数.csv', 'mimeType':'text/csv', 'md5Checksum':id}
        pages = {
            ('root', None): {'files':[folder('a','full-doll')], 'nextPageToken':'next'},
            ('root', 'next'): {'files':[folder('b','anime-sex-doll')]},
            ('a', None): {'files':[folder('aw','w47_2026-11-16')]},
            ('b', None): {'files':[folder('bw','w12_2026-03-16 (1)')]},
            ('aw', None): {'files':[csv('first')]},
            ('bw', None): {'files':[csv('second')]},
        }
        def get(path, **params):
            return Mock(json=lambda: pages[(params['q'].split("'")[1], params.get('pageToken'))])
        with patch.object(drive, 'get', side_effect=get):
            records = drive.inventory('root', 'landing-page-data/')
        self.assertEqual(records, {
            'landing-page-data/full-doll/w47_2026-11-16/页面点击数.csv':csv('first'),
            'landing-page-data/anime-sex-doll/w12_2026-03-16 (1)/页面点击数.csv':csv('second'),
        })
        pages[('root', 'next')] = {'files':[folder('duplicate','full-doll')]}
        with patch.object(drive, 'get', side_effect=get):
            with self.assertRaisesRegex(RuntimeError, '重复名称'):
                drive.inventory('root', 'landing-page-data/')

    def test_unrelated_nonportable_names_do_not_break_inventory(self):
        drive = Drive()
        valid = {'id':'ok', 'name':'订单明细表导出2026-11-22.csv',
                 'mimeType':'text/csv', 'md5Checksum':'abc'}
        invalid = [{'id':'bad', 'name':name, 'mimeType':'text/csv'}
                   for name in ['../escape.csv', 'old\\export.csv', '.']]
        with patch.object(drive, 'get') as get:
            get.return_value.json.return_value = {'files':invalid+[valid]}
            self.assertEqual(list(drive.inventory('folder-id','orders/')),
                             ['orders/订单明细表导出2026-11-22.csv'])

    def test_separate_folder_access_does_not_list_parent(self):
        drive = Drive()
        folders = {'config': 'config-id', 'orders': 'orders-id', 'landing-page-data': 'pages-id'}
        with patch.object(drive, 'inventory', return_value={}) as inventory:
            drive.snapshot(folders)
            self.assertEqual(inventory.call_args_list, [
                unittest.mock.call('config-id', 'config/'),
                unittest.mock.call('pages-id', 'landing-page-data/'),
                unittest.mock.call('orders-id', 'orders/'),
            ])

    def test_invalid_folder_mapping_is_rejected_before_requests(self):
        for folders in [{}, [], {'orders':'one'},
                        {'config':'one','orders':'one','landing-page-data':'one'},
                        {'config':'one','orders':'two','landing-page-data':'../three'}]:
            with self.assertRaises(ValueError):
                Drive().snapshot(folders)

    def test_schedule_week_boundary(self):
        self.assertEqual(last_complete_week(date(2026, 11, 24)), date(2026, 11, 16))
        self.assertEqual(last_complete_week(date(2026, 11, 23)), date(2026, 11, 16))
        self.assertEqual(last_complete_week(date(2026, 11, 22)), date(2026, 11, 9))

    def test_rollover_dates_and_legacy_names(self):
        self.assertEqual(last_complete_week(date(2027, 1, 3)), date(2026, 12, 21))
        self.assertEqual(last_complete_week(date(2027, 1, 4)), date(2026, 12, 28))
        self.assertEqual(last_complete_week(date(2027, 1, 11)), date(2027, 1, 4))
        self.assertEqual(last_complete_week(date(2028, 1, 3)), date(2027, 12, 27))
        self.assertTrue(allowed('config/target-2027.csv'))
        self.assertFalse(allowed('config/target-2027.csv.bak'))
        self.assertFalse(allowed('config/target-2028.csv'))
        for i in range(104):
            monday = date(2026, 1, 5) + timedelta(weeks=i)
            for fmt in ('%m%d', '%Y%m%d', '%Y-%m-%d'):
                name = PRODUCT_PREFIX + monday.strftime(fmt) + '.csv'
                self.assertEqual(input_week('landing-page-data/pageviews/' + name), monday)
            folder = f'w{monday.isocalendar().week:02d}_{monday}'
            rel = f'landing-page-data/all/{folder}/网页.csv'
            self.assertTrue(allowed(rel))
            self.assertEqual(input_week(rel), monday)
        for name in ('w01_2027-01-01', 'w02_2027-01-04'):
            with self.assertRaisesRegex(ValueError, '周目录'):
                input_week('landing-page-data/all/' + name + '/网页.csv')
        for suffix in ('0101', '0230', '20270103', '2028-01-03', '2027-99-99'):
            with self.assertRaises(ValueError):
                product_monday(PRODUCT_PREFIX + suffix + '.csv')
        self.assertIsNone(product_monday('按登陆页面2027-01-04.csv'))

    @patch('build_cloud_dashboard.last_complete_week', return_value=date(2027, 1, 4))
    def test_2027_exports_and_order_cutoff(self, _):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            policy = {'required_categories': ['all']}
            monday = date(2027, 1, 4)
            pageviews = root / 'landing-page-data/pageviews'
            for folder in [root / 'config', root / 'orders', pageviews]:
                folder.mkdir(parents=True)
            (root / 'config/target-2026.csv').write_text('着陆页,负责人\n/collections/all,test\n')
            order = '订单名称,天,产品标题,净销售额,订单标记\n#123,2027-01-05,test,10,/collections/all\n'
            (root / 'orders/订单明细表2027-01-03.csv').write_text(order)
            with self.assertRaisesRegex(ValueError, '2027-01-10'):
                validate_sources(root, monday, policy)
            (root / 'orders/订单明细表2027-01-10.csv').write_text(order)
            (root / 'orders/订单明细表2026-12-27.csv').write_text(order)
            csv = '# 20270104-20270110\n商品名称,查看过的商品数,加入购物车的商品数,结账的商品数\nTest,30,5,1\n'
            current = pageviews / (PRODUCT_PREFIX + '2027-01-04.csv')
            current.write_text(csv)
            warnings = []
            self.assertEqual(validate_sources(root, monday, policy, warnings), 'w01_2027-01-04')
            self.assertFalse(any('pageviews/' + PRODUCT_PREFIX in msg for msg in warnings))
            self.assertNotIn(current, select_inputs(root, date(2026, 12, 28), []))
            self.assertIn(current, select_inputs(root, monday, []))
            with self.assertRaisesRegex(ValueError, '已经结束'):
                validate_sources(root, date(2027, 1, 11), policy)
            current.write_text(csv.replace('20270104', '20260104'))
            with self.assertRaisesRegex(ValueError, '导出日期'):
                validate_sources(root, monday, policy)
            (pageviews / (PRODUCT_PREFIX + '0104.csv')).write_text(csv)
            with self.assertRaisesRegex(ValueError, '公共商品表重复'):
                validate_sources(root, monday, policy)

    def test_only_source_csv_is_downloaded(self):
        for path in ['config/target-2026.csv', 'orders/订单明细表导出2026-11-22.csv',
                     'landing-page-data/full-doll/w47_2026-11-16/页面点击数.csv',
                     'landing-page-data/celebrity-sex-dolls/w12_2026-03-16 (1)/页面点击数.csv']:
            self.assertTrue(allowed(path), path)
        for path in ['.git/config', 'config/credentials.json', 'landing-page-data/update_pdp.py',
                     'landing-page-data/full-doll/w47_2026-11-16/../../hack.csv',
                     'email-migration/orders.csv', 'landing-page-data/.secrets/data.csv']:
            self.assertFalse(allowed(path), path)

    def test_missing_inputs_list_exact_files(self):
        with tempfile.TemporaryDirectory() as directory:
            warnings = []
            with self.assertRaises(ValueError) as result:
                validate_sources(Path(directory), date(2026, 11, 16), {'required_categories':['full-doll']}, warnings)
            self.assertIn('full-doll/w47_2026-11-16/页面点击数.csv', '\n'.join(warnings))
            self.assertIn('页面浏览数2026-11-16.csv', '\n'.join(warnings))
            self.assertIn('orders/', str(result.exception))

    def test_partial_week_can_publish_but_corrupt_file_cannot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'config').mkdir()
            (root / 'config/target-2026.csv').write_text('着陆页,负责人\n/collections/full-doll,test\n')
            (root / 'orders').mkdir()
            (root / 'orders/订单明细表2026-11-22.csv').write_text('订单名称,天,产品标题,净销售额,订单标记\none,2026-11-20,test,0,/collections/full-doll\n')
            policy = {'required_categories':['full-doll']}
            warnings = []
            self.assertEqual(validate_sources(root, date(2026, 11, 16), policy, warnings), 'w47_2026-11-16')
            self.assertEqual(len(warnings), 8)  # five page exports plus three global exports
            folder = root / 'landing-page-data/full-doll/w47_2026-11-16'
            folder.mkdir(parents=True)
            click = folder / '页面点击数.csv'
            click.write_text('wrong,fields\n1,2\n')
            with self.assertRaisesRegex(ValueError, '缺少字段'):
                validate_sources(root, date(2026, 11, 16), policy, [])
            click.write_text('# 20261109-20261115\nClick_URL,事件数\nhttps://example.com,1\n')
            with self.assertRaisesRegex(ValueError, '导出日期'):
                validate_sources(root, date(2026, 11, 16), policy, [])

    def test_partial_output_keeps_missing_and_zero_distinct(self):
        target = 'w47_2026-11-16'
        record = {'ga4':{'available':False}, 'landingPage':{'available':True, 'sessions':0},
                  'cartStatus':{'available':False, 'source':''}}
        warnings = []
        validate_output({'stats':{'weeks':[target]}, 'data':{'full-doll':{target:record}}},
                        target, {'required_categories':['full-doll'], 'baseline_weeks':[]}, warnings)
        self.assertEqual(len(warnings), 1)
        record['cartStatus']['source'] = 'full-doll/w47/export.csv'
        with self.assertRaisesRegex(ValueError, '加购表未能解析'):
            validate_output({'stats':{'weeks':[target]}, 'data':{'full-doll':{target:record}}},
                            target, {'required_categories':['full-doll'], 'baseline_weeks':[]}, [])

    def test_future_inputs_are_excluded_without_changing_source_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = 'landing-page-data/full-doll/w48_2026-11-23/页面点击数.csv'
            future = ['landing-page-data/full-doll/w49_2026-11-30/页面点击数.csv',
                      'landing-page-data/full-doll/w49_2026-11-30/网页.csv',
                      'landing-page-data/pageviews/电子商务购买_商品名称1130.csv',
                      'landing-page-data/pageviews/页面浏览数2026-11-30.csv']
            for name in [current, *future]:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('test')
            warnings = []
            self.assertEqual(select_inputs(root, date(2026, 11, 23), warnings), [root / current])
            self.assertEqual(len(warnings), 3)  # two files in the same future folder share a notice
            self.assertTrue(all((root / name).read_text() == 'test' for name in future))

    def test_missing_history_and_page_fail_closed(self):
        with self.assertRaises(ValueError) as result:
            validate_output({'stats':{'weeks':['w47_2026-11-16']}, 'data':{}},
                            'w47_2026-11-16', {'required_categories':['full-doll'],
                                             'baseline_weeks':['w46_2026-11-09']})
        self.assertIn('缺少历史周', str(result.exception))
        self.assertIn('full-doll', str(result.exception))

    def test_one_page_cannot_lose_history_while_other_pages_keep_it(self):
        with self.assertRaisesRegex(ValueError, 'full-doll 丢失历史周'):
            prevent_history_loss({'data': {'full-doll': {'w47': {}}, 'other': {'w46': {}, 'w47': {}}}},
                                 {'full-doll': ['w46', 'w47']})

    def test_package_never_contains_raw_orders_or_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / 'work/landing-page-data'
            base.mkdir(parents=True)
            for name in (*PAGES, *JSON_FILES, *ASSETS):
                (base / name).write_text('<body></body>' if name.endswith('.html') else '{}')
            (base / 'customer.csv').write_text('private')
            (root / 'work/credentials.json').write_text('private')
            output = root / 'site'
            package_site(root / 'work', output, {'data_through':'2026-11-22', 'built_at':'2026-11-24',
                         'week':'w47_2026-11-16', 'warnings':['full-doll/页面点击数.csv', '<script>bad</script>']})
            names = {p.name for p in output.rglob('*') if p.is_file()}
            self.assertEqual(names, set(PAGES + JSON_FILES + ASSETS) | {'index.html','.nojekyll','update-status.json'})
            for name in PAGES:
                page = (output / 'landing-page-data' / name).read_text()
                self.assertIn('2 项待补齐', page)
                self.assertIn('full-doll/页面点击数.csv', page)
                self.assertNotIn('<script>bad</script>', page)
            with self.assertRaises(ValueError):
                package_site(root / 'work', output, {})

    def test_changed_snapshot_is_not_accepted(self):
        content = b'csv'
        item = {'id':'test', 'size':'3', 'md5Checksum':hashlib.md5(content).hexdigest(),
                'modifiedTime':'2026-01-01T00:00:00Z'}
        drive = Drive()
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(drive, 'inventory', side_effect=[{'config/target-2026.csv':item}, {}]), \
                 patch.object(drive, 'get') as get:
                get.return_value.content = content
                with self.assertRaisesRegex(RuntimeError, '发生变化'):
                    drive.download('folder', Path(directory) / 'snapshot')

    def test_checksum_mismatch_stops_download(self):
        item = {'id':'test', 'size':'3', 'md5Checksum':'invalid', 'modifiedTime':'2026-01-01T00:00:00Z'}
        drive = Drive()
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(drive, 'inventory', return_value={'config/target-2026.csv':item}), \
                 patch.object(drive, 'get') as get:
                get.return_value.content = b'csv'
                with self.assertRaisesRegex(RuntimeError, '不完整'):
                    drive.download('folder', Path(directory) / 'snapshot')


if __name__ == '__main__':
    unittest.main()
