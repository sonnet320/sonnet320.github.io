'use strict';
const $=id=>document.getElementById(id), frame=$('pc-sheet');
/* parts from the price page (?parts=) and fans from the ranking page (?fans=) go on to the sheet below */
(()=>{const q=new URLSearchParams(location.search),next=new URLSearchParams(),ok=v=>typeof v==='string'&&/^[a-z0-9:,-]{1,800}$/.test(v);
  for(const k of ['parts','fans'])if(ok(q.get(k)))next.set(k,q.get(k));
  if([...next].length){frame.src='pc-sheet/?'+next.toString();try{history.replaceState(null,'',location.pathname+'#sheet');}catch{}}})();
const tiers={20:'20万円以下',30:'30万円以下',40:'40万円以下',plus:'40万円以上'};
let config=null,selected=null,currentTier='all',sheetReady=false,resultSequence=0,loadingBuild=false;
const cache=new Map(),pending=new Map();
const canLoadBuild=p=>!!p&&typeof p.preset==='string'&&p.preset.length>0;
const node=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n;};
function safeURL(value){try{const u=new URL(value,location.href);return ['https:','http:'].includes(u.protocol)?u:null;}catch{return null;}}
function localURL(value){const u=safeURL(value);if(!u||u.origin!==location.origin)throw new Error('構成と計算結果は同じサイト内に置いてください。');return u.href;}
async function getJSON(path){const u=localURL(path);if(!cache.has(u))cache.set(u,fetch(u).then(r=>{if(!r.ok)throw new Error('ファイルを読み込めません（HTTP '+r.status+'）：'+new URL(u).pathname);return r.json();}).catch(e=>{cache.delete(u);throw e;}));return cache.get(u);}
function send(type,payload={}){frame.contentWindow.postMessage({channel:'pc-sheet',version:1,type,...payload},location.origin);}
function request(type,payload){return new Promise((resolve,reject)=>{const id=crypto.randomUUID?.()||String(Date.now());const timer=setTimeout(()=>{pending.delete(id);reject(new Error('シートへの読み込みが完了しませんでした。シートを開き直してください。'));},15000);pending.set(id,{resolve,reject,timer});send(type,{...payload,requestId:id});});}
window.addEventListener('message',e=>{
  const d=e.data;if(e.source!==frame.contentWindow||e.origin!==location.origin||!d||d.channel!=='pc-sheet'||d.version!==1)return;
  if(d.type==='ready'){sheetReady=true;const mv=/^sheet-v(\d+)/.exec(d.model||'');if(mv)document.querySelector('#sheet-title .version').textContent='v'+mv[1];$('sheet-status').textContent='変更内容はこのブラウザに保存';if(selected&&!loadingBuild)$('load-build').disabled=!canLoadBuild(selected);send('request-height');}
  if(d.type==='height'&&Number.isFinite(d.height)&&d.height>0){frame.dataset.contentHeight=String(Math.min(50000,d.height));resizeFrame();}
  if(d.requestId&&pending.has(d.requestId)){const p=pending.get(d.requestId);clearTimeout(p.timer);pending.delete(d.requestId);if(d.type==='error')p.reject(new Error(d.message));else p.resolve(d);}
  else if(d.type==='error'){$('sheet-status').textContent=d.message;}
});
const mobile=matchMedia('(max-width:899px)');
function resizeFrame(){frame.style.height=mobile.matches?(frame.dataset.contentHeight||1800)+'px':'';}
mobile.addEventListener('change',()=>{resizeFrame();send('request-height');});
frame.addEventListener('load',()=>send('request-height'));
if('IntersectionObserver'in window)new IntersectionObserver(entries=>{send('visibility',{visible:entries[0].isIntersecting});},{rootMargin:'200px'}).observe(frame);
function displayLink(id,url,label){const a=$(id),u=safeURL(url);a.hidden=!url||!u;if(u){a.href=u.href;if(label)a.textContent=label;}}
function tierOf(p){if(Number.isFinite(p.price)&&p.price>0)return p.price<=200000?'20':p.price<=300000?'30':p.price<=400000?'40':'plus';return String(p.tier);}
/* sold out (config.json の soldOut に確認した日付): the card and the result say so; the date is shown because stock can come back */
const soldOutText=p=>/^\d{4}-\d{2}-\d{2}$/.test(p.soldOut||'')?'在庫切れ('+p.soldOut+' 確認)':'';
function renderCards(){
  const list=$('product-list');list.replaceChildren();
  const products=config.products.filter(p=>currentTier==='all'||tierOf(p)===currentTier);
  $('card-count').textContent=products.length+'件の構成'+(products.every(p=>p.sample)?' · 表示サンプル':'');
  for(const p of products){
    const out=soldOutText(p),b=node('button','product-card'+(out?' sold-out':''));b.type='button';b.dataset.id=p.id;b.setAttribute('aria-pressed',String(selected?.id===p.id));
    b.setAttribute('aria-label',p.name+(out?'('+out+')':'')+'の計算結果を見る');
    const top=node('div','card-top');top.append(node('span','tier-badge tier-'+tierOf(p),tiers[tierOf(p)]||'価格未登録'),node('span','sample-label',p.sample?p.model:p.pr?'PR':''));if(out)top.lastChild.before(node('span','soldout-badge','在庫切れ'));b.append(top,node('h3','',p.name),node('p','card-shop',p.shop+(p.sample?'':' · '+p.model)));
    const dl=node('dl','card-specs');for(const [k,v]of [['CPU',p.cpu],['GPU',p.gpu],['RAM',p.memory],['SSD',p.ssd]])dl.append(node('dt','',k),node('dd','',v));b.append(dl);
    const bottom=node('div','card-bottom');bottom.append(node('span','price',p.price?'¥'+p.price.toLocaleString('ja-JP'):'価格未登録'),node('span','select-label',selected?.id===p.id?'選択中':'結果を見る'));b.append(bottom);
    if(out)b.append(node('p','soldout-note',out+'。再入荷したときに、価格や構成が変わることがあります。'));
    // a price that went up: the earlier price under the current one
    if(p.price&&p.priceBefore>0&&p.priceBefore<p.price)b.append(node('p','price-before','値上がり前 ¥'+p.priceBefore.toLocaleString('ja-JP')+(p.priceBeforeDate?'('+p.priceBeforeDate+'時点)':'')));
    if(p.price&&p.priceDate)b.append(node('p','price-date',p.priceDate+'時点・'+(p.priceTaxConfirmed===false?'税込区分未確認':'税込')+(p.priceNote?' · '+p.priceNote:'')));
    if(p.genericCase)b.append(node('p','generic-note','目安（汎用ケースで計算）'));
    b.addEventListener('click',()=>selectProduct(p));list.append(b);
  }
  if(!products.length)list.append(node('p','', 'この価格帯の商品はまだ掲載されていません。'));
}
function showTemp(id,value){const n=$(id);n.replaceChildren();if(Number.isFinite(value))n.append(document.createTextNode(value.toFixed(1)),node('small','','°C'));else n.textContent='—';}
async function selectProduct(p){
  selected=p;document.querySelector('.saved-tag').textContent='冷却結果は未計算';const seq=++resultSequence;renderCards();$('result-title').textContent=p.name;
  $('result-subtitle').textContent=p.cpu+' / '+p.gpu+(soldOutText(p)?' · '+soldOutText(p):'');
  $('result-error').hidden=true;$('result-image').hidden=true;$('result-placeholder').hidden=false;$('result-placeholder').textContent='計算結果を読み込み中';
  ['temp-cpu','temp-gpu','temp-vrm','result-grade'].forEach(id=>$(id).textContent='—');$('result-conditions').replaceChildren();
  $('load-build').disabled=!sheetReady||loadingBuild||!canLoadBuild(p);$('load-build').textContent=canLoadBuild(p)?'上のシートで詳しく見る':'構成データがありません';$('load-status').textContent='';
  $('case-note').textContent=(p.genericCase?'目安（汎用ケースで計算）':'ケース：'+p.case)+(p.simulationNote?' / '+p.simulationNote:'');
  // an affiliate link is marked PR (rel sponsored); without one, the product page itself is linked without the mark
  const aff=!!p.affiliateUrl, shop=safeURL(p.affiliateUrl||p.url||''), sl=$('shop-link');
  sl.hidden=!shop||p.sample;if(shop)sl.href=shop.href;sl.rel=aff?'noopener noreferrer sponsored':'noopener noreferrer';$('shop-pr').hidden=!aff;
  try{
    const r=await getJSON(p.result);if(seq!==resultSequence)return;
    if(r.presetId&&r.presetId!==p.id)throw new Error('この構成と計算結果が一致していません。');
    if(r.status==='not_computed'){$('result-placeholder').textContent='冷却結果は未計算です。';const dl=$('result-conditions');dl.append(node('dt','','計算状態'),node('dd','',r.note||p.simulationNote||'計算入力が未確認です。'));for(const [label,value] of [['CPUクーラー',p.cooler],['電源',p.psu],['ケース',p.case],['ケースファン',p.caseFans],['セール・期限',p.saleNote],['在庫・納期・備考',p.availabilityNote],['情報の取得元',p.informationSource]])if(value)dl.append(node('dt','',label),node('dd','',value));return;}
    if(!r.evaluation)throw new Error('計算結果がまだ登録されていません。');
    document.querySelector('.saved-tag').textContent='計算済み · 2D';const e=r.evaluation;showTemp('temp-cpu',e.cpu);showTemp('temp-gpu',e.gpu);showTemp('temp-vrm',e.vrm);
    $('result-grade').textContent=e.grade?(e.grade+' · '+e.score+'点'):'評価なし';
    const c=r.conditions||{};const dl=$('result-conditions');
    for(const [k,v]of [['室温',c.room+'°C'],['負荷',(c.cpuMode==='game'?'CPU ゲーム時(約'+Math.round(c.cpuPower)+'W)':c.cpuMode==='enc'?'CPU 動画の書き出し(約'+Math.round(c.cpuPower)+'W)':'CPU '+c.cpuLoad+'%')+' / GPU '+c.gpuLoad+'%'],['ケースファン回転数',c.fanRpm+'%'],...(Number.isFinite(e.cpuFanRpm)?[['CPUクーラーファン回転数','約'+e.cpuFanRpm.toLocaleString()+'rpm · '+e.cpuFan+'%(温度に合わせた自動・目安)']]:[]),...(Number.isFinite(e.gpuFan)?[['GPUファン回転数',(Number.isFinite(e.gpuFanRpm)?'約'+e.gpuFanRpm.toLocaleString()+'rpm'+(e.gpuFanRpmEst?'(目安)':'')+' · ':'')+e.gpuFan+'%'+(e.gpuFanMode==='manual'?'(手動)':'(温度に合わせた自動)')]]:[]),...(e.noise&&Number.isFinite(e.noise.total)?[['PCの騒音(推定)','約'+e.noise.total.toFixed(0)+' dBA(机の上・約50cmで約'+Math.round(e.noise.total+6)+')· '+e.noise.example+(Number.isFinite(e.noise.max)?' / 全ファン最大回転で約'+e.noise.max.toFixed(0)+' dBA(約50cmで約'+Math.round(e.noise.max+6)+')· '+e.noise.maxExample:'')+'(メーカー公称と同じ基準の目安)']]:[]),['計算条件','2D · '+(r.calculation?.gridMm||5)+'mm格子 / '+r.simulatedSeconds+'秒'],['計算日',r.computedAt?.slice(0,10)||'未登録']])dl.append(node('dt','',k),node('dd','',v));
    const img=r.image;if(typeof img==='string'&&(/^data:image\/(png|jpeg);base64,/.test(img)||safeURL(img)?.origin===location.origin)){
      const image=$('result-image');image.onload=()=>{if(seq===resultSequence){image.hidden=false;$('result-placeholder').hidden=true;}};image.onerror=()=>{$('result-placeholder').textContent='図を読み込めませんでした。温度は上の計算条件による結果です。';};image.src=img;image.alt=p.name+'：2Dで計算した空気の流れと温度分布';
    }else $('result-placeholder').textContent='エアフロー図が未登録です。';
  }catch(e){if(seq!==resultSequence)return;$('result-placeholder').textContent='計算結果を表示できません';$('result-error').textContent=e.message+' 上のシートに読み込んで確認できます。';$('result-error').hidden=false;}
}
document.querySelectorAll('[data-tier]').forEach(b=>b.addEventListener('click',()=>{
  currentTier=b.dataset.tier;document.querySelectorAll('[data-tier]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));renderCards();
  const visible=config.products.filter(p=>currentTier==='all'||tierOf(p)===currentTier);if(visible.length&&!visible.some(p=>p.id===selected?.id))selectProduct(visible[0]);
}));
$('load-build').addEventListener('click',async()=>{
  if(!selected||!sheetReady||loadingBuild||!canLoadBuild(selected))return;loadingBuild=true;$('load-build').disabled=true;const p=selected;$('load-status').textContent='構成をシートに読み込んでいます…';
  try{const data=await getJSON(p.preset);await request('load-config',{config:data});$('load-status').textContent=p.name+'を読み込みました。';$('sheet').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'instant':'smooth'});}
  catch(e){$('load-status').textContent=e.message;}finally{loadingBuild=false;$('load-build').disabled=!sheetReady||!canLoadBuild(selected);}
});
(async()=>{
  try{
    config=await getJSON('config.json');if(!Array.isArray(config.products))throw new Error('構成一覧の形式が違います。');
    $('site-name').textContent=config.siteName;$('footer-name').textContent=config.siteName;document.title=config.sheetName+' | '+config.siteName;
    $('menu').replaceChildren();for(const item of config.menu||[]){if(!/^#[a-zA-Z][\w-]*$/.test(item.href)&&!/^[a-z0-9-]+\/$/.test(item.href))continue;const a=node('a','',item.label);a.href=item.href;if(item.href==='#sheet')a.setAttribute('aria-current','page');$('menu').append(a);}
    displayLink('channel-link',config.channelUrl);displayLink('contact-link',config.contactUrl);
    $('sample-notice').hidden=!config.products.some(p=>p.sample);renderCards();if(config.products.length)selectProduct(config.products[0]);
  }catch(e){$('card-count').textContent='一覧を読み込めませんでした';$('catalog-error').textContent=e.message+' 公開後のURL、またはローカルサーバーから開いてください。';$('catalog-error').hidden=false;}
})();


