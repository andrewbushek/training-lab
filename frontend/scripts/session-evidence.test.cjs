const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),ts=require('typescript'),vm=require('node:vm');
const code=ts.transpileModule(fs.readFileSync(require.resolve('../lib/effort.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
const moduleValue={exports:{}};vm.runInNewContext(code,{module:moduleValue,exports:moduleValue.exports});
const {sessionEffort,EFFORT_LABEL}=moduleValue.exports;
test('actual unknown is not painted or labelled as easy from the activity name',()=>{assert.equal(sessionEffort({sport:'running',title:'Easy run',effort:'unknown'}),'unknown');assert.equal(EFFORT_LABEL.unknown,'Effort unconfirmed');});
test('actual hard evidence overrides slow or easy session title, while confirmed easy remains easy',()=>{assert.equal(sessionEffort({sport:'running',title:'Easy average',effort:'hard'}),'hard');assert.equal(sessionEffort({sport:'running',title:'Workout',effort:'easy'}),'easy');});
