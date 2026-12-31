'use strict';
const entryLabels={'@pdp':'商品详情页','@collection':'未配置的分类页','@blog':'博客','@checkout':'直接进入结账','@other':'其他入口','@unknown':'入口待核'};
const types={a:'臀部',b:'胸部',d:'假阳具',f:'完整娃',h:'头部',l:'腿部',m:'男性',p:'内部',t:'躯干',v:'足踝',other:'其他品类'};
const dimensions={page:'首次着陆页',owner:'负责人',band:'客单价区间',type:'品类',brand:'品牌',sku:'商品编码'};
const selling=['sales','orders','avg'], visitKeys=['sessions','addToCart','checkout','purchase','reachedAndCompleted'];
const rates={cartRate:['addToCart','sessions'], reachRate:['checkout','sessions'], finish:['reachedAndCompleted','checkout'], visitRate:['purchase','sessions']};
const names={sales:'商品净销售额',orders:'实物订单',avg:'客单价',sessions:'访问次数',cartRate:'加购率',reachRate:'到达结账率',finish:'结账完成率',visitRate:'成交访问率',views:'详情页浏览',addToCart:'加购访问',checkout:'到达结账',purchase:'完成结账',reachedAndCompleted:'当次到达且完成',yield:'每千次浏览销售额',large:'千元大单销售额',regular:'低于千元销售额',share:'销售占比'};
const productDims=['brand','type','sku'];
const valid=Number.isFinite;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const ratio=(a,b)=>valid(a)&&b>0?a/b:null;
const subtract=(a,b)=>valid(a)&&valid(b)?a-b:null;
const unique=xs=>[...new Set(xs)];
const sum=(xs,f)=>xs.reduce((s,r)=>s+f(r),0);
const dollars=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
const num=new Intl.NumberFormat('en-US',{maximumFractionDigits:1});
const money=n=>valid(n)?dollars.format(n):'—';
const count=n=>valid(n)?num.format(n):'—';
const percent=n=>valid(n)?(n*100).toFixed(2)+'%':'—';
const metricFormat=(k,n)=>['sales','avg','large','regular','yield'].includes(k)?money(n):k in rates||k==='share'?percent(n):count(n);
const tone=n=>!valid(n)||!n?'muted':n>0?'up':'down';
function signed(k,n) {
  if(!valid(n)) return '—';
  const unit=k in rates ? (Math.abs(n)*100).toFixed(2)+' 个百分点' : metricFormat(k,Math.abs(n));
  return (n>1e-8?'+':n< -1e-8?'−':'')+unit;
}
const delta=(k,n)=>`<span class="${tone(n)}">${signed(k,n)}</span>`;
function versus(k,a,b) {
  if(!valid(a)||!valid(b))return '—';
  if(k in rates)return delta(k,a-b);
  if(b<=0)return a===b?'持平':delta(k,a-b);
  return delta('share',(a-b)/b);
}
function dimName(key,metric) {return key==='page'&&isTraffic(metric)?'访问入口':dimensions[key]}
function pretty(db,d,key){
  if(d==='page')return entryLabels[key]??(key==='linkdolls.com'?'首页':key.replaceAll('-',' ').replace(/\b\w/g,s=>s.toUpperCase()).replace(/\b(Bbw|Usa|Ros)\b/g,s=>s.toUpperCase()));
  if(d==='owner')return key==='@unassigned'?'未分配负责人':key.charAt(0).toUpperCase()+key.slice(1);
  if(d==='type')return types[key]??key;
  if(d==='band')return db.bands[Number(key)];
  return key;
}
const ownerOf=(db,page)=>db.owners[page]||'@unassigned';
const iso=w=>w.slice(4), wk=w=>w.slice(0,3).toUpperCase();
const day=(w,n=0)=>new Date(Date.parse(iso(w))+n*86400000);
const stamp=(w,n=0)=>day(w,n).toISOString().slice(0,10);
const md=(w,n=0)=>stamp(w,n).slice(5).replace('-','/');
const range=ws=>ws.length?iso(ws[0])+' – '+stamp(ws.at(-1),6):'暂无完整周期';
function periods(weeks,end,span){
  const index=new Map(weeks.map(w=>[iso(w),w]));
  const interval=(length,offset)=>Array.from({length},(_,i)=>index.get(stamp(end,(i+1-offset-length)*7))||null);
  const full=ws=>ws.every(Boolean)?ws:[];
  const trend=interval(Math.max(12,span*2),0);
  return {now:full(interval(span,0)),prev:full(interval(span,span)),base:full(interval(8,span)),trend:trend.slice(trend.findIndex(Boolean))};
}
const isTraffic=k=>visitKeys.includes(k)||k in rates;
const isProduct=f=>productDims.some(d=>f[d]!==undefined);
const canTraffic=f=>!isProduct(f)&&f.band===undefined;
const canViews=f=>!f.page&&!f.owner&&f.band===undefined;
const showFor=(k,f)=>isTraffic(k)?canTraffic(f):k==='views'?canViews(f):true;
function availableDims(k,f){
  const dims=isTraffic(k)?['page','owner']:k==='views'?['brand','type','sku']:Object.keys(dimensions);
  return dims.filter(d=>f[d]===undefined && !(d==='owner'&&f.page));
}
function paths(db,f){
  return f.page?[f.page]:[...Object.keys(db.owners),...Object.keys(entryLabels)].filter(p=>!f.owner||ownerOf(db,p)===f.owner);
}
function calendarGoal(db,ws,f,k,plan=1){
  if(!ws.length||!canTraffic(f)||!['sales','orders'].includes(k))return null;
  const site=!f.page&&!f.owner;
  if(site&&k!=='sales')return null;
  const keys=site?[]:paths(db,f);
  if(!site&&!keys.length)return null;
  let total=0;
  for(const w of ws)for(let i=0;i<7;i++){
    const date=day(w,i), y=date.getUTCFullYear(), m=date.getUTCMonth();
    if(site) {
      // T1/T2 are only configured for the 2026 site plan.
      if(y!==2026)return null;
      total+=(plan===2?800000:600000)/12/new Date(Date.UTC(y,m+1,0)).getUTCDate();
    } else {
      const targets=db.targetsByYear?.[y] ?? (y===2026?db.targets:null);
      if(!targets)return null;
      const q=Math.floor(m/3);
      const days=(Date.UTC(y,(q+1)*3,1)-Date.UTC(y,q*3,1))/86400000;
      for(const key of keys){
        const target=targets[key]?.[q]?.[k];
        if(!valid(target))return null;
        total+=target/days;
      }
    }
  }
  return total>0?total:null;
}
function reference(db,ws,f,k,plan,baseline){
  const goal=calendarGoal(db,ws,f,k,plan);
  if(goal!=null)return {value:goal,label:f.page||f.owner?'季度目标折算':`T${plan} 参考`,goal:true};
  const avg=baseline?.[k];
  const value=valid(avg)?(k==='avg'||k in rates||k==='yield'?avg:avg*ws.length/8):null;
  return {value,label:valid(value)?'前 8 周参考':'参考不足',goal:false};
}
// Aggregate orders once per basket and group. Sales belong only to selected lines.
// Shopify session counts and GA4 product views are independent, never cross-joined.
function collect(db,ws,f={},dim=''){
  const out=new Map();
  if(!ws.length)return out;
  const hasViews=canViews(f)&&(!dim||productDims.includes(dim))&&ws.every(w=>db.productViews[w]!=null);
  const hasTraffic=canTraffic(f)&&(!dim||['page','owner'].includes(dim));
  function group(id){
    if(!out.has(id)){
      const obj={orders:0,cents:0,big:0,largeOrders:0,views:hasViews?0:null};
      for(const field of visitKeys)obj[field]=hasTraffic?0:null;
      out.set(id,obj);
    }
    return out.get(id);
  }
  if(!dim)group('');
  if(dim==='band')db.bands.forEach((_,i)=>group(String(i)));
  if(hasTraffic){
    const keys=!f.owner&&!f.page&&!dim?['@site']:paths(db,f);
    for(const page of keys){
      const acc=group(dim==='page'?page:dim==='owner'?ownerOf(db,page):'');
      for(const w of ws){
        const row=db.traffic[w]?.[page];
        for(const field of visitKeys)acc[field]=valid(acc[field])&&valid(row?.[field])?acc[field]+row[field]:null;
      }
    }
  }
  for(const w of ws){
    for(const order of db.products[w]){
      const owner=ownerOf(db,order.page);
      if((f.page&&f.page!==order.page)||(f.owner&&f.owner!==owner)||(f.band!==undefined&&Number(f.band)!==order.band))continue;
      const parts=new Map();
      for(const item of order.items){
        if((f.brand&&f.brand!==item.brand)||(f.type&&f.type!==item.type)||(f.sku&&f.sku!==item.sku))continue;
        const key=!dim?'':dim==='page'?order.page:dim==='band'?String(order.band):dim==='owner'?owner:item[dim];
        parts.set(key,(parts.get(key)||0)+Math.round(item.sales*100));
      }
      for(const [key,cents] of parts){
        const g=group(key);
        g.orders+=cents>0?order.orders:0;
        g.cents+=cents;
        if(order.band>=3){g.big+=cents;g.largeOrders+=cents>0?order.orders:0}
      }
    }
    if(hasViews){
      if((!dim||dim==='brand')&&!f.type&&!f.sku){
        for(const [b,n] of Object.entries(db.views[w]||{}))if(!f.brand||b===f.brand)group(dim?b:'').views+=n;
      }else{
        for(const [brand,type,sku,n] of db.productViews[w]){
          if((f.type&&f.type!==type)||(f.brand&&f.brand!==brand)||(f.sku&&f.sku!==sku))continue;
          group(dim==='type'?type:dim==='sku'?sku:dim==='brand'?brand:'').views+=n;
        }
      }
    }
  }
  for(const g of out.values()){
    g.sales=g.cents/100;g.large=g.big/100;g.regular=(g.cents-g.big)/100;
    g.avg=ratio(g.sales,g.orders);
    g.yield=ratio(g.sales*1000,g.views);
    for(const [key,[num,den]] of Object.entries(rates))g[key]=ratio(g[num],g[den]);
  }
  return out;
}
const total=(db,ws,f)=>collect(db,ws,f).get('')||null;
function separated(a,b) {
  if(!a||!b||!valid(a.avg)||!valid(b.avg))return null;
  const volume=Math.round((a.orders-b.orders)*b.avg*100);
  return {volume:volume/100,price:(a.cents-b.cents-volume)/100};
}
function breakdown(db,win,f,dim,k,plan){
  if(!win.now.length)return [];
  const now=collect(db,win.now,f,dim),prev=collect(db,win.prev,f,dim),base=collect(db,win.base,f,dim);
  const fallback=ws=>ws.length?{sales:0,orders:0,avg:null,large:0,regular:0,views:canViews(f)&&productDims.includes(dim)&&ws.every(w=>db.productViews[w]!=null)?0:null}:null;
  const nil=fallback(win.now),old=fallback(win.prev),normal=fallback(win.base);
  // Dormant items can still fall short of the eight-week benchmark.
  const historical=[...base.keys()].filter(key=>base.get(key)[k]>0);
  const keys=unique([...now.keys(),...prev.keys(),...historical]);
  return keys.map(key=>{
    const a=now.get(key)||{...nil},b=prev.get(key)||(old?{...old}:null);
    const label=pretty(db,dim,key);
    const ref=reference(db,win.now,{...f,[dim]:key},k,plan,base.get(key)||normal);
    return {key,label,a,b,now:a[k],before:b?.[k],change:subtract(a[k],b?.[k]),ref,short:subtract(a[k],ref.value)};
  });
}
function csvText(rows){
  return '\ufeff'+rows.map(row=>row.map(value=>{
    const v=typeof value==='string'&&/^\s*[=+\-@]/.test(value)?"'"+value:value;
    return '"'+String(v??'').replaceAll('"','""')+'"';
  }).join(',')).join('\r\n');
}

