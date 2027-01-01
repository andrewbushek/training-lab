const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),ts=require('typescript'),vm=require('node:vm');
const mod={exports:{}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync(require('node:path').join(__dirname,'../lib/request-context.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText,{exports:mod.exports,module:mod,Intl,Date,URLSearchParams,AbortController,setTimeout,clearTimeout});
const {withDeadline,requestPath}=mod.exports;
test('hung request expires and aborts without retry',async()=>{let signal,calls=0;await assert.rejects(withDeadline(s=>{signal=s;calls++;return new Promise(()=>{});},5),/timed out/);assert.equal(signal.aborted,true);assert.equal(calls,1);});
test('successful request returns result',async()=>assert.equal(await withDeadline(async()=>42,30),42));
test('device zone and day are replaced on each request, preserving filters',()=>{const p=new URLSearchParams(requestPath('/load?days=126&clientTimezone=old&clientDay=old',new Date('2026-11-09T00:30:00Z')).split('?')[1]);assert.equal(p.get('days'),'126');assert.equal(p.get('clientTimezone'),Intl.DateTimeFormat().resolvedOptions().timeZone);assert.notEqual(p.get('clientDay'),'old');assert.equal(p.getAll('clientTimezone').length,1);});
