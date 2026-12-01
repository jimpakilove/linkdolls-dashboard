import hashlib
import json
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from build_cloud_dashboard import (last_complete_week, package_site, PAGES, JSON_FILES, ASSETS,
                                   validate_output, validate_sources, prevent_history_loss, select_inputs)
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
