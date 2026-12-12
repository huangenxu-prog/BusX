import test from "node:test";import assert from "node:assert/strict";import {interpret,current,dateKey,targetValid} from "./api.js";
const t={segment_id:"202610",station_id:"202620",position:1},ms=Date.now(),now=ms/1000;
const live={...t,reference_mode:"realtime",status:"predicted",received_at:now,arrivals:[{bus_id:"x",arrival_epoch:now+120,travel_seconds:120}]};
test("valid live expires from server receive time and never goes negative",()=>{const s=interpret(live,t,ms);assert.equal(s.kind,"live");assert.deepEqual(current(s,ms).minutes,[2]);assert.equal(current(s,ms+61000).kind,"empty");assert.equal(interpret({...live,received_at:now-61},t,ms).kind,"empty");assert.equal(interpret({...live,received_at:now+6},t,ms).kind,"empty")});
test("wrong identity and invalid payload cannot become realtime",()=>{for(const row of [{...live,position:2},{...live,station_id:"202621"},{...live,received_at:null},{...live,arrivals:[{bus_id:"",arrival_epoch:now+10,travel_seconds:10}]},{...live,arrivals:[{bus_id:"x",arrival_epoch:now-1,travel_seconds:10}]}])assert.equal(interpret(row,t,ms).kind,"empty");assert.equal(targetValid({...t,position:0}),false)});
test("historical candidate is distinct, source date and exact identity required",()=>{const h={...t,date:dateKey(ms),source_date:dateKey(ms-86400000),status:"candidate_only",is_realtime:false,publication:"disabled",reference_epochs:[now+180]};const r={...t,reference_mode:"historical_candidate",historical_reference:h};assert.equal(interpret(r,t,ms).kind,"historical");assert.deepEqual(current(interpret(r,t,ms),ms).minutes,[3]);for(const invalid of [{...h,is_realtime:true},{...h,publication:"enabled"},{...h,date:"2000-01-01"},{...h,station_id:"202633"},{...h,source_date:h.date}])assert.equal(interpret({...r,historical_reference:invalid},t,ms).kind,"empty")});
test("pending, unavailable and unknown never show numbers",()=>{for(const reference_mode of ["pending","unavailable","error","anything"])assert.deepEqual(current(interpret({...live,reference_mode},t,ms),ms).minutes,[])});

import {nativeSnapshot,exactTarget} from "./api.js";
test("车来了实时有效才显示，按车辆去重，不按历史估时补车辆",()=>{
 const a={busId:"a",order:1,eta:{arrivalTime:ms+120000}},old={busId:"b",order:2,eta:{arrivalTime:ms-1000,travelTime:0}};
 assert.deepEqual(current(nativeSnapshot([a,a,old,{busId:null,eta:{travelTime:0}}],true,ms),ms).minutes,[2]);
 assert.deepEqual(current(nativeSnapshot([a],false,ms),ms).minutes,[]);
 assert.equal(current(nativeSnapshot([a],true,ms),ms+60001).kind,"empty");
});
test("官方历史只补同方向同站序且坐标一致的目标",()=>{
 const source={line:{lineId:"x"},stations:[{order:1,sId:"cl-a",sn:"平水开发区",wgsLat:29.9,wgsLng:120.6}]};
 const official={segment:{id:t.segment_id,legacy_source_id:"x"},stations:[{position:1,station_id:t.station_id,name:"平水 开发区",latitude:29.9001,longitude:120.6001}]};
 assert.deepEqual(exactTarget(source,official,"x",1,"cl-a"),t);
 assert.equal(exactTarget(source,official,"x",1,"cl-b"),null);
 assert.equal(exactTarget(source,{...official,stations:[{...official.stations[0],latitude:30}]}, "x",1,"cl-a"),null);
 assert.equal(exactTarget(source,{...official,segment:{...official.segment,legacy_source_id:"reverse"}}, "x",1,"cl-a"),null);
});