function metricLabel(k,f){
  return k==='avg'&&isProduct(f)?'每单所选商品金额':names[k];
}
function lines(points){
  let start=true;
  return points.map(p=>{
    if(!p){start=true;return ''}
    const cmd=start?'M':'L';start=false;
    return cmd+p[0].toFixed(2)+','+p[1].toFixed(2);
  }).join(' ');
}
function spark(series){
  const good=series.filter(valid);
  if(!good.length)return '';
  const min=Math.min(...good),max=Math.max(...good);
  const coord=series.map((v,i)=>valid(v)?[3+84*i/Math.max(1,series.length-1),max===min?13:24-21*(v-min)/(max-min)]:null);
  const last=coord.at(-1);
  return `<svg viewBox="0 0 90 28" class="spark" aria-hidden="true"><path d="${lines(coord)}" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>${last?`<circle cx="${last[0]}" cy="${last[1]}" r="2.7" fill="currentColor"/>`:''}</svg>`;
}
const pick=(k,active)=>`data-metric="${k}" aria-pressed="${active===k}"`;
function referenceText(k,v,ref){
  if(!valid(v)||!valid(ref.value))return '<span class="muted">暂无可比数据</span>';
  if(ref.goal)return `<b class="${v>=ref.value?'up':'down'}">${percent(v/ref.value)}</b> 达成`;
  if(v===ref.value)return '持平';
  return `<b class="${tone(v-ref.value)}">${v>ref.value?'高于':'低于'}参考</b>`;
}
function crossCheck(ctx){
  const {db,win,f}=ctx;
  if(!f.sku||f.sku==='编码待核'||canViews(f))return '';
  const scope={sku:f.sku},now=total(db,win.now,scope),prior=total(db,win.prev,scope);
  if(!valid(now.views))return '';
  return `<button class="crosscheck" data-sku-site>
    <b>${esc(f.sku)} 全站表现</b>
    <span>详情页浏览 ${count(prior?.views)} → ${count(now.views)}</span>
    <span>订单 ${count(prior?.orders)} → ${count(now.orders)}</span>
    <span>销售额 ${money(prior?.sales)} → ${money(now.sales)}</span>
    <strong>查看全站趋势 ›</strong></button>`;
}
function changeSummary(volume,price){
  if(!volume&&!price)return '两项影响均为零。';
  const major=Math.abs(volume)>=Math.abs(price)?'订单量':'客单价';
  if(!volume||!price)return `销售额变化来自${major}。`;
  if(volume*price>0)return `两项都在${volume>0?'增长':'下降'}，${major}的影响${Math.abs(volume)===Math.abs(price)?'与另一项相同':'更大'}。`;
  const loss=volume<0?'订单减少':'客单价下降';
  const gain=volume>0?'订单增加':'客单价上升';
  const pct=Math.round(Math.abs(Math.max(volume,price)/Math.min(volume,price))*1000)/10;
  return pct>100?`${gain}带来的增量超过了${loss}的影响。`:`${gain}抵消了${loss}造成的 ${pct}% 降幅。`;
}
function indicators(ctx){
  const {a,b,f,k,trend,refs}=ctx;
  const cards=selling.map(key=>{
    const ref=refs[key],v=a[key];
    return `<button class="tile" ${pick(key,k)}>
      <span class="title">${metricLabel(key,f)}<i></i></span>
      <span class="number">${metricFormat(key,v)}${spark(trend.slice(-12).map(p=>p?.[key]))}</span>
      <span class="comparison">环比 ${versus(key,v,b?.[key])}<span>上期 ${metricFormat(key,b?.[key])}</span></span>
      <span class="target">${ref.label} ${metricFormat(key,ref.value)}<span>${referenceText(key,v,ref)}</span></span>
    </button>`;
  }).join('');
  const keys=['sessions','cartRate','reachRate','finish','visitRate','views'].filter(key=>showFor(key,f));
  const strip=keys.map(key=>`<button ${pick(key,k)}><span>${names[key]}</span><strong>${metricFormat(key,a[key])}</strong>
    <small>${versus(key,a[key],b?.[key])}</small></button>`).join('');
  return `<div class="tiles">${cards}</div>${strip?`<div class="strip ${keys.length===1?'narrow':''}">${strip}</div>`:''}${crossCheck(ctx)}`;
}
function axisLabel(k,n){
  if(k in rates)return (n*100).toFixed(n<0.01?2:1)+'%';
  const prefix=['sales','avg'].includes(k)?'$':'';
  return prefix+(n>=10000?+(n/1000).toFixed(1)+'k':count(+n.toFixed(1)));
}
function lineChart(ctx){
  const {trend,win,db,f,k,plan,base}=ctx;
  const weeks=win.trend;
  const values=trend.map(o=>o?.[k]);
  const refs=weeks.map(w=>w?reference(db,[w],f,k,plan,base).value:null);
  const measured=values.filter(valid);
  if(!measured.length)return `<div class="missing">这个时段缺少${names[k]}数据，请换一个截止周。</div>`;
  const m=Math.max(...measured,...refs.filter(valid),k in rates ? .0001 : 1);
  const step=10**Math.floor(Math.log10(m/4));
  const max=Math.ceil(m/step/4)*step*4;
  const W=540,H=146,dx=W/weeks.length;
  const x=i=>dx*(i+.5);
  const y=v=>H-(v/max)*H;
  const coords=arr=>arr.map((n,i)=>valid(n)?[x(i),y(n)]:null);
  const path=lines(coords(values));
  const grid=[0,1,2,3,4].map(i=>`<div class="rule" style="bottom:${i*25}%"><span>${axisLabel(k,max*i/4)}</span></div>`).join('');
  const line=`<svg class="line" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#377cf0" stop-opacity=".16"/><stop offset="1" stop-color="#377cf0" stop-opacity="0"/></linearGradient></defs>
    ${values.every(valid)&&weeks.length>1?`<path d="${path} L${x(weeks.length-1)},${H} L${x(0)},${H} Z" fill="url(#shade)"/>`:''}
    <path d="${lines(coords(refs))}" stroke="#cc8b27" stroke-width="1.7" stroke-dasharray="5 4" fill="none" vector-effect="non-scaling-stroke"/>
    <path d="${path}" stroke="#2463db" stroke-width="2.5" fill="none" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>`;
  const dots=weeks.map((w,i)=>{
    if(!w)return '<span class="gap"></span>';
    const v=values[i],text=metricFormat(k,v),sel=win.now.includes(w);
    const tip=`${wk(w)} · ${range([w])}，${names[k]} ${text}，参考 ${metricFormat(k,refs[i])}`;
    return `<button class="hit ${sel?'now':''}" data-week="${w}" aria-label="${tip}">
      ${valid(v)?`<i style="bottom:${100*v/max}%"></i>`:''}
      <span class="week">${weeks.length<=12||i%2===1?wk(w):''}</span>
      <span class="tip" style="${i<3?'left:0':i>=weeks.length-3?'right:0':'left:50%;transform:translateX(-50%)'}">${wk(w)} · ${range([w])}<br>${names[k]} <b>${text}</b><br>参考 ${metricFormat(k,refs[i])}</span>
    </button>`;
  }).join('');
  return `<div class="chart"><div class="band" style="width:${100*win.now.length/weeks.length}%"></div>${grid}${line}<div class="columns">${dots}</div></div>`;
}
function rowButton(label,desc,val,attrs=''){
  const tag=attrs?'button':'div';
  return `<${tag} class="explain" ${attrs}><span><b>${esc(label)}</b><small>${esc(desc)}</small></span><strong>${val}${attrs?'<i>›</i>':''}</strong></${tag}>`;
}
function explain(ctx){
  const {a,b,k,dim,f,rows}=ctx;
  if(!b)return '<p class="missing">缺少完整上期。可查看当前数据和已有目标。</p>';
  const d=subtract(a[k],b[k]);
  if(!valid(d))return '<p class="missing">缺少可比数据或分母为零，不计算变化。</p>';
  const salesChange=separated(a,b);
  if(k==='sales'&&salesChange){
    const {volume,price}=salesChange;
    return `<p class="finding">${changeSummary(volume,price)}</p>`+rowButton('订单量影响',`${b.orders} → ${a.orders} 单`,delta('sales',volume),'data-metric="orders"')+
      rowButton('客单价影响',`${money(b.avg)} → ${money(a.avg)}`,delta('sales',price),'data-metric="avg"')+
      (f.band===undefined?`<button class="footlink" data-dim="band">低于 $1,000 销售额 ${delta('sales',a.regular-b.regular)}，$1,000 及以上 ${delta('sales',a.large-b.large)} ›</button>`:'<p>按上期客单价算订单量影响，再按本期订单量算客单价影响。</p>');
  }
  if(k in rates){
    const [n,den]=rates[k];
    return [n,den].map(x=>rowButton(names[x],`${count(b[x])} → ${count(a[x])}`,delta(x,subtract(a[x],b[x])),`data-metric="${x}"`)).join('')+
      `<p>${names[k]} = ${names[n]} ÷ ${names[den]}。${k==='finish'?'仅统计同次访问到达并完成的情况。':'访问行为可能重叠。'}</p>`;
  }
  if(k==='avg'&&f.band===undefined){
    const x=ratio(a.largeOrders,a.orders),y=ratio(b.largeOrders,b.orders);
    return rowButton('千元大单占订单比例',`${b.largeOrders} → ${a.largeOrders} 单`,delta('visitRate',subtract(x,y)),'data-dim="band"')+
      rowButton('千元大单销售额',`${money(b.large)} → ${money(a.large)}`,delta('sales',a.large-b.large),'data-dim="band"')+
      '<p>大单占比变化会影响整体客单价。展开价位，看订单集中在哪一档。</p>';
  }
  if(!dim)return '<p>已到当前维度的最细层级。下方可核对相关指标，或返回上层更换维度。</p>';
  const ranks=rows.filter(r=>valid(r.change)&&Math.abs(r.change)>1e-8).sort((x,y)=>x.change-y.change);
  const down=ranks.find(r=>r.change<0),up=ranks.findLast(r=>r.change>0);
  const move=(r,label)=>r?rowButton(r.label,label,delta(k,r.change),`data-drill="${esc(r.key)}"`):'';
  const note=k==='checkout'?'可直接进入结账。请结合当次结账完成率判断，不能仅凭到达量判断支付异常。':
    k==='orders'?'实物订单按首次进站页归属，可继续按商品或价位追查。':
    k==='views'?'包含站内跳转和 Top 300 之外的商品。':'此处比较各组与上期的变化。';
  return move(down,'减少最多')+move(up,'增加最多')+`<p>${dim?dimName(dim,k)+' · ':''}${note}</p>`;
}
function panel(ctx){
  const {win,f,k,a,b,refs}=ctx;
  const ref=refs[k],change=subtract(a[k],b?.[k]);
  const extra=ref.goal?`较${ref.label} ${delta(k,subtract(a[k],ref.value))}`:`${ref.label} ${metricFormat(k,ref.value)}`;
  const label=k==='sales'?'量价拆解':k in rates?'比率拆解':k==='avg'&&f.band===undefined?'客单结构':'变化最大的分组';
  const breakdownLabel=k==='sales'&&(!valid(a.avg)||!valid(b?.avg))?'销售额变化':!ctx.dim&&!selling.includes(k)&&!(k in rates)?'指标核对':label;
  return `<section class="trend pane">
    <div class="heading"><h2>${metricLabel(k,f)}趋势</h2><span class="legend"><i></i>每周实际${valid(ref.value)?`<i class="dashed"></i>${ref.goal?ref.label:'前 8 周均值'}`:''}</span></div>
    <div class="trendline"><strong>${metricFormat(k,a[k])}</strong> <span>上期 ${metricFormat(k,b?.[k])}</span> <span>${extra}</span></div>
    ${lineChart(ctx)}
    <p class="hint">${win.trend.length} 周趋势 · 浅蓝区域为所选周期，点击任一周查看当周明细。</p>
  </section>
  <section class="pane drivers">
    <div class="heading"><h2>${breakdownLabel}</h2><span class="change">环比 ${delta(k,change)}</span></div>
    ${explain(ctx)}
  </section>`;
}

