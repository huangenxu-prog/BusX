// Exact existing BusX API contract. No prediction algorithm in the browser.
export const validID = id => typeof id === "string" && /^2026[A-Za-z0-9_-]+$/.test(id) && id.length<=120;
export const targetKey = t => [t.segment_id,t.position,t.station_id].join(",");
export const chinaDate = (ms=Date.now()) => new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(ms)).filter(x=>x.type!=="literal").reduce((a,x)=>(a[x.type]=x.value,a),{});
export function dateKey(ms=Date.now()){const d=chinaDate(ms);return [d.year,d.month,d.day].join("-")}
export function targetValid(t){return t&&validID(t.segment_id)&&validID(t.station_id)&&Number.isInteger(t.position)&&t.position>=1&&t.position<=998}
export async function get(path,params=[],signal){
 const url=new URL("/busx/v1/"+path,location.origin);
 for(const [k,v] of Array.isArray(params)?params:Object.entries(params))url.searchParams.append(k,String(v));
 const ctrl=new AbortController(),cancel=()=>ctrl.abort();
 if(signal?.aborted)throw new Error("cancelled");
 signal?.addEventListener("abort",cancel,{once:true});
 const timer=setTimeout(cancel,15000);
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
export async function arrivals(targets,signal){
 if(!targets.length||targets.length>5||!targets.every(targetValid))throw Error("invalid target");
 const r=await get("app/arrivals/batch",targets.map(t=>["target",targetKey(t)]),signal);
 if(!Array.isArray(r.items)||r.items.length!==targets.length)throw Error("invalid batch");
 return r.items.map((row,i)=>interpret(row,targets[i]))
}
export async function stationRoutes(id,signal){
 if(!validID(id))throw Error("invalid station");
 let station,items=[];
 for(let i=0;i<10;i++){const r=await get("stations/"+id+"/routes",{limit:100,offset:i*100},signal);
 if(r.station?.id!==id||!Array.isArray(r.items))throw Error("station mismatch");
 station=r.station;items.push(...r.items);
 if(r.items.length<100)return {station,items:items.filter(x=>targetValid({...x,station_id:id}))}
 }throw Error("incomplete station routes")
}
export async function routeDetail(id,signal){
 if(!validID(id))throw Error("invalid direction");const r=await get("segments/"+id,[],signal);
 if(r.segment?.id!==id||r.official_retirement!==false||!Array.isArray(r.stations))throw Error("direction mismatch");
 const seq=r.stations;
 if(seq.length&&(r.segment.station_count!==seq.length||!seq.every((x,i)=>x.position===i+1&&validID(x.station_id))))throw Error("station order mismatch");
 return r
}
export async function vehicles(id,count,signal){
 const v=await get("segments/"+id+"/live",[],signal), now=Date.now()/1000;
 if(v.status!=="fresh"||!Number.isFinite(v.received_at)||now-v.received_at>15||v.received_at-now>5||!Array.isArray(v.vehicles))return {orders:[],expires:0};
 return {orders:v.vehicles.filter(x=>Number.isInteger(x.order)&&x.order>=1&&x.order<=count&&Number.isFinite(x.latitude)&&Number.isFinite(x.longitude)&&x.latitude>=29&&x.latitude<=31&&x.longitude>=119&&x.longitude<=122).map(x=>x.order),expires:(v.received_at+15)*1000}
}
export async function originReference(t,signal){
 const r=await get("app/arrivals/batch",[["scope","origin_day"],["target",targetKey(t)]],signal),h=r.items?.[0];
 if(r.items?.length!==1||!sameTarget(h,t)||h.date!==dateKey()||h.is_realtime!==false||h.publication!=="disabled")throw Error("reference mismatch");
 if(h.status==="no_reference")return null;
 if(h.status!=="candidate_only"||typeof h.source_date!=="string"||h.source_date>=h.date||!Array.isArray(h.departure_clocks))throw Error("reference invalid");
 return {date:h.date,sourceDate:h.source_date,clocks:h.departure_clocks.filter(x=>/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(x))}
}