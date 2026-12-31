'use strict';
// Exercise the real collection selector, four-week rollup, revenue panel and operations budgets offline.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ops = require('./operations.js');
const html = fs.readFileSync(path.join(__dirname, 'dashboard_collection.html'), 'utf8');
const script = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)].map(m => m[1]).find(s => s.includes('function renderRevenueCard'));
const fields = {catSelect:{value:'all'}, periodSelect:{}, granularitySelect:{value:'4week'}};
const ctx = vm.createContext({document:{getElementById:id=>fields[id]}});
const run = s => vm.runInContext(s, ctx);
run(script.split('/* 启动 */')[0]);
const end = 'w53_2026-12-28', start = 'w01_2027-01-04';
const keys = ['w51_2026-12-14', 'w52_2026-12-21', end, start];
const quarter = totalSales => ({totalSales, orders:1, products:[{name:'test',sales:totalSales}]});
const data = {};
for (const [i, w] of keys.entries()) {
  data[w] = {week:w.slice(0,3),date:w.split('_')[1],hasData:true,weeklyOrders:i+1,
    ga4:{pageviews:100},gsc:{clicks:5},landingPage:{},revenue:{Q1:quarter(999)}};
}
ctx.fixture = {data:{all:data},
  configByYear:{2026:{all:{q4_revenue_goal:555}},2027:{all:{q1_revenue_goal:null}}},
  revenueByYear:{2026:{all:{Q4:quarter(44),Q1:quarter(11)}},2027:{all:{Q1:quarter(77)}}}};
run('RAW=fixture;renderAll=()=>{};onCatChange()');
assert.equal(run('period'), start);
assert.match(fields.periodSelect.innerHTML, /w01_2027-01-04" selected/);
assert.ok(fields.periodSelect.innerHTML.includes(end));
assert.equal(run('currentQuarter'), 'Q1');
const card = () => run("renderRevenueCard(granularity==='week'?RAW.data.all[period]:aggregateWeeks(selectedWeeks()))");
assert.match(card(), /Q1 2027 · Shopify/);
assert.ok(card().includes('$77') && !card().includes('$555') && !card().includes('$999'));
assert.match(card(), /完成率 —/);
run("setPeriod('w53_2026-12-28')");
assert.match(card(), /Q4 2026 · Shopify/);
assert.ok(card().includes('$555') && card().includes('$44'));
run('setRevenueYear(2027);setQuarter("Q1")');
assert.ok(card().includes('$77') && card().includes('3单 ÷ 100浏览'));
run('onGranularityChange()');
assert.deepEqual(Array.from(run('selectedWeeks()')), keys);
assert.ok(card().includes('10单 ÷ 400浏览') && card().includes('2.500%') && card().includes('$77'));
assert.deepEqual(Array.from(run("calendarWeeks(['w51_2026-12-14','w01_2027-01-04'])")), keys);
assert.deepEqual(Array.from(run("orderedWeeks({'w06_2027-02-08':{},'w06_2026-02-02':{}})")), ['w06_2026-02-02','w06_2027-02-08']);
const db = {targets:{all:[{sales:900}]}, targetsByYear:{2026:{all:[null,null,null,{sales:920}]}}};
const goal = week => ops.calendarGoal(db,[week],{page:'all'},'sales');
assert.equal(goal(start),null);
assert.equal(goal(end),null);
db.targetsByYear[2027]={all:[{sales:1800}]};
assert.equal(goal(end),100); // Four December days at $10 plus three January days at $20
assert.equal(goal(start),140);
assert.equal(ops.calendarGoal(db,[start],{},'sales'),null);
console.log('PASS: cross-year collection selectors, four-week totals, quarterly sales and operations targets');
