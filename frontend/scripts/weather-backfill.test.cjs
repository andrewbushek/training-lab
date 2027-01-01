const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const code = ts.transpileModule(fs.readFileSync(require('node:path').join(__dirname, '../lib/refresh.ts'), 'utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText;
function setup(responses) {
  const window = new EventTarget(); window.__trainingLabAuth = {currentUser:{uid:'synthetic'}};
  const timers = []; let calls = 0; const module = {exports:{}};
  vm.runInNewContext(code, {module,exports:module.exports,Event,window,Date,
    setTimeout:(fn,delay)=>{const timer={fn,delay};timers.push(timer);return timer},clearTimeout:()=>{},
    require:name=>name==='react'?{useSyncExternalStore:(_sub,snap)=>snap()}:name==='@/lib/api'?{authenticatedFetch:async(path)=>{assert.equal(path, module.exports.useRefresh().backfilling ? "/sync" : "/sync?force=true");return await (async()=>{const response=responses[calls++];if(response instanceof Error) throw response;return new Response(JSON.stringify(response||{}));})();}}:{syncMessage:()=> 'Updated.'}});
  return {api:module.exports,window,timers,calls:()=>calls};
}
const partial = (remaining=6,retry=Date.now()+60000)=>({partial:true,warnings:['weather_backfill'],progress:{coreComplete:true,weatherRemaining:remaining},retryAfterAt:new Date(retry).toISOString()});
const flush = ()=>new Promise(resolve=>setImmediate(resolve));
test('ordinary refresh never schedules background work',async()=>{const s=setup([partial()]);await s.api.refreshTrainingData();assert.equal(s.calls(),1);assert.equal(s.timers.length,0)});
test('explicit backfill deduplicates starts, honors cooldown and stops after completion',async()=>{
 const s=setup([partial(6,Date.now()+180000),partial(3),{partial:false}]);const task=s.api.startWeatherBackfill();assert.equal(task,s.api.startWeatherBackfill());assert.equal(task,s.api.refreshTrainingData());await flush();
 assert.equal(s.calls(),1);assert.ok(s.timers[0].delay>=180000);assert.match(s.api.useRefresh().note,/6 activities remain/);
 s.timers[0].fn();await flush();assert.equal(s.calls(),2);assert.ok(s.timers[1].delay>=61000);
 s.timers[1].fn();await task;assert.equal(s.calls(),3);assert.equal(s.api.useRefresh().backfilling,false);assert.equal(s.api.useRefresh().busy,false);
});
test('pause cancels waiting without another request',async()=>{const s=setup([partial()]);const task=s.api.startWeatherBackfill();await flush();s.api.pauseWeatherBackfill();await task;assert.equal(s.calls(),1);assert.match(s.api.useRefresh().note,/paused/)});
test('sign out cancels waiting and clears private progress',async()=>{const s=setup([partial()]);const task=s.api.startWeatherBackfill();await flush();s.window.dispatchEvent(new Event('training-lab-sign-out'));await task;assert.equal(s.calls(),1);assert.equal(s.api.useRefresh().note,'')});
test('account switch hides progress and never submits the next request',async()=>{const s=setup([partial()]);const task=s.api.startWeatherBackfill();await flush();s.window.__trainingLabAuth.currentUser={uid:'other'};assert.equal(s.api.useRefresh().note,'');s.timers[0].fn();await task;assert.equal(s.calls(),1)});
test('network failure is not automatically retried',async()=>{const s=setup([new Error('offline')]);await s.api.startWeatherBackfill();assert.equal(s.calls(),1);assert.equal(s.timers.length,0);assert.match(s.api.useRefresh().note,/could not reach/)});
test('unknown cooldown and non-weather partial results stop safely',async()=>{for(const result of [{...partial(),retryAfterAt:null},{partial:true,warnings:['rate_limited'],retryAfterAt:new Date().toISOString()},{sample:true}, {...partial(),retryAfterAt:new Date(Date.now()+3e9).toISOString()}]){const s=setup([result]);await s.api.startWeatherBackfill();assert.equal(s.calls(),1);assert.equal(s.timers.length,0)}});
test('persisted server cooldown is respected on start',async()=>{const s=setup([{skipped:true,partial:true,retryAfterAt:new Date(Date.now()+90000).toISOString()},{partial:false}]);const task=s.api.startWeatherBackfill();await flush();assert.ok(s.timers[0].delay>=90000);s.timers[0].fn();await task;assert.equal(s.calls(),2)});
test('unchanged queue pauses instead of looping indefinitely',async()=>{const s=setup([partial(),partial(),partial(),partial()]);const task=s.api.startWeatherBackfill();for(let i=0;i<3;i++){await flush();s.timers[i].fn()}await task;await flush();assert.equal(s.calls(),4);assert.match(s.api.useRefresh().note,/not making progress/)});
