/* パーツの「いまの価格」と「自作の合計」の決め方。ここだけを直せば、次の3つのページに同じように効く。
   - compare-sheet(BTOと自作の価格比較)・record(収録モードの左右の情報):自作の合計
   - pc-sheet(PC構成シート):マザーボードと電源の目安の価格
   データは data/prices.json と data/self_build/prices.json(どちらも products と observations)。

   決め方
   - いまの価格(now):在庫の有無がはっきりした最新の日の、在庫ありの最安値。全体の最新日から21日より前の日は使わない
   - 古い価格(old):最後に在庫があった日の最安値
   - 相当品(候補がいくつかある部品):now のある候補の最安。1つもなければ old の最安
   - 型番の分からない電源:ワット数と80PLUSのグレードが、同じかそれ以上の電源の最安(tools/make_compare.py と同じ) */
(function(root){
'use strict';
const WINDOW=21*864e5, GRADES=['STANDARD','BRONZE','SILVER','GOLD','PLATINUM','TITANIUM'];

/* sets:価格データの配列。asOf:その日までのデータだけで決める(省くと全部) → {prod:{製品ID:{...,now,old}}, last:最新の日} */
function derive(sets,asOf){
  const prod={},obs=[];
  for(const d of sets)if(d){for(const p of d.products)prod[p.id]={...p,days:{}};for(const o of d.observations)if(!asOf||o.date<=asOf)obs.push(o);}
  let last='';
  for(const o of obs){if(o.date>last)last=o.date;const p=prod[o.id];if(p)(p.days[o.date]=p.days[o.date]||[]).push(o);}
  const tLast=new Date(last).getTime();
  const best=(os,date)=>{const ok=os.filter(o=>o.status==='購入可'&&o.price);if(!ok.length)return null;
    const b=ok.reduce((a,o)=>o.price<a.price?o:a);return {price:b.price,date,store:b.store,url:b.url,note:b.note,oname:b.name};};
  for(const id in prod){const p=prod[id],ds=Object.keys(p.days).sort().reverse();p.now=null;p.old=null;
    for(const d of ds){if(!p.days[d].some(o=>o.status!=='未確認'))continue;if(tLast-new Date(d).getTime()>WINDOW)break;p.now=best(p.days[d],d);break;}
    for(const d of ds){const b=best(p.days[d],d);if(b){p.old=b;break;}}}
  return {prod,last};
}
/* 部品の枠(slot)1つの価格。opt.manual:手入力の価格 {枠のキー:{price,…}}。opt.old:false なら古い価格を使わない */
function pick(slot,book,opt){
  const o=opt||{},m=o.manual&&o.manual[slot.key];
  if(m&&m.price>0)return {price:m.price,how:'manual',name:m.name||slot.label,store:m.store||'',date:m.date||'',url:m.url||''};
  if(slot.fixed!=null)return {price:slot.fixed,how:'fixed',name:slot.label,store:'',date:'',url:''};
  for(const how of o.old===false?['now']:['now','old']){let b=null;
    for(const id of slot.ids){const p=book.prod[id],x=p&&p[how];if(x&&(!b||x.price<b.price))b={...x,how,name:x.oname||p.name,id};}
    if(b)return b;}
  return null;
}
/* BTOの支払額:本体+比べるときの条件(送料・クーラー変更など) */
const optSum=b=>(b.options||[]).reduce((a,o)=>a+o.price,0);
const btoPrice=b=>b.price?b.price+optSum(b):null;
/* 自作の合計。opt.os:false なら OS を入れない → {sum, miss:[価格のない部品], old, man} */
function total(b,slots,book,opt){
  const r={sum:0,miss:[],old:0,man:0};
  for(const pt of b.parts){if(pt.category==='OS'&&opt&&opt.os===false)continue;
    const s=slots[pt.slot],x=s&&pick(s,book,opt);
    if(!x){r.miss.push(pt.category);continue;}
    r.sum+=x.price;if(x.how==='old')r.old++;if(x.how==='manual')r.man++;}
  return r;
}
const psuGrade=t=>{const u=String(t).toUpperCase();return /TITANIUM|チタン/.test(u)?'TITANIUM':/PLATINUM|プラチナ/.test(u)?'PLATINUM':/GOLD|ゴールド/.test(u)?'GOLD':/SILVER|シルバー/.test(u)?'SILVER':/BRONZE|ブロンズ/.test(u)?'BRONZE':null;};
/* 型番の分からない電源の候補 */
function psuIds(book,watt,grade){
  const g=GRADES.indexOf(grade);if(!(watt>0)||g<0)return [];
  return Object.values(book.prod).filter(p=>{if(p.category!=='電源')return false;const w=/(\d+)\s*W/.exec(p.capacity||'');
    return w&&+w[1]>=watt&&GRADES.findIndex(x=>(p.group||'').toUpperCase().includes(x))>=g;}).map(p=>p.id).sort();
}
root.DiyPrice={derive,pick,optSum,btoPrice,total,psuGrade,psuIds};
})(typeof window!=='undefined'?window:globalThis);
