'use strict';
// Run after aggregate_detail.py. First reconcile the current build without
// assuming any particular week's totals, then exercise edge cases in isolation.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ops = require('./operations.js');
const db = JSON.parse(fs.readFileSync(path.join(__dirname, 'operations_data.json'), 'utf8'));
const cents = n => Math.round(n * 100);
const sum = (rows, get) => rows.reduce((total, row) => total + get(row), 0);
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-8, a + ' != ' + b);
const shape = (r, keys) => assert.deepEqual(Object.keys(r).sort(), keys.split(' ').sort());
const sameKeys = (a, b) => assert.deepEqual(Object.keys(a).sort(), Object.keys(b).sort());
const count = n => Number.isInteger(n) && n >= 0;
const safeSku = key => key === '编码待核' || /^[A-Z]{1,3}\d+[ABKSV]?$/.test(key);
const allowedPage = key => Object.hasOwn(db.owners, key)
  || ['@blog', '@checkout', '@unknown', '@other', '@collection', '@pdp'].includes(key);

shape(db, 'weeks products brands owners targets targetsByYear traffic bands views productViews');
assert.deepEqual(db.targetsByYear['2026'], db.targets);
sameKeys(db.owners, db.targets);
sameKeys(db.views, db.productViews);
for (const field of ['products', 'brands', 'traffic']) sameKeys(db.weeks, db[field]);
for (const targets of Object.values(db.targetsByYear).flatMap(year => Object.values(year))) {
  assert.equal(targets.length, 4);
  for (const t of targets) {
    shape(t, 'orders sales');
    assert.ok(t.sales === null || Number.isFinite(t.sales));
    assert.ok(t.orders === null || count(t.orders));
  }
}
const ws = Object.keys(db.weeks).sort((a, b) => ops.iso(a).localeCompare(ops.iso(b)));
assert.ok(ws.length && db.bands.length === 6);
if (process.argv[2]) assert.equal(ws.at(-1), process.argv[2]);

function checkWeek(w) {
  assert.match(w, /^w\d\d_\d{4}-\d\d-\d\d$/);
  const rows = db.weeks[w], products = db.products[w], traffic = db.traffic[w];
  const pageBand = new Map();
  for (const r of rows) {
    shape(r, 'page orders band sales');
    assert.ok(allowedPage(r.page) && Number.isInteger(r.band) && db.bands[r.band]);
    assert.ok(count(r.orders) && r.orders > 0 && r.sales > 0);
    pageBand.set(r.page + ':' + r.band, [r.orders, cents(r.sales)]);
  }
  assert.equal(pageBand.size, rows.length);
  const rebuilt = new Map();
  for (const r of products) {
    shape(r, 'page orders band items');
    assert.ok(count(r.orders) && r.orders > 0 && r.items.length);
    const key = r.page + ':' + r.band;
    const pair = rebuilt.get(key) || [0, 0];
    pair[0] += r.orders;
    for (const item of r.items) {
      shape(item, 'brand type sku sales');
      assert.ok(item.brand && item.type && safeSku(item.sku) && Number.isFinite(item.sales));
      pair[1] += cents(item.sales);
    }
    rebuilt.set(key, pair);
  }
  assert.deepEqual(rebuilt, pageBand, 'First page and price-band totals ' + w);
  for (const row of Object.values(traffic)) {
    shape(row, 'sessions addToCart checkout purchase reachedAndCompleted');
    assert.ok(Object.values(row).every(n => n === null || count(n)));
  }
  const site = ops.total(db, [w], {});
  assert.equal(site.cents, sum(rows, r => cents(r.sales)));
  assert.equal(site.orders, sum(rows, r => r.orders));
  assert.equal(cents(site.large) + cents(site.regular), site.cents);
  assert.equal(cents(site.large), sum(rows.filter(r => r.band >= 3), r => cents(r.sales)));
  for (const key of Object.keys(traffic['@site'])) assert.equal(site[key], traffic['@site'][key]);
  // Compare compact GA4 tuples with the independent full brand rollup.
  if (db.productViews[w]) {
    const byBrand = new Map();
    for (const row of db.productViews[w]) {
      assert.equal(row.length, 4);
      const [brand, type, sku, n] = row;
      assert.ok(brand && type && safeSku(sku) && count(n));
      byBrand.set(brand, (byBrand.get(brand) || 0) + n);
    }
    assert.deepEqual(Object.fromEntries(byBrand), db.views[w]);
    assert.equal(site.views, sum([...byBrand.values()], n => n));
  } else assert.equal(site.views, null);

  for (const dim of ['page', 'owner', 'band', 'brand', 'type', 'sku']) {
    const grouped = ops.collect(db, [w], {}, dim);
    const values = [...grouped.values()];
    assert.equal(sum(values, r => r.cents), site.cents, w + ' ' + dim);
    if (['page', 'owner', 'band'].includes(dim)) {
      assert.equal(sum(values, r => r.orders), site.orders);
    } else if (site.views !== null) {
      assert.equal(sum(values, r => r.views), site.views);
    }
    if (dim === 'brand') {
      for (const row of db.brands[w]) {
        shape(row, 'brand orders sales');
        const got = grouped.get(row.brand);
        assert.equal(got.orders, row.orders);
        assert.equal(got.cents, cents(row.sales));
      }
      assert.equal(sum(db.brands[w], r => cents(r.sales)), site.cents);
    }
  }
}
for (const w of ws) checkWeek(w);