function sideColumns(k,dim,f) {
  if(isTraffic(k))return unique(['sessions','addToCart','checkout','purchase','visitRate'].filter(m=>m!==k)).slice(0,4);
  const extra=productDims.includes(dim)&&canViews(f)?['views']:dim==='page'&&canTraffic(f)?['sessions']:[];
  const list=unique([...extra,'orders','sales','avg',...(dim==='brand'||dim==='sku'?['yield']:['share'])]);
  return list.filter(x=>x!==k&&(x!=='yield'||extra.includes('views'))).slice(0,4);
}
function ranked(rows,sort,dir,mode,search){
  const q=search.toLocaleLowerCase().trim();
  return rows.filter(r=>(!q||[r.label,r.key,r.owner].join(' ').toLocaleLowerCase().includes(q))&&
    (!mode||(mode==='neg'&&r.change<0)||(mode==='pos'&&r.change>0)||(mode==='under'&&r.short<0)||
    (mode==='noOrder'&&r.a.orders===0&&(r.a.views>0||r.a.sessions>0))||
    (mode==='lost'&&r.a.orders===0&&r.b?.orders>0))).sort((a,b)=>{
    if(a[sort]==null||b[sort]==null)return Number(a[sort]==null)-Number(b[sort]==null);
    const cmp=typeof a[sort]==='string'?a[sort].localeCompare(b[sort],'zh'):a[sort]-b[sort];
    return dir*cmp||((b.now||0)-(a.now||0))||a.label.localeCompare(b.label,'zh');
  });
}
function tableHead(ctx){
  const {dim,k}=ctx;
  if(!dim)return '';
  const link=key=>`<button data-dim="${key}" aria-pressed="${dim===key}">${dimName(key,k)}</button>`;
  const canEmpty=productDims.includes(dim)&&canViews(ctx.f)||['page','owner'].includes(dim)&&canTraffic(ctx.f);
  return `<div class="heading"><h2>拆解${metricLabel(k,ctx.f)}</h2>
    <button class="export" id="download">↓ 导出 CSV</button></div>
    <div class="toolbar">
      <div class="tabs" role="group" aria-label="拆解维度">${ctx.dims.map(link).join('')}</div>
      <div class="filters"><input type="search" id="search" placeholder="搜索${dimName(dim,k)}" aria-label="搜索分组">
        <select id="mode" aria-label="筛选明细">
        <option value="">全部明细</option><option value="neg">环比下降</option><option value="pos">环比增长</option><option value="under">低于目标或参考</option>
        ${!isTraffic(k)?'<option value="lost">上期有单，本期无单</option>':''}
        ${canEmpty?'<option value="noOrder">有流量未出单</option>':''}</select></div>
    </div><div id="grid"></div>`;
}
function grid(ctx,rows,sort,dir,limit){
  const {k,dim,db,a,f}=ctx;
  const aux=sideColumns(k,dim,f);
  const heads=[['label',dimName(dim,k)],['now','本期'],['before','上期'],['change','环比增减'],['short','目标 / 参考'],...aux.map(key=>[key,names[key]])];
  const heading=heads.map(([key,name])=>`<th aria-sort="${sort===key?(dir===1?'ascending':'descending'):'none'}"><button data-sort="${key}">${name} ${sort===key?(dir===1?'↑':'↓'):'↕'}</button></th>`).join('');
  const max=Math.max(1e-6,...rows.map(x=>Math.abs(x.change||0)));
  const body=rows.slice(0,limit).map((r,i)=>{
    const tag=dim==='page'?r.owner:dim==='sku'?r.brand:'';
    const ref=valid(r.ref.value)?`<span>${metricFormat(k,r.ref.value)}</span><small class="${tone(r.short)}">${r.ref.goal?'目标':'前 8 周'} ${valid(r.short)?signed(k,r.short):''}</small>`:'—';
    return `<tr data-drill="${esc(r.key)}">
      <td><button class="link" data-drill="${esc(r.key)}">${esc(r.label)} <i>›</i></button>${tag?`<small>${esc(tag)}</small>`:''}</td>
      <td><b>${metricFormat(k,r.now)}</b></td><td>${metricFormat(k,r.before)}</td>
      <td><b>${delta(k,r.change)}</b>${r.change?`<div class="track"><span class="${tone(r.change)}" style="width:${Math.abs(r.change)*100/max}%"></span></div>`:''}</td>
      <td>${ref}</td>
      ${aux.map(col=>`<td>${metricFormat(col,r[col])}${valid(r.b?.[col])?`<small>${delta(col,subtract(r[col],r.b[col]))}</small>`:''}</td>`).join('')}</tr>`;
  }).join('');
  const pending=ctx.rows.find(r=>r.key==='@unknown'||r.key==='品牌待核'||r.key==='编码待核');
  const notes=[];
  if(pending?.a.orders&&!isTraffic(k))notes.push(`${pending.label} ${pending.a.orders} 单，${money(pending.a.sales)}，已计入合计。`);
  if(productDims.includes(dim))notes.push('商品行分摊销售额，每组订单独立去重。');
  if(dim==='page'&&!isTraffic(k))notes.push('订单按首次入站归属。访问按当次入口统计。');
  if(isTraffic(k))notes.push('同次访问口径，未剔除异常流量。');
  if(k in rates||k==='avg')notes.push('各组的变化不能直接相加。');
  if(k==='views'||(productDims.includes(dim)&&canViews(f)))notes.push('详情页浏览覆盖全部商品。');
  return `<div class="gridnote"><span>共 ${rows.length} 项，点击名称继续拆解。小字为较上期增减，目标列小字为与目标或参考的差额。</span></div>
    <div class="scroll"><table><thead><tr>${heading}</tr></thead><tbody>${body||`<tr><td colspan="${heads.length}">没有符合条件的数据</td></tr>`}</tbody></table></div>
    ${limit<rows.length?`<button data-more class="more">再显示 ${Math.min(rows.length-limit,30)} 项</button>`:''}
    <p class="hint">${esc(notes.join(' '))}</p>`;
}
function terminal(ctx){
  const {a,b,k,f}=ctx;
  const keys=isTraffic(k)?['sessions','addToCart','cartRate','checkout','reachRate','reachedAndCompleted','finish','purchase','visitRate']:
    [...selling,'regular','large',...(canViews(f)?['views','yield']:[])];
  const insight=isTraffic(k)?'可逐项查看访问行为的趋势。各行统计范围可能重叠，无法从汇总表判断支付失败原因。':'已展示当前范围内可核对的指标。其他维度可通过上方路径返回。';
  return `<div class="heading"><h2>核对相关指标</h2><button id="download" class="export">↓ 导出 CSV</button></div><p class="hint">${insight}</p>
    <div class="scroll"><table><thead><tr><th>指标</th><th>本期</th><th>上期</th><th>增减</th><th>逐周趋势</th></tr></thead><tbody>
    ${keys.map(x=>`<tr><td>${['regular','large','yield'].includes(x)?names[x]:`<button class="link" data-metric="${x}">${metricLabel(x,f)} ›</button>`}</td>
      <td>${metricFormat(x,a[x])}</td><td>${metricFormat(x,b?.[x])}</td><td>${delta(x,subtract(a[x],b?.[x]))}</td><td>${spark(ctx.trend.map(v=>v?.[x]))}</td></tr>`).join('')}
    </tbody></table></div>`;
}
function exportRows(ctx,rows){
  const {db,k,dim,f,win,a,b}=ctx;
  const scope=['全站',...Object.entries(f).map(([d,key])=>pretty(db,d,key))].join(' / ');
  const windowText=ws=>ws.length?`${iso(ws[0])} ~ ${stamp(ws.at(-1),6)}`:'';
  const pre=[scope,windowText(win.now),windowText(win.prev)];
  const prefix=['范围','本期日期','上期日期'];
  if(!dim){
    const keys=Object.keys(names).filter(x=>valid(a[x])||valid(b?.[x]));
    return [[...prefix,'指标','本期','上期','差值'],...keys.map(x=>[...pre,names[x],a[x],b?.[x],subtract(a[x],b?.[x])])];
  }
  const extra=sideColumns(k,dim,f);
  return [[...prefix,dimName(dim,k),'分析指标','本期','上期','差值','比较标准','参考值','参考差额',
    ...extra.flatMap(x=>[names[x],'上期'+names[x]])],...rows.map(r=>[...pre,r.label,names[k],r.now,r.before,r.change,r.ref.label,r.ref.value,r.short,
    ...extra.flatMap(x=>[r[x],r.b?.[x]])])];
}

