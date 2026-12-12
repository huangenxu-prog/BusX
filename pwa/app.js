import {get,pages,stationRoutes,routeDetail,arrivals,vehicles,originReference,targetValid,targetKey,current,dateKey,validID,displaySourceStation} from "./api.js";
const screen=document.querySelector("#screen"),tabs=document.querySelector("#tabs"),dialog=document.querySelector("#picker"),sheet=document.querySelector("#picker-content");
const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const safe=x=>esc(x||"—");
const read=(k,defaultValue)=>{try{const x=JSON.parse(localStorage.getItem("busx-pwa-"+k));return Array.isArray(x)?x:defaultValue}catch{return defaultValue}};
function save(k,v){try{localStorage.setItem("busx-pwa-"+k,JSON.stringify(v));return true}catch{return false}}
const rememberedStation=()=>read("last-station",[]).find(s=>s&&validID(s.id)&&typeof s.name==="string")||null;
const state={tab:"home",view:"home",stack:[],nearby:[],station:null,rows:[],snapshots:new Map(),saved:read("stations",[]),rides:read("rides",[]),history:read("history",[]),message:"定位不到你",loading:false,fix:null,detail:null,group:null,selected:null,vehicle:null,origin:null,originError:false,search:"",results:null,searchError:false,locationDenied:false};
let generation=0,controller=new AbortController(),pollBusy=false,watch=null,searchTimer,gesture=null;
const newTask=()=>{controller.abort();controller=new AbortController();generation++;pollBusy=false;return {gen:generation,signal:controller.signal}};
const active=t=>t.gen===generation&&!t.signal.aborted;
const timeout=(fn,ms)=>setTimeout(fn,ms);
function button(label,fn,cls="link"){const b=document.createElement("button");b.className=cls;b.textContent=label;b.onclick=fn;return b}
const icon={home:'<path d="m3 10 9-7 9 7v10h-6v-6H9v6H3z"/>',search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',follow:'<path d="m12 3 2.8 5.8 6.4.9-4.6 4.5 1.1 6.3L12 17.5l-5.7 3 1.1-6.3-4.6-4.5 6.4-.9z"/>'};
const label={home:"首页",search:"查询",follow:"关注"};
const titleName=x=>{const m=String(x??"").match(/^([A-Za-z]*[0-9]+[A-Za-z]*)([（(].*)?$/);return m?m[1]+"路"+(m[2]||""):String(x??"")};
const orderRows=rows=>[...rows].sort((a,b)=>String(a.name).localeCompare(String(b.name),"zh-CN",{numeric:true})||String(a.segment_id).localeCompare(String(b.segment_id)));
function renderTabs(){tabs.hidden=state.stack.length>0;tabs.innerHTML=Object.keys(label).map(k=>'<button class="tab '+(state.tab===k?"active":"")+'" data-tab="'+k+'" aria-current="'+(state.tab===k?"page":"false")+'"><svg viewBox="0 0 24 24" aria-hidden="true">'+icon[k]+'</svg>'+label[k]+'</button>').join("");tabs.querySelectorAll("button").forEach(b=>b.onclick=()=>switchTab(b.dataset.tab))}
function header(title,tag="",home=false){return '<header class="header '+(home?"home-header":"")+'">'+(tag?'<div class="eyebrow">'+esc(tag)+'</div>':"")+'<h1 class="title">'+esc(title)+'</h1><div class="mark"></div><div class="seal" aria-hidden="true">绍<br>兴</div>'+(home?'<div class="header-row"><span class="pill">'+esc(state.station&&Number.isFinite(state.station.distance_m)?"离侬大概 "+Math.round(state.station.distance_m)+" 米":state.station?"已选站台":"等等噶")+'</span><button id="choose" class="link">换个车站 ›</button></div>':"")+'</header>'}
function subheader(t){return '<button class="back" id="back">‹ 返回</button>'+header(t)}
function bind(id,fn){const el=document.getElementById(id);if(el)el.onclick=fn}
function empty(t,action="",id="retry"){return '<div class="empty">'+esc(t)+(action?'<div><button class="link" id="'+id+'">'+esc(action)+'</button></div>':"")+'</div>'}
function fare(x){return x===null||x===undefined||x===""||x==="—"?"票价：勿接头":"票价："+String(x).replaceAll("元","块")+(String(x).includes("元")||String(x).includes("块")?"":"块")}
function metric(n,live=false,small=false){return '<div class="value '+(live?"live ":"")+(small?"small":"")+'">'+(Number.isInteger(n)?n+'<i>分钟</i>':'<span class="dash" aria-label="暂无数据"></span>')+'</div>'}
function card(r,stationID){const t={segment_id:r.segment_id,position:r.position,station_id:stationID};const k=targetKey(t);
 return '<button class="card" data-card="'+esc(k)+'"><div class="route">'+esc(titleName(r.name))+'</div><div class="destination"><span class="arrow">→</span><span>开往 '+safe(r.end_name)+'</span><span class="fare">'+esc(fare(r.fare))+'</span></div><div class="metrics" data-metrics="'+esc(k)+'"></div></button>'}
function updateMetrics(){
 for(const e of screen.querySelectorAll("[data-metrics]")){
  const k=e.dataset.metrics,r=state.rows.find(x=>targetKey({segment_id:x.segment_id,position:x.position,station_id:state.station?.id})===k)||detailRow();
  const m=current(state.snapshots.get(k)),live=m.kind==="live",historical=m.kind==="historical";
  e.innerHTML='<div><div class="metric-label"><span class="dot '+(live?"live":"")+'"></span>'+esc(m.status)+'</div>'+metric(m.minutes[0],live)+'</div><div><div class="metric-label">'+(historical?"参考下趟":"下一趟")+'</div>'+metric(m.minutes[1],false,true)+'</div><div class="schedule"><div><b>头班</b>'+safe(r?.first_time)+'</div><div><b>末班</b>'+safe(r?.last_time)+'</div></div>';
 }
 if(state.view==="detail"){
  const fresh=state.vehicle&&state.vehicle.expires>Date.now(),orders=fresh?state.vehicle.orders:[];
  for(const e of screen.querySelectorAll("[data-bus-order]"))e.textContent=orders.includes(Number(e.dataset.busOrder))?"公交车":"";
  const v=document.getElementById("vehicle-status");if(v)v.textContent=orders.length?"车来了实时车辆":"暂无有效车辆位置";
  const o=document.getElementById("origin-ref");if(o&&state.origin&&state.origin.date!==dateKey())o.textContent="参考日期已过期，请刷新";
 }
}
function renderHome(){
 screen.innerHTML=header(state.station?.name|| (state.loading?"正在看附近站台":state.locationDenied?"选择本站":"等定位"),"⌖ 本站",true)+
 (state.rows.length?'<div class="cards">'+state.rows.map(r=>card(r,state.station.id)).join("")+'</div>':empty(state.message,state.loading?"":state.station?"重新查询":"选择车站"))+
 (state.station?'<div class="status">'+esc(state.message)+' <button class="link" id="save-station">'+(isSavedStation(state.station.id)?"取消收藏本站":"收藏本站")+'</button></div>':"");
 bind("choose",showPicker);bind("retry",()=>state.station?reloadStation():showPicker());bind("save-station",()=>toggleStation(state.station));
 screen.querySelectorAll("[data-card]").forEach(b=>b.onclick=()=>{const r=state.rows.find(x=>targetKey({segment_id:x.segment_id,position:x.position,station_id:state.station.id})===b.dataset.card);if(r)openDetail(r.segment_id,displaySourceStation(r.source_station)||state.station.id,r.position)});
 updateMetrics();
}
function isSavedStation(id){return state.saved.some(s=>s.id===id)}
function toggleStation(s){if(!s||!validID(s.id))return;const next=isSavedStation(s.id)?state.saved.filter(x=>x.id!==s.id):[...state.saved,{id:s.id,name:s.name}];if(!save("stations",next)){alert("收藏未能保存，请检查浏览器存储权限");return}state.saved=next;render()}
function showPicker(){
 const all=[...new Map([...state.nearby,...state.saved,...(rememberedStation()?[rememberedStation()]:[])].filter(s=>s&&validID(s.id)).map(s=>[s.id,s])).values()];
 let request=0;
 sheet.innerHTML='<div class="sheet-title">换个车站 <button class="link" id="close-picker">关掉</button></div><button class="row" id="nearest">自动选择最近车站</button>'+all.map((s,i)=>'<button class="row" data-near="'+i+'">'+esc(s.name)+(Number.isFinite(s.distance_m)?'<span class="sub">大概 '+Math.round(s.distance_m)+' 米</span>':"")+(s.id===state.station?.id?" ✓":"")+'</button>').join("")+'<form class="search" id="station-search"><input id="station-query" type="search" autocomplete="off" placeholder="输入公交站名" aria-label="公交站名"><button class="link">查找</button></form><div id="station-results">'+(!all.length?empty("输入常坐的公交站名即可，不需要定位"):"")+'</div>';
 bind("close-picker",()=>dialog.close());bind("nearest",()=>{dialog.close();locate()});
 sheet.querySelectorAll("[data-near]").forEach(b=>b.onclick=()=>{dialog.close();openStation(all[Number(b.dataset.near)],true)});
 document.getElementById("station-search").onsubmit=async e=>{
  e.preventDefault();const q=document.getElementById("station-query").value.trim().slice(0,100),out=document.getElementById("station-results");if(!q){out.textContent="请输入站名";return}
  const n=++request;out.textContent="正在查找…";
  try{const data=await get("stations",{q,limit:50});if(!dialog.open||request!==n||!out.isConnected)return;
   if(!Array.isArray(data.items))throw Error("invalid stations");
   const rows=data.items.filter(x=>validID(x.id)&&typeof x.name==="string");
   out.innerHTML=rows.length?rows.map((s,i)=>'<button class="row" data-found="'+i+'">'+esc(s.name)+' ›</button>').join("")+(rows.length===50?'<p class="secondary">结果较多，请输入更完整的站名。</p>':""):empty("没找到车站，请换个站名");
   out.querySelectorAll("[data-found]").forEach(b=>b.onclick=()=>{dialog.close();openStation(rows[Number(b.dataset.found)],true)});
  }catch{if(dialog.open&&request===n&&out.isConnected)out.textContent="查找失败，请重试"}
 };
 if(!dialog.open)dialog.showModal();
}
async function loadNearby(fix,task){
 const r=await get("stops/nearby",{lat:fix.latitude.toFixed(4),lng:fix.longitude.toFixed(4),limit:10,radius:1500},task.signal);
 if(!Array.isArray(r.items))throw Error("invalid nearby");
 return r.items.filter(s=>validID(s.id)&&typeof s.name==="string"&&Number.isFinite(s.distance_m)&&s.distance_m>=0&&s.distance_m<=1500).sort((a,b)=>a.distance_m-b.distance_m)
}
function stopLocation(){if(watch!==null){navigator.geolocation?.clearWatch(watch);watch=null}}
function locationFallback(t,message,denied=false){
 if(!active(t))return;state.loading=false;state.locationDenied=denied;
 const last=rememberedStation();if(last){openStation(last,true);return}
 state.message=message;render();
}
function locate(){
 if(state.tab!=="home")switchTab("home",false);state.view="home";state.stack=[];const t=newTask();
 state.station=null;state.rows=[];state.snapshots.clear();state.nearby=[];state.loading=true;state.message="稍微等些，马上就好！";render();
 stopLocation();
 if(!navigator.geolocation){locationFallback(t,"不用定位，点下面选择车站即可",true);return}
 navigator.geolocation.getCurrentPosition(async p=>{
  if(!active(t))return;
  try{
   const f=p.coords;if(!Number.isFinite(f.latitude)||!Number.isFinite(f.longitude)||!Number.isFinite(f.accuracy)||f.accuracy<0||f.accuracy>1500||Date.now()-p.timestamp>180000)throw Error("invalid location");
   state.fix={latitude:f.latitude,longitude:f.longitude,accuracy:f.accuracy};state.nearby=await loadNearby(state.fix,t);
   if(!active(t))return;
   if(!state.nearby.length){locationFallback(t,"附近没有找到公交站，请选择车站");return}
   await openStation(state.nearby[0],true)
  }catch(e){locationFallback(t,"附近站台暂时查不到，请选择车站")}
 },e=>{locationFallback(t,e?.code===1?"不用定位，选择一次车站，以后打开直接看公交":"定位失败啦！也可以直接选择车站",e?.code===1)},{enableHighAccuracy:true,timeout:15000,maximumAge:0})
}
async function openStation(s,home=false){
 if(!validID(s?.id))return;
 if(home){state.tab="home";state.view="home";state.stack=[]}else{push("stop",{station:s});}
 const t=newTask();state.station=s;state.rows=[];state.snapshots.clear();state.loading=true;state.message="正在看本站公交";render();
 try{const data=await stationRoutes(s.id,t.signal);if(!active(t))return;
 state.station={...s,...data.station};const keys=new Set(),rows=[];
 for(const r of orderRows(data.items)){const k=targetKey({...r,station_id:s.id});if(!keys.has(k)){keys.add(k);rows.push(r)}}
 if(home){
  save("last-station",[{id:data.station.id,name:data.station.name}]);state.locationDenied=false;
  const u=new URL(location.href);u.searchParams.set("station",data.station.id);history.replaceState(history.state,"",u);
 }
 state.rows=rows;state.message=rows.length?"本站 "+new Set(rows.map(x=>x.line_id)).size+" 条线路 · 车来了":"车来了未返回本站线路";state.loading=false;render();await refresh()
 }catch(e){if(active(t)){state.loading=false;state.message="本站数据更新失败，请重试";render()}}
}
function renderStop(){
 screen.innerHTML=subheader(state.station?.name||"站点详情")+'<div class="status">'+esc(state.message)+' <button class="link" id="save-station">'+(isSavedStation(state.station?.id)?"取消收藏本站":"收藏本站")+'</button></div>'+
 (state.rows.length?'<div class="cards">'+state.rows.map(r=>card(r,state.station.id)).join("")+'</div>':empty(state.message,"重新查询"));
 bind("back",back);bind("save-station",()=>toggleStation(state.station));bind("retry",()=>reloadStation());
 screen.querySelectorAll("[data-card]").forEach(b=>b.onclick=()=>{const r=state.rows.find(x=>targetKey({...x,station_id:state.station.id})===b.dataset.card);if(r)openDetail(r.segment_id,displaySourceStation(r.source_station)||state.station.id,r.position)});
 updateMetrics()
}
function reloadStation(){const s=state.station;if(s)loadCurrentStation(s)}
async function loadCurrentStation(s){
 const t=newTask();state.rows=[];state.snapshots.clear();state.loading=true;state.message="正在看本站公交";render();
 try{const d=await stationRoutes(s.id,t.signal);if(!active(t))return;state.station={...s,...d.station};state.rows=orderRows(d.items);state.loading=false;state.message=state.rows.length?"本站公交 · 车来了":"车来了未返回本站线路";render();await refresh()}catch{if(active(t)){state.loading=false;state.message="本站数据更新失败";render()}}
}
function push(view,params){
 state.stack.push({view:state.view,station:state.station,rows:state.rows,detail:state.detail,group:state.group,selected:state.selected,origin:state.origin,message:state.message,results:state.results,search:state.search});
 state.view=view;Object.assign(state,params);history.pushState({busx:true,depth:state.stack.length},"");
}
function back(){if(state.stack.length)history.back();else switchTab(state.tab)}
function restore(){
 const old=state.stack.pop();if(!old)return;newTask();Object.assign(state,old);state.snapshots.clear();state.vehicle=null;render();if(state.view==="home"||state.view==="stop"||state.view==="detail")refresh();
}
window.addEventListener("popstate",()=>{if(state.stack.length)restore()});
function switchTab(tab,auto=true){
 if(state.stack.length)return;newTask();state.tab=tab;state.view=tab;state.snapshots.clear();render();
 if(tab==="home"&&auto){if(state.station)loadCurrentStation(state.station);else {const last=rememberedStation();if(last)openStation(last,true);else if(!state.locationDenied)locate();else render()}}
}
function renderSearch(){
 screen.innerHTML=header("查询")+'<form class="search" id="search-form"><input id="query" type="search" autocomplete="off" placeholder="公交线路、站点" value="'+esc(state.search)+'"><button class="link">查询</button></form>'+
 '<div id="search-results"></div>';
 document.getElementById("search-form").onsubmit=e=>{e.preventDefault();search(document.getElementById("query").value)};
 document.getElementById("query").oninput=e=>{state.search=e.target.value;clearTimeout(searchTimer);searchTimer=timeout(()=>{if(state.view==="search")search(state.search)},400)};
 renderResults()
}
function renderResults(){
 const e=document.getElementById("search-results");if(!e)return;
 if(state.searchError){e.innerHTML=empty("查询失败，请重试");return}
 if(!state.results){e.innerHTML=(state.history.length?'<h2 class="section">查询记录</h2><div class="search-history">'+state.history.map((x,i)=>'<button class="chip" data-history="'+i+'">'+esc(x)+'</button>').join("")+'</div>':"")+
 '<div class="cards"><button class="surface row" id="directory">绍兴公交线路 ›</button></div>';bind("directory",()=>search("",true));e.querySelectorAll("[data-history]").forEach(b=>b.onclick=()=>search(state.history[Number(b.dataset.history)]));return}
 const {lines,stops}=state.results;
 e.innerHTML=(lines.length?'<h2 class="section">公交线路</h2><div class="cards">'+lines.map((l,i)=>'<div class="surface"><button class="row" data-group="'+i+'"><strong>'+esc(titleName(l.name))+'</strong>'+ (l.segments||[]).map(s=>'<span class="sub">往 '+safe(s.end_name)+'</span>').join("")+'</button></div>').join("")+'</div>':"")+
 (stops.length?'<h2 class="section">公交站点</h2><div class="cards"><div class="surface">'+stops.map((s,i)=>'<button class="row" data-stop="'+i+'">'+esc(s.name)+' ›</button>').join("")+'</div></div>':"")+(!lines.length&&!stops.length?empty("哈哈哈，查不到"):"");
 e.querySelectorAll("[data-group]").forEach(b=>b.onclick=()=>openGroup(lines[Number(b.dataset.group)]));
 e.querySelectorAll("[data-stop]").forEach(b=>b.onclick=()=>openStation(stops[Number(b.dataset.stop)]));
}
async function search(q,directory=false){
 if(state.view!=="search")return;q=q.trim().slice(0,100);state.search=q;state.searchError=false;const t=newTask();
 const input=document.getElementById("query");if(input)input.value=q;
 if(!q&&!directory){state.results=null;renderResults();return}
 const e=document.getElementById("search-results");if(e)e.innerHTML=empty("正在查询…");
 try{const [lines,stops]=await Promise.all([pages("lines",{q,include_segments:1},t.signal),directory?Promise.resolve([]):pages("stations",{q},t.signal,20)]);
 if(!active(t))return;
 state.results={lines:lines.filter(x=>validID(x.id)),stops:stops.filter(x=>validID(x.id))};
 if(q){state.history=[q,...state.history.filter(x=>x!==q)].slice(0,15);save("history",state.history)}
 renderResults()
 }catch{if(active(t)){state.searchError=true;renderResults()}}
}
async function openGroup(l){
 push("group",{group:l});const t=newTask();render();
 try{const r=await get("lines/"+l.id,[],t.signal);if(!active(t))return;if(r.line?.id!==l.id||!Array.isArray(r.segments))throw Error("line mismatch");state.group={...r.line,segments:r.segments};render()}catch{if(active(t)){state.group={...l,error:true};render()}}
}
function renderGroup(){
 const g=state.group;screen.innerHTML=subheader(titleName(g?.name||"公交线路"))+(g?.error?empty("线路数据更新失败"):"")+
 '<div class="cards">'+(g?.segments||[]).map((s,i)=>'<button class="surface row" data-dir="'+i+'"><strong>往 '+safe(s.end_name)+'</strong><span class="sub">'+safe(s.start_name)+' → '+safe(s.end_name)+'</span><span class="secondary">头班 '+safe(s.first_time)+'　末班 '+safe(s.last_time)+'　'+esc(fare(s.fare))+'</span></button>').join("")+'</div>';
 bind("back",back);screen.querySelectorAll("[data-dir]").forEach(b=>b.onclick=()=>openDetail(g.segments[Number(b.dataset.dir)].id))
}
function detailRow(){const d=state.detail?.segment;return d?{...d,segment_id:d.id,position:state.selected?.position,name:d.line_name}:null}
function rideKey(t){return targetKey(t)}
function isSavedRide(t){return t&&state.rides.some(x=>rideKey(x)===rideKey(t))}
function toggleRide(){
 const d=state.detail?.segment,t=state.selected;if(!d||!targetValid(t))return;
 const ride={...t,name:d.line_name,end_name:d.end_name,station_name:state.detail.stations.find(x=>x.position===t.position)?.name};
 const next=isSavedRide(t)?state.rides.filter(x=>rideKey(x)!==rideKey(t)):[...state.rides,ride];
 if(!save("rides",next)){alert("关注未能保存");return}state.rides=next;render()
}
async function openDetail(id,station,position){
 push("detail",{detail:null,selected:null,origin:null,originError:false,message:"正在查询线路…"});await loadDetail(id,station,position)
}
async function loadDetail(id,station,position){
 const t=newTask();state.detail=null;state.selected=null;state.vehicle=null;state.origin=null;state.originError=false;state.snapshots.clear();render();
 try{const r=await routeDetail(id,t.signal);if(!active(t))return;
 state.detail=r;const s=r.stations.find(x=>x.station_id===station&&x.position===position)||(!station?r.stations[0]:null);
 state.selected=s?{segment_id:id,position:s.position,station_id:s.station_id}:null;
 state.message=station&&!s?"原乘车站台已变更，请重新选择":r.stations.length?"":"线路站序尚未覆盖";
 render();await refresh()
 }catch{if(active(t)){state.message="线路数据不可用，可能已下架";render()}}
}
function renderDetail(){
 const r=state.detail,d=r?.segment;
 if(!d){screen.innerHTML=subheader("公交线路")+empty(state.message||"正在查询");bind("back",back);return}
 const t=state.selected,s=r.stations.find(x=>x.position===t?.position);
 screen.innerHTML=subheader(titleName(d.line_name))+'<div class="cards"><div class="surface"><div class="route-summary"><strong>往 '+safe(d.end_name)+'</strong><span class="fare">'+esc(fare(d.fare))+'</span></div><div class="sub">始发站：'+safe(d.start_name)+'</div><div class="secondary">头班 '+safe(d.first_time)+'　末班 '+safe(d.last_time)+'</div><button id="reverse" class="link" '+(!validID(d.reverse_segment_id)?"hidden":"")+'>换个方向 ›</button></div>'+
 (t?'<div class="surface"><div class="route-summary"><strong>'+safe(s?.name)+'</strong><button id="save-ride" class="link">'+(isSavedRide(t)?"取消关注":"☆ 关注")+'</button></div><div class="metrics" data-metrics="'+esc(targetKey(t))+'"></div></div>':empty(state.message||"请选择乘车站"))+
 '<div class="surface"><strong>途经站台（共 '+r.stations.length+' 站）</strong><div class="secondary" id="vehicle-status">暂无有效车辆位置</div><ol class="station-list">'+r.stations.map((s,i)=>'<li><button class="row '+(t?.position===s.position?"selected":"")+'" data-position="'+i+'">'+s.position+'　'+esc(s.name)+'<span class="bus" data-bus-order="'+s.position+'"></span></button></li>').join("")+'</ol></div>'+
 (r.stations.length?'<div class="surface"><strong>始发时间参考</strong><div id="origin-ref">'+originMarkup()+'</div></div>':"")+'</div>';
 bind("back",back);bind("save-ride",toggleRide);bind("reverse",()=>loadDetail(d.reverse_segment_id));screen.querySelectorAll("[data-position]").forEach(b=>b.onclick=()=>{const x=r.stations[Number(b.dataset.position)];if(!x)return;newTask();state.selected={segment_id:d.id,position:x.position,station_id:x.station_id};state.snapshots.clear();state.vehicle=null;render();refresh()});updateMetrics()
}
function originMarkup(){return state.origin&&state.origin.date===dateKey()?'<p class="secondary">历史参考 · 来源 '+esc(state.origin.sourceDate)+' · 非实时／非当日正式时刻表</p><div class="clock-grid">'+state.origin.clocks.map(x=>'<span>'+esc(x)+'</span>').join("")+'</div>': '<p class="secondary">'+(state.originError?"参考数据更新失败":"暂无始发时间参考")+'</p>'}
function renderFollow(){
 const stations=state.saved.filter(s=>validID(s.id)),rides=state.rides.filter(targetValid);
 screen.innerHTML=header("关注")+(stations.length?'<h2 class="section">收藏站台</h2><div class="cards"><div class="surface">'+stations.map((s,i)=>'<div class="row saved-actions"><button data-saved="'+i+'">'+esc(s.name)+' ›</button><button class="link" data-unsave="'+i+'">取消收藏</button></div>').join("")+'</div></div>':"")+
 (rides.length?'<h2 class="section">关注公交</h2><div class="cards">'+rides.map((r,i)=>'<div class="surface saved-actions"><button data-ride="'+i+'"><strong>'+esc(titleName(r.name))+'</strong><span class="sub">往 '+safe(r.end_name)+'</span><span class="secondary">乘车站：'+safe(r.station_name)+'</span></button><button class="link" data-unride="'+i+'">取消关注</button></div>').join("")+'</div>':"")+
 (!stations.length&&!rides.length?empty("暂无关注公交，选择乘车站和方向后添加关注","去查询","go-search"):"");
 bind("go-search",()=>switchTab("search"));screen.querySelectorAll("[data-saved]").forEach(b=>b.onclick=()=>openStation(stations[Number(b.dataset.saved)]));
 screen.querySelectorAll("[data-unsave]").forEach(b=>b.onclick=()=>toggleStation(stations[Number(b.dataset.unsave)]));
 screen.querySelectorAll("[data-ride]").forEach(b=>b.onclick=()=>{const r=rides[Number(b.dataset.ride)];openDetail(r.segment_id,r.station_id,r.position)});
 screen.querySelectorAll("[data-unride]").forEach(b=>b.onclick=()=>{const r=rides[Number(b.dataset.unride)],next=state.rides.filter(x=>rideKey(x)!==rideKey(r));if(save("rides",next)){state.rides=next;render()}else alert("取消关注失败")})
}
function render(){renderTabs();({home:renderHome,search:renderSearch,follow:renderFollow,stop:renderStop,detail:renderDetail,group:renderGroup}[state.view]||renderHome)()}
async function refresh(){
 if(document.hidden||pollBusy||!navigator.onLine)return;
 if(!["home","stop","detail"].includes(state.view))return;
 const t={gen:generation,signal:controller.signal};pollBusy=true;
 const targets=state.view==="detail"?(targetValid(state.selected)?[state.selected]:[]):state.rows.map(r=>({segment_id:r.segment_id,position:r.position,station_id:state.station?.id,source_station:r.source_station})).filter(targetValid);
 try{
  for(let i=0;i<targets.length;i+=5){
   if(!active(t)||document.hidden)return;
   const batch=targets.slice(i,i+5);try{const data=await arrivals(batch,t.signal);if(!active(t)||document.hidden)return;batch.forEach((x,j)=>state.snapshots.set(targetKey(x),data[j]))}
   catch{if(!active(t))return;batch.forEach(x=>state.snapshots.delete(targetKey(x)))}
   updateMetrics()
  }
  if(state.view==="detail"&&state.detail?.stations.length){
   const d=state.detail,first=d.stations[0],id=d.segment.id;
   const [v,o]=await Promise.allSettled([vehicles(id,d.stations.length,t.signal),originReference({segment_id:id,position:1,station_id:first.station_id},t.signal)]);
   if(!active(t)||document.hidden)return;
   state.vehicle=v.status==="fulfilled"?v.value:null;state.origin=o.status==="fulfilled"?o.value:null;state.originError=o.status==="rejected";
   const e=document.getElementById("origin-ref");if(e)e.innerHTML=originMarkup();updateMetrics()
  }
 }finally{if(active(t))pollBusy=false}
}
screen.addEventListener("touchstart",e=>{gesture=screen.scrollTop===0?e.touches[0].clientY:null},{passive:true});
screen.addEventListener("touchend",e=>{if(gesture!==null&&e.changedTouches[0].clientY-gesture>70&&["home","stop","detail"].includes(state.view)){if(state.view==="detail"){state.snapshots.clear();state.vehicle=null;refresh()}else if(state.station)reloadStation();else locate()}gesture=null},{passive:true});
document.addEventListener("visibilitychange",()=>{if(document.hidden){newTask();state.snapshots.clear();state.vehicle=null;updateMetrics()}else{state.snapshots.clear();state.vehicle=null;updateMetrics();if(state.view==="home"&&!state.station&&!state.locationDenied)startHome();else if(state.view==="home"&&state.station&&!state.rows.length)reloadStation();else refresh()}});
window.addEventListener("offline",()=>{newTask();state.snapshots.clear();state.vehicle=null;updateMetrics();if(!state.rows.length&&state.view==="home"){state.message="网络未连接，请检查网络";render()}});
window.addEventListener("online",()=>{if(state.view==="home"&&!state.station&&!state.locationDenied)startHome();else if(state.view==="home"&&state.station&&!state.rows.length)reloadStation();else refresh()});
setInterval(updateMetrics,1000);setInterval(refresh,20000);
if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
function startHome(){
 const id=new URL(location.href).searchParams.get("station"),last=rememberedStation();
 if(validID(id)){openStation(last?.id===id?last:{id,name:"正在查询本站"},true);return}
 if(last){openStation(last,true);return}
 if(!state.locationDenied)locate();
}
render();startHome();