// Two orders share a basket of three different products. Each order counts
// once in a filtered total, even if two matching lines share a brand or type.
const dates = Array.from({length: 10}, (_, i) =>
  'w' + String(i + 2).padStart(2, '0') + '_' + new Date(Date.UTC(2026, 0, 5 + 7 * i)).toISOString().slice(0, 10));
const current = dates.at(-1), old = dates.at(-2), win = ops.periods(dates, current, 1);
const line = (brand, type, sku, sales) => ({brand, type, sku, sales});
const basket = (page, band, orders, ...items) => ({page, band, orders, items});
const goal = (sales, orders) => ({sales, orders});
const sample = {
  bands: db.bands, owners: {all: 'bea', example: 'bea', spare: 'fox'},
  targets: {all: [goal(900, 90), goal(1820, 182)], example: [goal(450, 180), goal(910, 91)]},
  products: Object.fromEntries(dates.map(w => [w, []])),
  traffic: {[current]: {
    '@site': {sessions: 800, addToCart: 160, checkout: 80, purchase: 50, reachedAndCompleted: 40},
    all: {sessions: 400}, example: {sessions: 0}
  }},
  views: {[current]: {X: 1600, Y: 300, Z: 100}},
  productViews: {[current]: [['X', 't', 'T1', 1500], ['X', 'a', 'A1', 100],
    ['Y', 't', 'T2', 300], ['Z', 'h', 'H2', 100]]}
};
sample.products[current] = [
  basket('all', 3, 2, line('X', 't', 'T1', 1400.01), line('X', 'a', 'A1', 199.99), line('Y', 't', 'T2', 800)),
  basket('example', 0, 1, line('X', 't', 'T1', 100)),
  basket('@blog', 1, 1, line('Y', 't', 'T2', 250)),
  basket('@checkout', 1, 1, line('X', 't', 'T1', 200))
];
sample.products[old] = [
  basket('all', 2, 2, line('X', 't', 'T1', 1500)),
  basket('@checkout', 0, 1, line('Z', 'h', 'H1', 50))
];
const currentTotal = f => ops.total(sample, win.now, f);
const now = currentTotal({}), prev = ops.total(sample, win.prev, {});
assert.deepEqual([now.orders, now.sales, now.avg, now.largeOrders, now.regular], [5, 2950, 590, 2, 550]);
assert.deepEqual([now.cartRate, now.reachRate, now.finish, now.visitRate], [0.2, 0.1, 0.5, 0.0625]);
assert.deepEqual(ops.separated(now, prev), {volume: 1033.33, price: 366.67});
assert.equal(ops.separated(now, currentTotal({brand: 'Z'})), null);
const brand = currentTotal({brand: 'X'});
assert.deepEqual([brand.orders, brand.sales, brand.large, brand.views, brand.yield], [4, 1900, 1600, 1600, 1187.5]);
const subset = currentTotal({page: 'all', band: '3', type: 't', brand: 'X', sku: 'T1'});
assert.deepEqual([subset.orders, subset.sales, subset.large], [2, 1400.01, 1400.01]);
assert.equal(currentTotal({owner: 'bea'}).sales, 2500);
assert.equal(currentTotal({owner: '@unassigned'}).sales, 450);
assert.equal(currentTotal({page: 'all', brand: 'X'}).orders, 2);
assert.equal(currentTotal({type: 't'}).orders, 5);
assert.equal(currentTotal({type: 't', brand: 'Y'}).views, 300);
assert.equal(currentTotal({sku: 'A1'}).sales, 199.99);
assert.equal(currentTotal({band: 0}).sales, 100);
assert.equal(currentTotal({page: 'example'}).sessions, 0);
assert.equal(currentTotal({page: 'example'}).visitRate, null);
assert.equal(currentTotal({page: 'all'}).views, null);
assert.equal(brand.sessions, null);
assert.equal(ops.canViews({owner: 'bea'}), false);
assert.equal(ops.canTraffic({band: 0}), false);
assert.deepEqual(ops.availableDims('cartRate', {owner: 'bea'}), ['page']);
assert.deepEqual(ops.availableDims('views', {brand: 'X'}), ['type', 'sku']);
assert.ok(!ops.availableDims('sales', {page: 'all'}).includes('owner'));

