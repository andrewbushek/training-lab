const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),ts=require('typescript');
const moduleObject={exports:{}};
const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../lib/sport-style.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText;
new Function('exports','require',code)(moduleObject.exports,()=>({sportLabel:s=>s}));
const {activitySport,sportColor,daySports,sportBands}=moduleObject.exports;
test('strength aliases use the same category and color in calendar and log',()=>{
  for(const key of ['strength','strength_training','weight_training'])assert.equal(activitySport({sport:'other',typeKey:key}),'strength');
  assert.equal(sportColor('strength_training'),sportColor('strength'));
  assert.equal(activitySport({sport:'other',typeKey:'surfing_v2'}),'surfing');
  assert.deepEqual(daySports([{sport:'running'},{sport:'running'},{sport:'other',typeKey:'strength_training'}]),['running','strength']);
});
test('mixed days include every type with proportional bands, single and empty days stay distinct',()=>{
  const sports=['running','cycling','strength','walking','swimming','other'];
  const mixed=sportBands(sports);for(const s of sports)assert.ok(mixed.includes(sportColor(s)));
  assert.match(mixed,/100%/);assert.equal(sportBands(['running']),sportColor('running'));
  assert.equal(sportBands([]),'var(--calendar-empty)');
});
