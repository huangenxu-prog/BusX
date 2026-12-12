import {webkit,chromium,devices} from "playwright";import assert from "node:assert/strict";import {createServer} from "node:http";import {readFile} from "node:fs/promises";import {dirname,join} from "node:path";import {fileURLToPath} from "node:url";import {dateKey} from "./api.js";
const root=dirname(fileURLToPath(import.meta.url)),mime={html:"text/html",js:"text/javascript",css:"text/css",svg:"image/svg+xml",png:"image/png",webmanifest:"application/manifest+json"};
let mode="live";
const sid="202610",st="202620",end="202621",lid="202630";
const station={id:st,name:"平水开发区站",latitude:29.9,longitude:120.6,distance_m:50};
const row={segment_id:sid,line_id:lid,name:"60路",position:1,start_name:station.name,end_name:"火车站",first_time:"06:00",last_time:"18:00",fare:"2"};
const rawLine="cl-60",rawStop="cl-pingshui",rawEnd="cl-railway";
const directLine={lineId:rawLine,name:"60路",startSn:station.name,endSn:"火车站",firstTime:"06:00",lastTime:"18:00",price:"2"};
const line={id:lid,name:"60路",segments:[{id:sid,start_name:row.start_name,end_name:row.end_name}]};
const detail={segment:{id:sid,line_id:lid,line_name:row.name,start_name:row.start_name,end_name:row.end_name,first_time:row.first_time,last_time:row.last_time,fare:row.fare,station_count:2,legacy_source_id:rawLine},official_retirement:false,stations:[{position:1,station_id:st,name:station.name,latitude:station.latitude,longitude:station.longitude},{position:2,station_id:end,name:"火车站",latitude:29.91,longitude:120.61}]};
const server=createServer(async(req,res)=>{try{const u=new URL(req.url,"http://localhost");let data;
if(u.pathname.startsWith("/transit/v1/")){
 const p=u.pathname.slice(12),now=Date.now();
 const bus={busId:"native-bus",order:1,eta:mode==="live"?{arrivalTime:now+120000}:mode==="stale"?{arrivalTime:now-1000}:null};
 if(p==="stops/nearby")data={stops:[{sId:rawStop,sn:station.name,physicalStId:"platform-a",distance:3}]};
 else if(p==="stops/detail")data={stations:[{sId:rawStop,sn:station.name,lat:29.9,lng:120.6,lines:[{...directLine,targetOrder:1,targetStationId:rawStop}]}]};
 else if(p==="lines/detail")data={line:directLine,stations:[{order:1,sId:rawStop,sn:station.name,wgsLat:29.9,wgsLng:120.6},{order:2,sId:rawEnd,sn:"火车站",wgsLat:29.91,wgsLng:120.61}],buses:[bus],realData:true};
 else if(p==="lines/refresh")data={lines:[{line:directLine,buses:[bus,bus],realData:true}]};
 else {res.writeHead(404);return res.end()}
 res.writeHead(200,{"Content-Type":"application/json","Cache-Control":"no-store"});return res.end(JSON.stringify(data))
}
if(u.pathname.startsWith("/busx/v1/")){
 const p=u.pathname.slice(9),now=Date.now()/1000;
 if(p==="stops/nearby"||p==="stations")data={items:[station]};
 else if(p==="stations/"+st+"/routes")data={station,items:[{...row,name:"99路 官方目录专用测试"}]};
 else if(p==="lines")data={items:[line]};
 else if(p==="lines/"+lid)data={line,segments:line.segments};
 else if(p==="segments/resolve")data={segment_id:sid};
 else if(p==="segments/"+sid)data=detail;
 else if(p==="segments/"+sid+"/live")data={status:"fresh",received_at:now,vehicles:[{bus_id:"v",order:1,latitude:29.9,longitude:120.6}]};
 else if(p==="app/arrivals/batch")data={items:u.searchParams.getAll("target").map(x=>{const [segment_id,pos,station_id]=x.split(","),t={segment_id,position:Number(pos),station_id};
 if(u.searchParams.get("scope")==="origin_day")return {...t,status:"candidate_only",date:dateKey(),source_date:dateKey(Date.now()-86400000),publication:"disabled",is_realtime:false,departure_clocks:["06:00","07:00"]};
 if(mode==="historical")return {...t,reference_mode:"historical_candidate",status:"no_prediction",historical_reference:{...t,date:dateKey(),source_date:dateKey(Date.now()-86400000),publication:"disabled",is_realtime:false,status:"candidate_only",reference_epochs:[now+180]}};
 return {...t,reference_mode:"realtime",status:"predicted",received_at:mode==="stale"?now-100:now,arrivals:[{bus_id:"v",arrival_epoch:now+120,travel_seconds:120}]}})};
 else {res.writeHead(404);return res.end()}
 res.writeHead(200,{"Content-Type":"application/json","Cache-Control":"no-store"});return res.end(JSON.stringify(data))
}
const f=u.pathname==="/"?"/index.html":u.pathname;if(!/^\/[A-Za-z0-9._-]+$/.test(f)){res.writeHead(404);return res.end()}const b=await readFile(join(root,f));res.writeHead(200,{"Content-Type":mime[f.split(".").pop()]||"application/octet-stream"});res.end(b)
}catch(e){res.writeHead(500);res.end(String(e))}});
await new Promise(r=>server.listen(0,"127.0.0.1",r));
let browser;try{
 browser=process.env.PWA_CHROMIUM?await chromium.launch({executablePath:process.env.PWA_CHROMIUM,args:["--no-sandbox"]}):await webkit.launch();const context=await browser.newContext({...devices["iPhone 13"],geolocation:{latitude:29.9,longitude:120.6},permissions:["geolocation"],serviceWorkers:"block"});
 const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.goto("http://127.0.0.1:"+server.address().port);
 await page.locator(".card").first().waitFor();await page.locator(".value.live").first().waitFor();
 assert.ok((await page.locator(".title").innerText()).includes("平水"));
 assert.equal(await page.locator(".card").count(),1);
 assert.ok((await page.locator(".card").innerText()).includes("60路"));
 assert.ok(!(await page.locator(".card").innerText()).includes("99路"));
 assert.equal(await page.locator(".card .value.small").innerText(),"");
 await page.locator("#save-station").click();await page.getByRole("button",{name:"关注",exact:true}).click();
 await page.getByText("平水开发区站 ›",{exact:true}).click();await page.locator(".card").first().waitFor();
 await page.locator(".card").first().click();await page.getByText("途经站台（共 2 站）").waitFor();
 await page.locator("#save-ride").click();await page.locator("#back").click();await page.locator("#back").click();
 await page.getByText("关注公交",{exact:true}).waitFor();
 await page.getByRole("button",{name:"查询",exact:true}).click();await page.locator("#query").fill("60");await page.locator("[data-group]").first().waitFor();await page.locator("[data-group]").first().click();await page.locator("[data-dir]").first().click();await page.getByText("途经站台（共 2 站）").waitFor();
 // Isolate each network scenario in a fresh tab; use the station deep link
 // to cover the no-location path. Keep the same assertions for every engine.
 const directURL="http://127.0.0.1:"+server.address().port+"/?station="+st;
 for(const [scenario,label] of [["stale","暂无到站预测"],["historical","参考到站"]]){
  mode=scenario;
  const isolated=await browser.newContext({...devices["iPhone 13"],serviceWorkers:"block"});
  const tab=await isolated.newPage();tab.on("pageerror",e=>errors.push(e.message));
  await tab.goto(directURL,{waitUntil:"domcontentloaded"});
  await tab.locator(".card").first().waitFor();await tab.getByText(label,{exact:true}).waitFor();
  assert.equal(await tab.locator(".value.live").count(),0);
  await isolated.close();
 }
 assert.deepEqual(errors,[]);console.log(process.env.PWA_CHROMIUM?"PWA_CHROMIUM_SMOKE_OK":"PWA_WEBKIT_SMOKE_OK");
}finally{if(browser)await browser.close();server.close()}