// Partial intervals must not silently borrow a prior week or count a missing
// source as zero. A previous-only product is still a visible loss.
assert.equal(win.base.length, 8);
const gap = [...dates.slice(0, -2), current];
assert.deepEqual(ops.periods(gap, current, 2).now, []);
assert.deepEqual(ops.periods(gap, current, 1).prev, []);
assert.deepEqual(ops.periods(gap, current, 1).base, []);
assert.equal(ops.total(sample, [old, current], {}).views, null);
assert.equal(ops.total(sample, [old, current], {}).sessions, null);
const changes = ops.breakdown(sample, win, {}, 'sku', 'sales', 1);
const gone = changes.find(r => r.key === 'H1');
assert.deepEqual([gone.now, gone.before, gone.change], [0, 50, -50]);
const launched = changes.find(r => r.key === 'A1');
assert.deepEqual([launched.now, launched.before, launched.change], [199.99, 0, 199.99]);
const noViews = ops.breakdown(sample, win, {}, 'brand', 'views', 1).find(r => r.key === 'X');
assert.deepEqual([noViews.now, noViews.before, noViews.change], [1600, null, null]);
const byBrand = ops.breakdown(sample, win, {}, 'brand', 'sales', 1).find(r => r.key === 'X');
assert.deepEqual([byBrand.change, byBrand.ref.value, byBrand.short], [400, 187.5, 1712.5]);
assert.equal(byBrand.ref.goal, false);
const byPage = ops.breakdown(sample, win, {}, 'page', 'sales', 1).find(r => r.key === 'all');
assert.equal(byPage.ref.goal, true);
close(byPage.ref.value, 70);
close(byPage.short, 2330);

