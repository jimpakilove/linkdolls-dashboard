'use strict';

// Money is summed as integer cents. Dates are ISO Mondays and are shifted in UTC.
const buckets = {'@pdp':'商品详情页', '@collection':'未配置的分类页', '@other':'其他入口', '@unknown':'入口待核'};
const isNum = Number.isFinite;
const unique = list => [...new Set(list)];
const sum = (rows, get) => rows.reduce((n,row) => n + get(row), 0);
const ratio = (n,d) => isNum(n) && d > 0 ? n / d : null;
const diff = (n,p) => isNum(n) && isNum(p) ? n - p : null;
const escapeHTML = s => String(s ?? '').replace(/[&<>"']/g, ch => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[ch]);
const count = n => isNum(n) ? n.toLocaleString('en-US') : '—';
const money = n => isNum(n) ? n.toLocaleString('en-US',{style:'currency',currency:'USD'}) : '—';
const pct = n => isNum(n) ? (100*n).toFixed(2)+'%' : '—';
const point = n => isNum(n) ? (100*n).toFixed(2)+' 个百分点' : '—';
const ownerName = o => o ? o[0].toUpperCase()+o.slice(1) : '—';
const pageName = key => buckets[key] || (key === 'linkdolls.com' ? '首页' :
  key.replace(/-/g,' ').replace(/\b\w/g,s=>s.toUpperCase()).replace(/\b(Bbw|Usa|Ros)\b/g,s=>s.toUpperCase()));
const iso = w => w.slice(4);
const moveDate = (w,days) => new Date(Date.parse(iso(w)) + days*86400000).toISOString().slice(0,10);
const shortDate = (w,days=0) => moveDate(w,days).slice(5).replace('-','/');
const weekLabel = w => w.slice(0,3).toUpperCase();
const periodLabel = ws => ws.length ? `${shortDate(ws[0])}–${shortDate(ws.at(-1),6)}` : '暂无完整周期';
function periods(weeks,end,span) {
  const before = weeks.filter(w => iso(w) <= iso(end));
  function block(offset) {
    const ws = before.slice(-(offset+span), offset ? -offset : undefined);
    return ws.length===span && ws.every((w,i)=>iso(w)===moveDate(end,7*(i+1-span-offset))) ? ws : [];
  }
  return {now:block(0), prev:block(span), trend:before.slice(-12)};
}
function sales(rows) {
  const orders = sum(rows,r=>r.orders);
  const cents = sum(rows,r=>Math.round(r.sales*100));
  return {orders, sales:cents/100, avg:ratio(cents/100,orders)};
}
function traffic(db,ws,keys) {
  const rows = ws.flatMap(w=>keys.map(k=>db.traffic[w]?.[k]));
  const out = {};
  for (const field of ['sessions','addToCart','checkout','purchase','reachedAndCompleted']) {
    out[field] = rows.length && rows.every(r=>isNum(r?.[field])) ? sum(rows,r=>r[field]) : null;
  }
  out.cartRate = ratio(out.addToCart,out.sessions);
  out.visitRate = ratio(out.purchase,out.sessions);
  out.finish = ratio(out.reachedAndCompleted,out.checkout);
  return out;
}
function metrics(db,ws,scope) {
  const {page,owner} = scope;
  const keys = page ? [page] : Object.keys(db.owners).filter(k=>!owner||db.owners[k]===owner);
  const site = !owner && !page;
  const rows = ws.flatMap(w=>db.weeks[w]).filter(r=>site || keys.includes(r.page));
  const all = sales(rows);
  const large = sales(rows.filter(r=>r.band>=3));
  const regular = sales(rows.filter(r=>r.band<3));
  const pages = [...keys, ...(site ? Object.keys(buckets) : [])].map(key=>{
    const value = sales(rows.filter(r=>r.page===key));
    return {key,name:pageName(key),owner:ownerName(db.owners[key]),...value,
      ...traffic(db,ws,[key]),share:ratio(value.sales,all.sales)};
  });
  const price = db.bands.map((name,key)=>{
    const value = sales(rows.filter(r=>r.band===key));
    return {key,name,...value,share:ratio(value.sales,all.sales),orderShare:ratio(value.orders,all.orders)};
  });
  return {...all,large,regular,share:ratio(large.sales,all.sales),pages,price,
    traffic:traffic(db,ws,site ? ['@site'] : keys)};
}
function brands(db,ws,names) {
  const rows = ws.flatMap(w=>db.brands[w]);
  const total = sales(rows);
  const complete = ws.length && ws.every(w=>db.views[w]!=null);
  return names.map(key=>{
    const views = complete ? sum(ws,w=>db.views[w][key]??0) : null;
    const value = sales(rows.filter(r=>r.brand===key));
    return {key,name:key,...value,views,share:ratio(value.sales,total.sales),
      yield:ratio(value.sales*1000,views)};
  });
}
function compare(rows,prev) {
  const prior = new Map((prev||[]).map(r=>[r.key,r]));
  return rows.map(r=>{
    const p = prior.get(r.key);
    return {...r,prev:p,delta:p ? Math.round((r.sales-p.sales)*100)/100 : null,
      ordersDiff:diff(r.orders,p?.orders),viewsDiff:diff(r.views,p?.views),
      sessionsDiff:diff(r.sessions,p?.sessions),shareDiff:diff(r.share,p?.share)};
  });
}
function buildReport(db,ws,tab,scope) {
  const active = tab==='brand' ? {} : scope;
  const a = metrics(db,ws.now,active), b = ws.prev.length ? metrics(db,ws.prev,active) : null;
  const report = {a,b,pages:compare(a.pages,b?.pages),price:compare(a.price,b?.price)};
  if (tab==='brand') {
    const names = unique([...ws.now,...ws.prev].flatMap(w=>[
      ...Object.keys(db.views[w]||{}), ...db.brands[w].map(r=>r.brand)]));
    report.brands=compare(brands(db,ws.now,names),b && brands(db,ws.prev,names));
  }
  return report;
}
function change(n,fmt=money) {
  if (!isNum(n)) return '<span class="muted">—</span>';
  const sign = n>0 ? '+' : n<0 ? '−' : '';
  return `<span class="${n>0?'up':n<0?'down':'neutral'}">${sign}${fmt(Math.abs(n))}</span>`;
}
function relative(n,p) {
  if (!isNum(n)||!isNum(p)) return '上期无可比数据';
  return `较上期 ${p>0 ? change((n-p)/p,pct) : (n===0?'持平':'上期为 0')}`;
}
function card(name,v,note) {
  return `<div class="card"><div class="name">${name}</div><div class="value">${v}</div><small>${note}</small></div>`;
}
function cards({a,b,brands},tab) {
  const main = card('商品净销售额',money(a.sales),relative(a.sales,b?.sales))+
    card('实物订单',count(a.orders),b ? `较上期 ${change(a.orders-b.orders,count)} 单`:'缺少完整上期');
  if (tab==='brand') {
    const complete = brands.length>0 && brands.every(r=>isNum(r.views));
    const views = complete ? sum(brands,r=>r.views) : null;
    const previous = b && brands.length && brands.every(r=>isNum(r.prev?.views)) ? sum(brands,r=>r.prev.views) : null;
    return main + card('商品详情页浏览',count(views),relative(views,previous))+
      card('每千次浏览销售额',money(ratio(1000*a.sales,views)),'全部商品详情页 · 美元');
  }
  return main + card('客单价',money(a.avg),a.orders ? relative(a.avg,b?.avg) : '本期无实物订单')+
    card('千元大单销售占比',pct(a.share),`≥ $1,000 · ${a.large.orders} 单 · ${money(a.large.sales)}`);
}
function chart(trend,end,span) {
  const max = Math.max(1,...trend.map(r=>r.sales));
  const step = max>1000?1000:max>100?100:10;
  const top = Math.ceil(max/(2*step))*2*step;
  return `<section class="block"><div class="head"><h2>每周销售构成</h2><div class="legend">
    <span><i class="dot"></i>低于 $1,000</span><span><i class="dot teal"></i>$1,000 及以上</span></div></div>
    <div class="plot">${[0,0.5,1].map(n=>`<div class="rule" style="bottom:${n*100}%"><span>$${count(top*n)}</span></div>`).join('')}
    ${trend.map(r=>`<button class="column ${iso(r.w)>=moveDate(end,-7*(span-1))?'current':''}" data-week="${r.w}" aria-label="查看 ${weekLabel(r.w)}，${r.orders} 单，${money(r.sales)}">
      <span class="stack" style="height:${100*r.sales/top}%"><i class="base" style="height:${(1-(r.share||0))*100}%"></i><i class="teal" style="height:${(r.share||0)*100}%"></i></span>
      <span class="wk">${weekLabel(r.w)}</span><span class="tip">${periodLabel([r.w])} · ${r.orders} 单<br>销售 ${money(r.sales)}<br>大单 ${money(r.large.sales)}</span></button>`).join('')}</div>
    <p class="foot">点击柱形查看该周数据，蓝色周次为当前统计范围。</p></section>`;
}
function changes({a,b,pages,price},scope) {
  const most = rows => rows.filter(r=>r.delta).sort((x,y)=>Math.abs(y.delta)-Math.abs(x.delta))[0];
  const signal = (tab,label,r) => r ? `<button class="signal" data-jump="${tab}" data-find="${tab==='landing'?escapeHTML(r.name):''}">
    <span class="item"><small>${label}</small>${escapeHTML(r.name)}</span>
    <strong>${change(r.delta)}</strong><span class="muted">›</span></button>` : '';
  const both = b ? `<button class="signal" data-jump="price"><span class="item"><small>剔除千元大单后</small>低于 $1,000 的订单</span>
    <strong>${change(diff(a.regular.sales,b.regular.sales))}</strong><span class="muted">›</span></button>` : '';
  return `<section class="block"><div class="head"><h2>销售变化从哪来</h2>${b?change(a.sales-b.sales):''}</div>
    <p>与上期相比，各维度单独看销售额增减。</p>
    ${b ? signal('landing',scope.page?'所选着陆页':'变动最大的入口',most(pages))+
      signal('price','变动最大的客单价段',most(price))+both : '<p class="foot">暂无完整上期，无法比较。</p>'}</section>`;
}
function funnel({a,b}) {
  const x=a.traffic,y=b?.traffic;
  const lines=[
    ['访问','sessions'],['有加购的访问','addToCart'],['到达结账的访问','checkout'],
    ['完成结账的访问','purchase'],['当次到达且完成结账','reachedAndCompleted']
  ];
  const outRate = (v,f) => f==='sessions'?null:ratio(v?.[f],v?.[f==='reachedAndCompleted'?'checkout':'sessions']);
  return `<section class="block"><div class="head"><h2>访问与结账</h2><p>Shopify 原始访问 · 未按地区或异常流量过滤</p></div>
    <div class="scroll"><table><thead><tr><th>访问行为</th><th>本期</th><th>上期</th><th>变化量</th><th>本期比率</th><th>比率变化</th></tr></thead><tbody>
    ${lines.map(([label,key])=>`<tr><td>${label}${key==='reachedAndCompleted'?'<small>占到达结账访问的比例</small>':''}</td><td>${count(x[key])}</td><td>${count(y?.[key])}</td>
      <td>${change(diff(x[key],y?.[key]),count)}</td><td>${pct(outRate(x,key))}</td><td>${change(diff(outRate(x,key),outRate(y,key)),point)}</td></tr>`).join('')}
    </tbody></table></div><p class="foot">前四行以访问总数为基准，最后一行看当次结账完成率。各行为可重叠，用户也可直接进入结账。缺少页面或周数据时，对应指标留空。</p></section>`;
}
function csvText(rows) {
  return '\ufeff'+rows.map(row=>row.map(v=>{
    const value = typeof v==='string' && /^[\s]*[=+\-@]/.test(v) ? "'"+v : v;
    return '"'+String(value??'').replaceAll('"','""')+'"';
  }).join(',')).join('\r\n');
}
const columns = {
  landing:[['name','首次着陆页'],['owner','负责人'],['sales','销售额',money],['delta','销售增减',money],
    ['orders','订单'],['ordersDiff','订单增减'],['avg','客单价',money],['sessions','访问'],['sessionsDiff','访问增减'],
    ['addToCart','加购访问'],['checkout','到达结账'],['purchase','完成结账'],['visitRate','完成 / 访问',pct]],
  brand:[['name','品牌'],['views','详情页浏览'],['viewsDiff','浏览增减'],['orders','订单'],['ordersDiff','订单增减'],
    ['sales','销售额',money],['delta','销售增减',money],['share','销售占比',pct],['yield','每千次浏览销售额',money]],
  price:[['name','整单价格'],['orders','订单'],['ordersDiff','订单增减'],['orderShare','订单占比',pct],
    ['sales','销售额',money],['delta','销售增减',money],['share','销售占比',pct],['shareDiff','占比变化',point],['avg','客单价',money]]
};
const labels = {overview:'经营总览',landing:'首次着陆页',brand:'品牌表现',price:'客单价区间'};
const isDelta = key => key==='delta'||key.endsWith('Diff');
const rowFormat = (r,key,fmt=count) => {
  if (key==='name'||key==='owner') return escapeHTML(r[key]);
  if (isDelta(key)) return change(r[key],fmt);
  return (key==='share' && isNum(r[key]) ? `<span class="bar"><i style="width:${Math.min(100,Math.max(0,r[key]*100))}%"></i></span>`:'')+fmt(r[key]);
};
function tableRows(rows,tab,sorting,filter,search) {
  const match = search.toLowerCase().trim();
  const selected = rows.filter(r=>(!match||[r.name,r.key,r.owner].join(' ').toLowerCase().includes(match)) &&
    (!filter || (filter==='drop' && r.delta<0) || (filter==='gain' && r.delta>0) ||
     (filter==='none' && !r.orders && (tab==='brand'?r.views:r.sessions)>0)));
  const {key,dir}=sorting;
  if (key) selected.sort((a,b)=>{
    if (a[key]==null || b[key]==null) return (a[key]==null)-(b[key]==null);
    return dir*(typeof a[key]==='string' ? a[key].localeCompare(b[key],'zh') : a[key]-b[key]);
  });
  return selected;
}
function renderTable(rows,tab,sorting) {
  const cols=columns[tab];
  const heading=cols.map(([k,name])=>{
    const is = sorting.key===k;
    const dir = is ? sorting.dir===1?'ascending':'descending' : 'none';
    return `<th aria-sort="${dir}"><button data-sort="${k}">${name} ${is?sorting.dir===1?'↑':'↓':'↕'}</button></th>`;
  }).join('');
  const body=rows.map(r=>`<tr>${cols.map(([k,,fmt])=>{
    let content=rowFormat(r,k,fmt);
    if (tab==='landing' && k==='name' && !r.key.startsWith('@'))
      content = `<button class="link" data-page="${escapeHTML(r.key)}">${content} ↗</button>`;
    if (['sales','orders','views','sessions'].includes(k) && isNum(r.prev?.[k]))
      content+=`<small>上期 ${(fmt||count)(r.prev[k])}</small>`;
    return `<td>${content}</td>`;
  }).join('')}</tr>`).join('');
  return `<table><thead><tr>${heading}</tr></thead><tbody>${body||`<tr><td colspan="${cols.length}">没有符合条件的数据</td></tr>`}</tbody></table>`;
}
function tablePanel(tab,{a,b,brands}) {
  const descriptions = {
    landing:'订单按首次进站页归属。点击页面名称，查看该页的销售趋势与加购、结账表现。',
    brand:'含站内跳转和 Top 300 以外商品。跨品牌订单分别计数，销售额按商品行拆分。',
    price:'按整单商品净销售额分组，下限计入该档。点击表头可按增减额排序。'
  };
  let note='';
  if (tab==='brand') {
    const pending = brands.find(r=>r.name==='品牌待核');
    const unfilled = !brands.length || brands.some(r=>!isNum(r.views));
    note = (unfilled ? '选定周期缺少完整商品浏览数据，相关指标暂不计算。' : '')+
      (pending ? `品牌待核 ${count(pending.views)} 次浏览，${pending.orders} 单，${money(pending.sales)}。`:'')+
      '浏览和订单按同一时期并列统计，无法逐次对应。';
  } else if (tab==='price') {
    note = `低于 $1,000 的订单共 ${a.regular.orders} 单，销售额 ${money(a.regular.sales)}`+
      (b ? `，较上期 ${change(a.regular.sales-b.regular.sales)}。千元大单销售额较上期 ${change(a.large.sales-b.large.sales)}。`:'。');
  } else {
    const pending = a.pages.find(r=>r.key==='@unknown'&&r.orders);
    note=(pending ? `入口待核 ${pending.orders} 单，${money(pending.sales)}，占本期销售额 ${pct(pending.share)}。已计入全站总额。 ` : '')+
      '表中访问仅匹配配置路径。跨次访问的首次归属订单和完成结账的访问分别统计。';
  }
  return `<section class="block"><div class="head"><div><h2>${labels[tab]} <small id="number"></small></h2><p>${descriptions[tab]}</p></div>
    <div class="actions">${tab==='price'?'':`<input type="search" id="search" placeholder="${tab==='brand'?'搜索品牌':'搜索页面或负责人'}" aria-label="搜索明细">`}
      <select id="mode" aria-label="筛选明细"><option value="">全部明细</option><option value="drop">销售下降</option><option value="gain">销售增长</option>
      ${tab==='price'?'':'<option value="none">有流量未出单</option>'}</select></div></div>
    <p class="note">${note}</p><div class="scroll" id="tableArea"></div><div class="foot">明细筛选只影响表格和导出。增减均与紧邻的等长周期比较。</div></section>`;
}
function csvRows(tab,ws,report,visible,scopeLabel) {
  const range = list => list.length?iso(list[0])+' ~ '+moveDate(list.at(-1),6):'';
  const prefix=['范围','本期','对照期'];
  const head=[scopeLabel,range(ws.now),range(ws.prev)];
  if (tab==='overview') {
    const {a,b}=report;
    const pairs=[['商品净销售额',a.sales,b?.sales],['实物订单',a.orders,b?.orders],['客单价',a.avg,b?.avg],
      ['大单销售额',a.large.sales,b?.large.sales],['低于千元销售额',a.regular.sales,b?.regular.sales]];
    for (const [k,label] of Object.entries({sessions:'访问',addToCart:'有加购的访问',checkout:'到达结账的访问',purchase:'完成结账的访问',reachedAndCompleted:'当次到达且完成结账',finish:'当次结账完成率'}))
      pairs.push([label,a.traffic[k],b?.traffic[k]]);
    return [[...prefix,'指标','本期数值','上期数值'],...pairs.map(r=>[...head,...r])];
  }
  const cols=columns[tab];
  const prior=cols.filter(([k])=>!['name','owner'].includes(k)&&!isDelta(k));
  return [[...prefix,...cols.map(c=>c[1]),...prior.map(c=>'上期'+c[1])],...visible.map(r=>[
    ...head,...cols.map(([k])=>r[k]),...prior.map(([k])=>r.prev?.[k])])];
}
function mount(db) {
  const $=id=>document.getElementById(id);
  const weeks=Object.keys(db.weeks).sort((a,b)=>iso(a).localeCompare(iso(b)));
  if (!weeks.length) throw new Error('empty week list');
  const params = new URLSearchParams(location.search);
  const owners = unique(Object.values(db.owners)).sort();
  let owner=owners.includes(params.get('owner'))?params.get('owner'):'';
  let page=Object.hasOwn(db.owners,params.get('page'))?params.get('page'):'';
  let tab=Object.hasOwn(labels,params.get('tab'))?params.get('tab'):'overview';
  let end=weeks.includes(params.get('end'))?params.get('end'):weeks.at(-1);
  let span=[1,4,12].includes(+params.get('span'))?+params.get('span'):1;
  let sorting,filter='',search='',visible=[],report,ws,scopeLabel;
  const option=(k,v)=>`<option value="${escapeHTML(k)}">${escapeHTML(v)}</option>`;
  $('owner').innerHTML=option('','全站')+owners.map(o=>option(o,ownerName(o))).join('');
  $('end').innerHTML=[...weeks].reverse().map(w=>option(w,`${weekLabel(w)} · ${shortDate(w,6)}`)).join('');
  function sync() {
    if (tab==='brand') owner=page='';
    if (tab==='landing') page='';
    const pages=Object.keys(db.owners).filter(k=>!owner||db.owners[k]===owner);
    if (!pages.includes(page)) page='';
    $('ownership').hidden=tab==='brand';
    $('pageFilter').hidden=tab==='landing';
    $('page').innerHTML=option('','全部页面')+pages.sort().map(k=>option(k,pageName(k))).join('');
    $('page').value=page;
    $('owner').value=owner;
    $('end').value=end;
    $('reset').hidden=!owner&&!page;
    scopeLabel=page ? pageName(page) : owner ? `${ownerName(owner)} · ${pages.length} 个页面`:'全站';
    $('scopeNote').textContent=tab==='brand'?'全站品牌 · 覆盖全部商品详情页':page?`${ownerName(db.owners[page])} 负责`:
      owner ? `共 ${pages.length} 个负责页面` : '含未归属入口 · 美元';
    for (const btn of $('tabs').querySelectorAll('button'))
      btn.setAttribute('aria-current',btn.dataset.tab===tab?'page':'false');
    for (const btn of $('span').querySelectorAll('button')) {
      btn.setAttribute('aria-pressed',+btn.dataset.span===span);
      btn.disabled=!periods(weeks,end,+btn.dataset.span).now.length;
    }
    const query = new URLSearchParams({tab,span,end});
    if (owner) query.set('owner',owner);
    if (page) query.set('page',page);
    if (location.protocol!=='file:') history.replaceState(null,'','?'+query);
  }
  function refreshRows() {
    const rows=tab==='landing'?report.pages:tab==='price'?report.price:report.brands;
    visible=tableRows(rows,tab,sorting,filter,search);
    $('tableArea').innerHTML=renderTable(visible,tab,sorting);
    $('number').textContent=visible.length+' / '+rows.length;
    $('download').disabled=!visible.length;
  }
  function draw(find='') {
    if (!periods(weeks,end,span).now.length) span=1;
    ws=periods(weeks,end,span);
    sync();
    report=buildReport(db,ws,tab,{owner,page});
    $('period').textContent=`${iso(end).slice(0,4)} 年 · ${periodLabel(ws.now)}　对比 ${periodLabel(ws.prev)}`;
    $('download').disabled=false;
    let body=`<div class="cards">${cards(report,tab)}</div>`;
    if (tab==='overview') {
      const {a,b}=report;
      if (b) {
        const delta = Math.round((a.sales-b.sales)*100)/100;
        const big = Math.round((a.large.sales-b.large.sales)*100)/100;
        const small = Math.round((a.regular.sales-b.regular.sales)*100)/100;
        const insight = delta && Math.sign(big)===Math.sign(delta) && Math.sign(small)===Math.sign(delta)
          ? `千元大单占销售额${delta>0?'增量':'减少额'}的 ${pct(big/delta)}。`
          : small>0&&big<0 ? '低于千元的订单销售增长，大单销售减少。' : small<0&&big>0 ? '大单销售增长，低于千元的订单销售减少。' : '';
        body+=`<div class="note">与上期相比，订单 ${change(a.orders-b.orders,count)} 单${isNum(a.avg)&&isNum(b.avg)?'，客单价 '+change(a.avg-b.avg):''}。千元大单销售额 ${change(big)}。 ${insight} <button class="link" data-jump="price">查看分档 ›</button></div>`;
      }
      const trend=ws.trend.map(w=>({w,...metrics(db,[w],{owner,page})}));
      body+=`<div class="duo">${chart(trend,end,span)}${changes(report,{page})}</div>`+funnel(report);
    } else body+=tablePanel(tab,report);
    $('content').innerHTML=body;
    if (tab!=='overview') {
      sorting={key:tab==='price'?'':'sales',dir:-1};
      filter=''; search=find;
      if ($('search')) $('search').value=search;
      refreshRows();
    }
  }
  $('owner').onchange=e=>{owner=e.target.value;page='';draw()};
  $('page').onchange=e=>{page=e.target.value;draw()};
  $('end').onchange=e=>{end=e.target.value;draw()};
  $('reset').onclick=()=>{page=owner='';draw()};
  $('loaded').addEventListener('click',e=>{
    const btn=e.target.closest('button');
    if (!btn) return;
    const d=btn.dataset;
    if (d.sort) {
      sorting={key:d.sort,dir:sorting.key===d.sort?-sorting.dir:['name','owner'].includes(d.sort)?1:-1};
      refreshRows();
      $('tableArea').scrollTop=0;
      $('tableArea').querySelector(`[data-sort="${d.sort}"]`).focus({preventScroll:true});
      return;
    }
    if (d.tab||d.jump) tab=d.tab||d.jump;
    else if (d.page) {page=d.page;tab='overview'}
    else if (d.week) {end=d.week;span=1}
    else return;
    draw(d.find||'');
    if (d.jump||d.page||d.week) window.scrollTo(0,0);
  });
  $('span').onclick=e=>{if(e.target.dataset.span){span=+e.target.dataset.span;draw()}};
  $('content').oninput=e=>{if(e.target.id==='search'){search=e.target.value;refreshRows()}};
  $('content').onchange=e=>{if(e.target.id==='mode'){filter=e.target.value;refreshRows()}};
  $('download').onclick=()=>{
    const csv=csvText(csvRows(tab,ws,report,visible,scopeLabel));
    const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');
    a.href=url;
    a.download=`LinkDolls-${labels[tab]}-${iso(end)}-${span}周.csv`;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(url),3000);
  };
  draw();
  $('filters').hidden=$('loaded').hidden=false;
}
if (typeof module!=='undefined') {
  module.exports={periods,metrics,buildReport,tableRows,renderTable,tablePanel,cards,funnel,changes,chart,csvRows,csvText,iso,moveDate,traffic};
} else {
  const snapshot=document.getElementById('weekly-snapshot');
  const loadData=snapshot ? Promise.resolve(JSON.parse(snapshot.textContent)) : fetch('operations_data.json',{cache:'no-cache'}).then(response=>{
    if (!response.ok) throw new Error('Missing weekly data');
    return response.json();
  });
  loadData.then(mount).catch(err=>{
    console.error(err);
    document.getElementById('period').textContent='周报暂时无法加载，请刷新重试，或检查本周数据是否已完成生成。';
  });
}
