// Exact existing BusX API contract. No prediction algorithm in the browser.
export const validID = id => typeof id === "string" && /^2026[A-Za-z0-9_-]+$/.test(id) && id.length<=120;
export const targetKey = t => [t.segment_id,t.position,t.station_id].join(",");
export const chinaDate = (ms=Date.now()) => new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(ms)).filter(x=>x.type!=="literal").reduce((a,x)=>(a[x.type]=x.value,a),{});
export function dateKey(ms=Date.now()){const d=chinaDate(ms);return [d.year,d.month,d.day].join("-")}
export function targetValid(t){return t&&validID(t.segment_id)&&validID(t.station_id)&&Number.isInteger(t.position)&&t.position>=1&&t.position<=998}
export async function get(path,params=[],signal,source="busx"){
 const url=new URL("/"+source+"/v1/"+path,location.origin);
 for(const [k,v] of Array.isArray(params)?params:Object.entries(params))url.searchParams.append(k,String(v));
 const ctrl=new AbortController(),cancel=()=>ctrl.abort();
 if(signal?.aborted)throw new Error("cancelled");
 signal?.addEventListener("abort",cancel,{once:true});
 const timer=setTimeout(cancel,source==="transit"?7000:15000);
 try{const r=await fetch(url,{cache:"no-store",credentials:"same-origin",redirect:"error",signal:ctrl.signal,headers:{Accept:"application/json"}});
 if(!r.ok)throw new Error("HTTP "+r.status);return await r.json()}
 finally{clearTimeout(timer);signal?.removeEventListener("abort",cancel)}
}
export async function pages(path,params,signal,max=20){
 const all=[];for(let i=0;i<max;i++){const r=await get(path,{...params,limit:100,offset:i*100},signal);if(!Array.isArray(r.items))throw Error("invalid items");all.push(...r.items);if(r.items.length<100)return all}throw Error("incomplete pages")
}
export function sameTarget(r,t){return r&&r.segment_id===t.segment_id&&r.station_id===t.station_id&&r.position===t.position}
const epochOK=(n,now)=>Number.isFinite(n)&&n>=now&&n-now<=86400;
export function interpret(row,t,ms=Date.now()){
 const now=ms/1000;
 const empty=(status)=>({kind:"empty",status,epochs:[],expires:ms});
 if(!targetValid(t)||!sameTarget(row,t))return empty("站台信息已变更");
 if(row.reference_mode==="realtime"&&row.status==="predicted"){
  const received=row.received_at;
  if(!Number.isFinite(received)||now-received>60||received-now>5||!Array.isArray(row.arrivals))return empty("实时数据已过期");
  const epochs=row.arrivals.filter(p=>p&&typeof p.bus_id==="string"&&p.bus_id&&Number.isFinite(p.travel_seconds)&&p.travel_seconds>=0&&p.travel_seconds<=86400&&epochOK(p.arrival_epoch,now)).map(p=>p.arrival_epoch).sort((a,b)=>a-b);
  return epochs.length?{kind:"live",status:"预计到站",epochs,expires:Math.min((received+60)*1000,ms+60000)}:empty("暂无到站预测");
 }
 if(row.reference_mode==="historical_candidate"){
  const h=row.historical_reference;
  if(!sameTarget(h,t)||h.is_realtime!==false||h.publication!=="disabled"||h.status!=="candidate_only"||h.date!==dateKey(ms)||typeof h.source_date!=="string"||h.source_date>=h.date||!Array.isArray(h.reference_epochs))return empty("暂无可靠参考");
  const epochs=[...new Set(h.reference_epochs.filter(n=>epochOK(n,now)))].sort((a,b)=>a-b);
  return epochs.length?{kind:"historical",status:"历史参考",epochs,expires:ms+60000,sourceDate:h.source_date,date:h.date}:empty("暂无到站参考")
 }
 if(row.reference_mode==="pending")return empty("等待实时数据");
 if(row.reference_mode==="unavailable")return empty("暂无到站预测");
 return empty("更新失败");
}
export function current(snapshot,ms=Date.now()){
 if(!snapshot)return {kind:"empty",status:"等待实时数据",minutes:[]};
 if(snapshot.kind==="empty")return {...snapshot,minutes:[]};
 if(ms>snapshot.expires||(snapshot.kind==="historical"&&snapshot.date!==dateKey(ms)))return {kind:"empty",status:"数据已过期",minutes:[]};
 const minutes=snapshot.epochs.filter(t=>epochOK(t,ms/1000)).map(t=>Math.ceil((t-ms/1000)/60));
 return minutes.length?{...snapshot,minutes}:{kind:"empty",status:"暂无到站预测",minutes:[]}
}
// Keep upstream IDs separate from official IDs, including in saved rides.
const sourcePrefix="2026CL_";
const rawID=x=>typeof x==="string"&&/^[A-Za-z0-9_.:-]{1,54}$/.test(x);
const directID=x=>rawID(x)?sourcePrefix+[...x].map(c=>c.charCodeAt(0).toString(16).padStart(2,"0")).join(""):null;
function rawFrom(id){
 const h=typeof id==="string"&&id.startsWith(sourcePrefix)?id.slice(sourcePrefix.length):"";
 if(!/^(?:[0-9a-f]{2}){1,54}$/.test(h))return null;
 const raw=h.match(/../g).map(v=>String.fromCharCode(parseInt(v,16))).join("");
 return rawID(raw)?raw:null;
}
const direct=(path,params,signal)=>get(path,{...params,city_id:"044"},signal,"transit");
const norm=s=>typeof s==="string"?s.normalize("NFKC").replace(/\s/gu,""):"";
function distance(lat,lng,a,b){
 if(![lat,lng,a,b].every(Number.isFinite)||[lat,a].some(x=>Math.abs(x)>90)||[lng,b].some(x=>Math.abs(x)>180))return Infinity;
 return Math.hypot((lat-a)*111000,(lng-b)*111000*Math.cos(lat*Math.PI/180));
}
const orderOK=x=>Number.isInteger(x)&&x>=1&&x<=998;
const emptySnapshot=(status,ms=Date.now())=>({kind:"empty",status,epochs:[],expires:ms});
async function nativeDetail(id,signal){
 const d=await direct("lines/detail",{line_id:id},signal);
 const stations=Array.isArray(d.stations)?d.stations.filter(x=>x.order!==999):[];
 if(d.empty===true||d.line?.lineId!==id||!stations.length||
    !stations.every((x,i)=>x.order===i+1&&rawID(x.sId)&&norm(x.sn)))throw Error("车来了站序不可用");
 return {...d,stations};
}
async function officialDetail(id,signal){
 if(!validID(id)||rawFrom(id))throw Error("invalid direction");
 const r=await get("segments/"+id,[],signal);
 if(r.segment?.id!==id||r.official_retirement!==false||!Array.isArray(r.stations))throw Error("direction mismatch");
 const seq=r.stations;
 if(seq.length&&(r.segment.station_count!==seq.length||!seq.every((x,i)=>x.position===i+1&&validID(x.station_id))))throw Error("station order mismatch");
 return r;
}
export function exactTarget(source,official,raw,order,station){
 const seq=source.stations, other=official.stations;
 if(source.line?.lineId!==raw||official.segment?.legacy_source_id!==raw||!orderOK(order)||
 !seq?.length||seq.length!==other?.length||
 !seq.every((s,i)=>s.order===i+1&&other[i].position===i+1&&norm(s.sn)&&norm(s.sn)===norm(other[i].name)))return null;
 const a=seq[order-1],b=other[order-1];
 if(!a||a.sId!==station||!validID(b.station_id)||
 distance(a.wgsLat,a.wgsLng,b.latitude,b.longitude)>80)return null;
 return {segment_id:official.segment.id,station_id:b.station_id,position:order};
}
async function historyFor(t,a,signal){
 const k=await get("segments/resolve",{source_id:a.raw},signal);
 if(!validID(k.segment_id))return null;
 const d=await officialDetail(k.segment_id,signal),h=exactTarget(a.detail,d,a.raw,t.position,a.stop.sId);
 if(!h)return null;
 const r=await get("app/arrivals/batch",[["target",targetKey(h)]],signal);
 const snapshot=r.items?.length===1?interpret(r.items[0],h):null;
 return snapshot?.kind==="historical"?{...snapshot,status:"参考到站"}:null;
}
export function nativeSnapshot(buses,realData,ms=Date.now()){
 if(realData===false||!Array.isArray(buses))return emptySnapshot("暂无到站预测",ms);
 const epochs=new Map(),now=ms/1000;
 for(const b of buses){
  if(typeof b?.busId!=="string"||!b.busId.trim())continue;
  const e=b.eta,a=Number.isFinite(e?.arrivalTime)?e.arrivalTime/1000:
     Number.isInteger(e?.travelTime)?now+e.travelTime:null;
  if(epochOK(a,now)&&!epochs.has(b.busId))epochs.set(b.busId,a);
 }
 return epochs.size?{kind:"live",status:"预计到站",epochs:[...epochs.values()].sort((a,b)=>a-b),expires:ms+60000}:emptySnapshot("暂无到站预测",ms);
}
async function nativeTarget(t,signal){
 const raw=rawFrom(t.segment_id);
 if(raw){
  const d=await nativeDetail(raw,signal), stop=d.stations[t.position-1],expect=t.source_station||rawFrom(t.station_id);
  if(!expect||stop?.sId!==expect)throw Error("车来了站台已变更");
  return {raw,detail:d,stop}
 }
 const o=await officialDetail(t.segment_id,signal),legacy=o.segment.legacy_source_id;
 if(!rawID(legacy))throw Error("暂无可靠车来了线路映射");
 const d=await nativeDetail(legacy,signal),stop=d.stations[t.position-1];
 if(!stop||exactTarget(d,o,legacy,t.position,stop.sId)?.station_id!==t.station_id)throw Error("无法确认乘车站台");
 return {raw:legacy,detail:d,stop}
}
export async function arrivals(targets,signal){
 if(!targets.length||targets.length>5||!targets.every(targetValid))throw Error("invalid target");
 const prepared=await Promise.allSettled(targets.map(t=>nativeTarget(t,signal)));
 const ready=prepared.map(x=>x.status==="fulfilled"?x.value:null);
 const unique=new Map();
 for(const a of ready){if(a&&!unique.has(a.raw))unique.set(a.raw,a);}
 let rows=null;
 if(unique.size){
  try{
   const r=await direct("lines/refresh",{line_stn:[...unique.values()].map(a=>[a.raw,a.stop.sId,"",a.stop.order].join(",")).join(";")},signal);
   if(!Array.isArray(r.lines)||new Set(r.lines.map(x=>x.line?.lineId)).size!==r.lines.length||
     !r.lines.every(x=>unique.has(x.line?.lineId)))throw Error("车来了线路返回不匹配");
   rows=new Map(r.lines.map(x=>[x.line.lineId,x]));
  }catch(e){if(signal?.aborted)throw e;}
 }
 return await Promise.all(targets.map(async(t,i)=>{
  const a=ready[i],sent=a&&unique.get(a.raw);
  if(!a||sent.stop.sId!==a.stop.sId||sent.stop.order!==a.stop.order)return emptySnapshot("暂无可靠车来了数据");
  const x=rows?.get(a.raw),live=nativeSnapshot(x?.buses,x?.realData);
  if(live.kind==="live")return live;
  try{return await historyFor(t,a,signal)??emptySnapshot(rows?"暂无到站预测":"实时暂不可用");}
  catch(e){if(signal?.aborted)throw e;return emptySnapshot(rows?"暂无到站预测":"实时暂不可用")}
 }))
}
export async function stationRoutes(id,signal){
 if(!validID(id)||rawFrom(id))throw Error("invalid station");
 // The existing station locator supplies only the selected platform's identity
 // and coordinates; never use its roster to add or remove a vehicle/line.
 const r=await get("stations/"+id+"/routes",{limit:1,offset:0},signal),s=r.station;
 if(s?.id!==id||!norm(s.name)||distance(s.latitude,s.longitude,s.latitude,s.longitude)!==0)throw Error("站台坐标不可用");
 const nearby=await direct("stops/nearby",{lat:s.latitude,lng:s.longitude,limit:10},signal);
 const candidates=new Map();
 for(const n of nearby.stops??[]){
  if(norm(n.sn)===norm(s.name)&&rawID(n.sId)&&rawID(n.physicalStId)&&Number.isFinite(n.distance)&&n.distance>=0&&n.distance<=80){
   candidates.set([n.sId,n.physicalStId,rawID(n.namesakeStId)?n.namesakeStId:""].join("|"),n);
  }
 }
 const sorted=[...candidates.values()].sort((a,b)=>a.distance-b.distance);
 const n=sorted[0];
 if(!n||(sorted[1]&&sorted[1].distance-n.distance<12))throw Error("同名站台未能确认");
 const d=await direct("stops/detail",{physical_st_id:n.physicalStId,...(rawID(n.namesakeStId)?{namesake_st_id:n.namesakeStId}:{})},signal);
 const ps=(d.stations??[]).filter(x=>x.sId===n.sId&&norm(x.sn)===norm(s.name)&&distance(s.latitude,s.longitude,x.lat,x.lng)<=80);
 if(ps.length!==1||!Array.isArray(ps[0].lines))throw Error("车来了站台不匹配");
 const routes=new Map(),ambiguous=new Set();
 for(const l of ps[0].lines){
  if(!rawID(l.lineId)||!norm(l.name))continue;
  const source_station=rawID(l.targetStationId)?l.targetStationId:ps[0].sId;
  const position=orderOK(l.targetOrder)?l.targetOrder:0;
  const segment_id=directID(l.lineId),old=routes.get(segment_id);
  if(old&&(old.position!==position||old.source_station!==source_station))ambiguous.add(segment_id);
  if(!old||(!old.position&&position))routes.set(segment_id,{segment_id,line_id:segment_id,name:l.name,position,
   source_station,start_name:l.startSn,end_name:l.endSn,first_time:l.firstTime,last_time:l.lastTime,fare:l.price});
 }
 return {station:s,items:[...routes.values()].map(row=>ambiguous.has(row.segment_id)?{...row,position:0,source_station:null}:row)}
}
export async function routeDetail(id,signal){
 const raw=rawFrom(id);if(!raw)return officialDetail(id,signal);
 const d=await nativeDetail(raw,signal),l=d.line;
 return {segment:{id,line_id:id,line_name:l.name,start_name:l.startSn,end_name:l.endSn,
 first_time:l.firstTime,last_time:l.lastTime,fare:l.price,station_count:d.stations.length,
 reverse_segment_id:directID(d.reverseDirection?.lineId)},official_retirement:false,
 stations:d.stations.map(x=>({position:x.order,station_id:directID(x.sId),name:x.sn}))};
}
export async function vehicles(id,count,signal){
 let raw=rawFrom(id),mapped;
 if(!raw){mapped=await officialDetail(id,signal);raw=mapped.segment.legacy_source_id;if(!rawID(raw))return {orders:[],expires:0};}
 const d=await nativeDetail(raw,signal);
 if(d.stations.length!==count||(mapped&&!exactTarget(d,mapped,raw,1,d.stations[0].sId))||d.realData===false)return {orders:[],expires:0};
 return {orders:[...new Set((d.buses??[]).filter(x=>typeof x.busId==="string"&&x.busId.trim()&&orderOK(x.order)&&x.order<=count).map(x=>x.order))],expires:Date.now()+15000}
}
export const displaySourceStation = id=>directID(id);
export async function originReference(t,signal){
 if(rawFrom(t.segment_id)){
  const a=await nativeTarget(t,signal),m=await get("segments/resolve",{source_id:a.raw},signal);
  const d=await officialDetail(m.segment_id,signal);
  const h=exactTarget(a.detail,d,a.raw,t.position,a.stop.sId);
  if(!h)return null;
  t=h;
 }
 const r=await get("app/arrivals/batch",[["scope","origin_day"],["target",targetKey(t)]],signal),h=r.items?.[0];
 if(r.items?.length!==1||!sameTarget(h,t)||h.date!==dateKey()||h.is_realtime!==false||h.publication!=="disabled")throw Error("reference mismatch");
 if(h.status==="no_reference")return null;
 if(h.status!=="candidate_only"||typeof h.source_date!=="string"||h.source_date>=h.date||!Array.isArray(h.departure_clocks))throw Error("reference invalid");
 return {date:h.date,sourceDate:h.source_date,clocks:h.departure_clocks.filter(x=>/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(x))}
}