// The week straddles two calendar months and quarters: 2 days in March and
// 5 in April. Site plans are monthly, assigned-page budgets are quarterly.
const boundary = ['w14_2026-03-30'];
const budget = (f, k, plan = 1) => ops.calendarGoal(sample, boundary, f, k, plan);
close(budget({}, 'sales'), 600000 / 12 * (2 / 31 + 5 / 30));
close(budget({}, 'sales', 2), 800000 / 12 * (2 / 31 + 5 / 30));
close(budget({page: 'all'}, 'sales'), 120);
close(budget({page: 'all'}, 'orders'), 12);
close(budget({owner: 'bea'}, 'sales'), 180);
close(budget({owner: 'bea'}, 'orders'), 21);
assert.equal(budget({}, 'orders'), null);
assert.equal(budget({page: 'spare'}, 'sales'), null);
assert.equal(budget({brand: 'X'}, 'sales'), null);
assert.equal(budget({page: 'all', band: 0}, 'sales'), null);
assert.equal(ops.calendarGoal(sample, ['w53_2026-12-28'], {}, 'sales'), null);
const reference = k => ops.reference(sample, [old, current], {brand: 'X'}, k, 1,
  {sales: 800, avg: 400, visitRate: 0.05, yield: 42}).value;
assert.deepEqual(['sales', 'avg', 'visitRate', 'yield', 'views'].map(reference), [200, 400, 0.05, 42, null]);
assert.equal(ops.metricFormat('sales', null), '—');
assert.equal(ops.metricFormat('cartRate', 0.25), '25.00%');
assert.equal(ops.csvText([['=formula', 'a"b', ' +formula', -4, null]]),
  "\ufeff\"'=formula\",\"a\"\"b\",\"' +formula\",\"-4\",\"\"");

// Exercise the same drill path and anomaly filters as the browser. A SKU
// with views but no orders differs from one whose prior sales disappeared.
const report = (k, dim, f = {}, weeks = dates, span = 1) =>
  ops.context(sample, weeks, {end: current, span, plan: 1, k, dim, f});
const skuReport = report('sales', 'sku');
const filtered = (mode, q = '') =>
  ops.ranked(skuReport.rows, 'change', 1, mode, q).map(r => r.key);
assert.deepEqual(filtered('noOrder'), ['H2']);
for (const mode of ['lost', 'neg', 'under']) assert.deepEqual(filtered(mode), ['H1']);
assert.deepEqual(filtered('pos', ' a1 '), ['A1']);
assert.deepEqual(report('sales', 'page', {}, gap, 4).win.now, [current]);
assert.equal(report('sessions', 'page', {brand: 'X'}).k, 'sales');
const terminal = report('sales', '', {page: 'all', band: '3', brand: 'X', type: 't', sku: 'T1'});
assert.equal(terminal.dim, '');
assert.equal(terminal.a.sales, 1400.01);
for (const ctx of [skuReport, terminal, report('orders', 'owner'), report('avg', 'band'),
  report('sales', 'type', {page: 'all'}), report('views', 'brand'), report('finish', 'page')]) {
  const table = ctx.dim ? ops.grid(ctx, ctx.rows, 'change', 1, 20) : ops.terminal(ctx);
  const html = ops.indicators(ctx) + ops.panel(ctx) + table;
  assert.doesNotMatch(html, /NaN|Infinity|undefined|\[object Object\]/);
  const csv = ops.exportRows(ctx, ctx.rows);
  assert.ok(csv.length > 1 && csv.every(row => row.length === csv[0].length));
}
// A product may have disappeared before the comparison period, but
// remain below its 8-week benchmark. It must still be discoverable.
sample.products[dates[3]] = [basket('example', 0, 1, line('Z','h','H3',80))];
const dormant=report('sales','sku').rows.find(r=>r.key==='H3');
assert.deepEqual([dormant.now,dormant.before,dormant.ref.value,dormant.short], [0,0,10,-10]);
assert.deepEqual(ops.breakdown(sample,ops.periods(gap,current,4),{},'sku','sales',1),[]);
assert.match(ops.indicators(terminal), /data-sku-site/);
assert.match(ops.indicators(terminal), /1,500/);
assert.doesNotMatch(ops.indicators(report('sales','sku',{sku:'T1'})), /data-sku-site/);
console.log('运营周报 ' + ws.length + ' 周核对通过，已检查商品与品牌、浏览、首访、去重、目标、对比、缺周和导出。');