const optionsFor={'owner':['page'],'page':['type','band','brand'],'type':['brand','sku'],'band':['type','brand'],'brand':['sku','type'],'sku':['page','band']};
const metricKeys=[...selling,...visitKeys,...Object.keys(rates),'views'];
function context(db,weeks,state){
  const {end,plan,f}=state;
  let win=periods(weeks,end,state.span);
  if(!win.now.length){state.span=1;win=periods(weeks,end,1)}
  if(!metricKeys.includes(state.k)||!showFor(state.k,f))state.k='sales';
  const k=state.k,dims=availableDims(k,f);
  if(!dims.includes(state.dim)){
    const last=Object.keys(f).at(-1);
    const tries=optionsFor[last]||(['avg','orders'].includes(k)?['band']:k==='views'?['brand']:['page']);
    state.dim=tries.find(d=>dims.includes(d))||dims[0]||'';
  }
  const dim=state.dim;
  const a=total(db,win.now,f),b=total(db,win.prev,f),base=total(db,win.base,f);
  const refs=Object.fromEntries(metricKeys.map(key=>[key,reference(db,win.now,f,key,plan,base)]));
  const trend=win.trend.map(w=>w?total(db,[w],f):null);
  const rows=dim?breakdown(db,win,f,dim,k,plan):[];
  const brands=new Map();
  if(dim==='sku'){
    for(const w of unique([...win.now,...win.prev,...win.base]))for(const tx of db.products[w])for(const item of tx.items){
      if(!brands.has(item.sku))brands.set(item.sku,item.brand);
      else if(brands.get(item.sku)!==item.brand)brands.set(item.sku,'多个品牌');
    }
  }
  for(const r of rows){
    r.owner=dim==='page'?pretty(db,'owner',ownerOf(db,r.key)):'';
    r.brand=dim==='sku'?f.brand||brands.get(r.key):undefined;
    r.a.share=ratio(r.a.sales,a.sales);
    if(r.b)r.b.share=ratio(r.b.sales,b?.sales);
    Object.assign(r,r.a);
  }
  return {db,win,plan,f,k,dim,dims,a,b,base,refs,trend,rows};
}
function mount(db){
  const $=id=>document.getElementById(id);
  const weeks=Object.keys(db.weeks).sort((a,b)=>iso(a).localeCompare(iso(b)));
  if(!weeks.length||!db.products||!db.productViews)throw Error('Missing weekly data');
  const allowed={page:paths(db,{}),owner:unique(Object.values(db.owners)).sort().concat('@unassigned'),
    band:db.bands.map((_,i)=>String(i)),type:Object.keys(types),brand:new Set(),sku:new Set()};
  for(const orders of Object.values(db.products))for(const tx of orders)for(const x of tx.items){allowed.brand.add(x.brand);allowed.sku.add(x.sku)}
  for(const list of Object.values(db.productViews))for(const [brand,,sku] of list){allowed.brand.add(brand);allowed.sku.add(sku)}
  const opt=(key,label)=>`<option value="${esc(key)}">${esc(label)}</option>`;
  $('end').innerHTML=[...weeks].reverse().map(w=>opt(w,`${iso(w).slice(0,4)} ${wk(w)} · ${md(w,6)}`)).join('');
  $('owner').innerHTML=opt('','全部负责人')+allowed.owner.map(v=>opt(v,pretty(db,'owner',v))).join('');
  const fromUrl=()=>{
    const q=new URLSearchParams(location.search),f={};
    for(const [d,v] of q){
      if(!Object.hasOwn(allowed,d))continue;
      const list=allowed[d];
      if(list instanceof Set?list.has(v):list.includes(v))f[d]=v;
    }
    if(f.page&&f.owner&&ownerOf(db,f.page)!==f.owner)delete f.owner;
    const legacy=new Map([['price','band'],['landing','page'],['brand','brand']]);
    return {end:weeks.includes(q.get('end'))?q.get('end'):weeks.at(-1),
      span:[1,4,12].includes(+q.get('span'))?+q.get('span'):4,plan:q.get('plan')==='2'?2:1,
      k:q.get('metric')||'sales',dim:q.get('by')||legacy.get(q.get('tab'))||'',f};
  };
  let state=fromUrl(),ctx,sort,dir,mode,search,limit,filtered,restore;
  function save(method){
    if(location.protocol==='file:'||!method)return;
    const {end,span,k,dim,f,plan}=state;
    const q=new URLSearchParams({metric:k,span,plan});
    if(dim)q.set('by',dim);
    if(end!==weeks.at(-1)||location.search.includes('end='))q.set('end',end);
    for(const [key,val] of Object.entries(f))q.set(key,val);
    history[method](null,'','?'+q);
  }
  function header(){
    const {end,span,plan,f}=state;
    const {win}=ctx;
    $('period').textContent=`${range(win.now)}　对比 ${range(win.prev)}`;
    $('owner').value=f.owner||'';
    $('page').innerHTML=opt('','全部页面')+paths(db,{owner:f.owner}).map(p=>opt(p,pretty(db,'page',p))).join('');
    $('page').value=f.page||'';
    $('end').value=end;
    for(const btn of document.querySelectorAll('[data-span]')){
      btn.setAttribute('aria-pressed',+btn.dataset.span===span);
      btn.disabled=!periods(weeks,end,+btn.dataset.span).now.length;
    }
    for(const btn of document.querySelectorAll('[data-plan]'))btn.setAttribute('aria-pressed',+btn.dataset.plan===plan);
    const parts=Object.entries(f);
    $('path').innerHTML=`<button data-level="0" class="root">${parts.length?'全站':'全站概览'}</button>`+
      parts.map(([key,id],i)=>`<span class="sep">/</span><button data-level="${i+1}" title="${dimName(key,ctx.k)}">${esc(pretty(db,key,id))}</button>`).join('')+
      (parts.length?`<button class="back-one" data-level="${parts.length-1}">返回上层</button>`:'')+
      (restore?`<button data-restore class="back-one">回到 ${range(restore.now)}</button>`:'');
  }
  function refresh(){
    filtered=ranked(ctx.rows,sort,dir,mode,search);
    const old=$('grid').querySelector('.scroll')?.scrollLeft||0;
    $('grid').innerHTML=grid(ctx,filtered,sort,dir,limit);
    $('grid').querySelector('.scroll').scrollLeft=old;
    $('download').disabled=!filtered.length;
  }
  function render(method='pushState',area=''){
    ctx=context(db,weeks,state);
    header();
    $('indicators').innerHTML=indicators(ctx);
    $('focus').innerHTML=panel(ctx);
    const {dim,rows,k}=ctx;
    $('breakdown').innerHTML=dim?tableHead(ctx):terminal(ctx);
    mode=search='';limit=20;
    const negative=rows.some(r=>r.change<0);
    sort=negative?'change':'now';dir=negative?1:-1;
    if(dim)refresh();
    save(method);
    if(area==='top')window.scrollTo(0,0);
    else if(area)$(area).scrollIntoView({block:'start'});
  }
  function drill(key){
    const d=ctx.dim;
    if(!d||!ctx.rows.some(r=>r.key===key))return;
    state.f[d]=key;state.dim='';render('pushState','top');
  }
  function download(){
    const body=csvText(exportRows(ctx,filtered||[]));
    const url=URL.createObjectURL(new Blob([body],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');
    a.href=url;
    a.download=`LinkDolls-${names[state.k]}-${dimensions[ctx.dim]||'指标'}-${iso(state.end)}-${state.span}周.csv`;
    a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
  }
  $('owner').onchange=e=>{
    const owner=e.target.value;state.f=owner?{owner}:{};state.dim='';render();
  };
  $('page').onchange=e=>{
    const owner=state.f.owner;state.f=owner?{owner}:{};
    if(e.target.value)state.f.page=e.target.value;
    state.dim='';render();
  };
  $('end').onchange=e=>{state.end=e.target.value;restore=null;render()};
  $('breakdown').oninput=e=>{if(e.target.id==='search'){search=e.target.value;limit=20;refresh()}};
  $('breakdown').onchange=e=>{if(e.target.id==='mode'){mode=e.target.value;limit=20;refresh()}};
  const panelSettings=document.querySelector('.settings');
  document.addEventListener('click',e=>{
    if(!e.target.closest('.settings')||e.target.closest('[data-plan],a'))panelSettings.open=false;
    const el=e.target.closest('main button, main tr[data-drill]');
    if(!el)return;
    const d=el.dataset;
    if(el.id==='download')return download();
    if(d.drill!==undefined)return drill(d.drill);
    if(d.level!==undefined){
      const tree=Object.entries(state.f);
      if(+d.level===tree.length&&tree.length)return;
      state.f=Object.fromEntries(tree.slice(0,+d.level));state.dim=tree[+d.level]?.[0]||'';
      render('pushState','top');return;
    }
    if(d.sort){
      dir=sort===d.sort?-dir:(d.sort==='label'||d.sort==='short'?1:-1);sort=d.sort;limit=20;refresh();
      $('grid').querySelector(`[data-sort="${sort}"]`).focus({preventScroll:true});return;
    }
    if(d.more!==undefined){limit+=30;refresh();return}
    if(d.skuSite!==undefined&&state.f.sku){
      state.f={sku:state.f.sku};state.k='views';state.dim='';
      render('pushState','top');return;
    }
    if(d.metric){
      state.k=d.metric;state.dim='';
      render('pushState',el.closest('#breakdown')?'top':'');return;
    }
    if(d.dim){
      state.dim=d.dim;render('pushState',el.closest('#focus')?'breakdown':'');return;
    }
    if(d.span){state.span=+d.span;restore=null}
    else if(d.plan)state.plan=+d.plan;
    else if(d.week){
      if(!restore)restore={end:state.end,span:state.span,now:ctx.win.now};
      state.end=d.week;state.span=1;
    }else if(d.restore!==undefined&&restore){
      state.end=restore.end;state.span=restore.span;restore=null;
    }else return;
    render();
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape')panelSettings.open=false});
  window.addEventListener('popstate',()=>{state=fromUrl();restore=null;render(null)});
  render('replaceState');
  $('controls').hidden=$('loaded').hidden=false;
}
if(typeof module!=='undefined') {
  module.exports={collect,total,periods,calendarGoal,reference,separated,breakdown,csvText,availableDims,iso,stamp,metricFormat,canViews,canTraffic,paths,context,indicators,panel,grid,ranked,exportRows,terminal};
}else{
  const snapshot=document.getElementById('weekly-snapshot');
  const data=snapshot?Promise.resolve(JSON.parse(snapshot.textContent)):fetch('operations_data.json?v=2',{cache:'no-cache'}).then(res=>{
    if(!res.ok)throw Error('Weekly report unavailable');return res.json();
  });
  data.then(mount).catch(err=>{
    console.error(err);
    document.getElementById('period').textContent='本周数据加载失败，请刷新页面或查看云端更新状态。';
  });
}
