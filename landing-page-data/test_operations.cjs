'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ops = require('./operations.js');
const db = JSON.parse(fs.readFileSync(path.join(__dirname, 'operations_data.json'), 'utf8'));
const cents = v=>Math.round(v*100);
const add = (rows,field) => rows.reduce((s,r)=>s+cents(r[field]),0);
const shape = (r,keys) => assert.deepEqual(Object.keys(r).sort(),keys.split(' ').sort());

shape(db,'weeks brands owners traffic bands views');
const ws = Object.keys(db.weeks).sort((a,b)=>ops.iso(a).localeCompare(ops.iso(b)));
assert.ok(ws.length && db.bands.length===6);
if (process.argv[2]) assert.equal(ws.at(-1),process.argv[2]);
for (const week of ws) {
  assert.match(week,/^w\d\d_\d{4}-\d\d-\d\d$/);
  for (const r of db.weeks[week]) {
    shape(r,'page orders band sales');
    assert.ok(Object.hasOwn(db.owners,r.page) || ['@unknown','@other','@collection','@pdp'].includes(r.page));
    assert.ok(Number.isInteger(r.band) && db.bands[r.band]);
    assert.ok(r.orders>0 && r.sales>0 && Number.isInteger(r.orders));
  }
  for (const r of db.brands[week]) {
    shape(r,'brand orders sales');
    assert.ok(r.brand && Number.isInteger(r.orders) && Number.isFinite(r.sales));
  }
  assert.equal(add(db.weeks[week],'sales'),add(db.brands[week],'sales'));
  for (const r of Object.values(db.traffic[week])) shape(r,'sessions addToCart checkout purchase reachedAndCompleted');
  const slices=ops.periods(ws,week,1);
  const {a,pages,price,brands}=ops.buildReport(db,slices,'brand',{owner:'ignored'});
  for(const view of [pages,price,brands]) assert.equal(add(view,'sales'),cents(a.sales));
  for(const view of [pages,price]) assert.equal(add(view,'orders'),cents(a.orders));
  assert.equal(cents(a.regular.sales)+cents(a.large.sales),cents(a.sales));
  assert.equal(a.traffic.sessions,db.traffic[week]['@site'].sessions);
}
const latest=ws.at(-1);
const periods=ops.periods(ws,latest,4);
if (periods.now.length) {
  const report=ops.buildReport(db,periods,'landing',{});
  for(const owner of new Set(Object.values(db.owners))) {
    const scoped=ops.metrics(db,periods.now,{owner});
    assert.equal(cents(scoped.sales),add(report.pages.filter(r=>db.owners[r.key]===owner),'sales'));
  }
}
const old='w01_2026-01-01', recent='w02_2026-01-08', gap='w04_2026-01-22';
assert.deepEqual(ops.periods([old,recent,gap],gap,2).now,[]);
assert.deepEqual(ops.periods([old,recent,gap],gap,1).prev,[]);
const sample={
  owners:{all:'bee',example:'fox'},bands:db.bands,
  weeks:{[old]:[],[recent]:[{page:'all',band:3,orders:1,sales:1000},{page:'@unknown',band:0,orders:1,sales:10}]},
  brands:{[old]:[],[recent]:[{brand:'x<y',orders:2,sales:1010}]},
  traffic:{[old]:{'@site':{sessions:null}},[recent]:{'@site':{sessions:8,checkout:4,purchase:3,reachedAndCompleted:2},all:{sessions:0}}},
  views:{[recent]:{'x<y':2000,other:6}}
};
const testWs=ops.periods([old,recent],recent,1);
const report=ops.buildReport(sample,testWs,'brand',{});
assert.equal(report.a.traffic.finish,0.5);
assert.equal(report.a.traffic.visitRate,3/8);
assert.equal(report.a.sales,1010);
assert.equal(report.a.large.sales,1000);
assert.equal(report.brands[0].yield,505);
assert.equal(report.brands[0].prev.views,null);
assert.equal(report.brands[0].viewsDiff,null);
assert.equal(ops.metrics(sample,[old,recent],{}).traffic.sessions,null);
assert.equal(ops.metrics(sample,[recent],{page:'all'}).traffic.sessions,0);
assert.equal(ops.metrics(sample,[recent],{owner:'bee'}).sales,1000);
assert.equal(ops.tableRows(report.brands,'brand',{key:'views',dir:-1},'none','')[0].name,'other');
assert.equal(ops.tableRows(report.pages,'landing',{key:'sales',dir:-1},'gain','all').length,1);
for (const [tab,rows] of [['landing',report.pages],['brand',report.brands],['price',report.price]]) {
  const output=ops.cards(report,tab)+ops.tablePanel(tab,report)+ops.renderTable(rows,tab,{key:'sales',dir:-1})+ops.funnel(report)+ops.changes(report,{});
  assert.doesNotMatch(output,/NaN|Infinity|undefined|x<y/);
  const csv=ops.csvRows(tab,testWs,report,rows,'全站');
  assert.ok(csv.every(row=>row.length===csv[0].length));
}
assert.ok(ops.csvText([['=formula','a"b']]).includes(`"'=formula","a""b"`));
console.log(`运营周报 ${ws.length} 周核对通过，已检查金额、订单、缺周、归属范围、筛选、显示与导出。`);
