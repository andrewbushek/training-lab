const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
function setup(send = async () => ({})) {
  const slots=[];let index=0, imported=0;const calls=[];
  const react={useState(initial){const i=index++;if(!(i in slots))slots[i]=initial;return[slots[i],value=>slots[i]=value]},useRef(initial){const i=index++;return slots[i]||=( {current:initial} )}};
  const jsx=(type,props)=>({type,props});const window={__trainingLabAuth:{currentUser:{uid:'synthetic-a'}}};
  const module={exports:{}};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname,'../components/ProfileImport.tsx'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020,jsx:ts.JsxEmit.ReactJSX}}).outputText,
    {module,exports:module.exports,window,Error,SyntaxError,require:name=>name==='react'?react:name==='react/jsx-runtime'?{jsx,jsxs:jsx}:name==='@/lib/api'?{postJson:async(...args)=>{calls.push(args);return send(...args)}}:require(name)});
  function render(){index=0;return module.exports.ProfileImport({onImported(){imported++}})}
  function find(node,predicate){if(!node||typeof node!=='object')return; if(predicate(node))return node;for(const child of [node.props?.children].flat()){const found=find(child,predicate);if(found)return found;}}
  const choose=file=>find(render(),n=>n.type==='input').props.onChange({target:{files:[file]}});
  const button=label=>find(render(),n=>n.type==='button'&&n.props.children===label);
  const text=()=>JSON.stringify(render());
  return{render,choose,button,text,window,calls,imported:()=>imported};
}
const settle=async()=>{for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r))};
const file=(value,size)=>({size:size||JSON.stringify(value).length,text:async()=>JSON.stringify(value)});
const profile={schemaVersion:1,athlete:{name:'Synthetic person',currentAge:42,goalMarathonSeconds:14400}};

test('profile selection remains local until explicit save, with duplicate-click protection',async()=>{
 let release;const t=setup(()=>new Promise(r=>release=r));t.choose(file(profile));await settle();assert.equal(t.calls.length,0);assert.ok(t.text().includes('Synthetic person'));
 const button=t.button('Save profile privately');const first=button.props.onClick();button.props.onClick();await settle();assert.equal(t.calls.length,1);assert.equal(t.calls[0][0],'/profile/import');release();await settle();assert.equal(t.imported(),1);assert.equal(t.button('Save profile privately'),undefined);
});

test('unknown fields and oversize files never transmit',async()=>{
 for(const value of [{...profile,owner:'another-user'},{schemaVersion:1,athlete:{password:'never-send'}}]){
  const t=setup();t.choose(file(value));await settle();assert.ok(t.text().includes('unsupported fields'));assert.equal(t.button('Save profile privately'),undefined);assert.equal(t.calls.length,0);
 }
 const t=setup();t.choose(file(profile,32769));await settle();assert.ok(t.text().includes('smaller than 32 KB'));assert.equal(t.calls.length,0);
});

test('account change discards selected profile before upload',async()=>{
 const t=setup();t.choose(file(profile));await settle();t.window.__trainingLabAuth.currentUser={uid:'synthetic-b'};t.button('Save profile privately').props.onClick();await settle();assert.equal(t.calls.length,0);assert.ok(t.text().includes('account changed'));
});

test('failed import keeps the local draft for review and retry; cancel removes it',async()=>{
 const t=setup(async()=>{throw Error('Profile already exists')});t.choose(file(profile));await settle();t.button('Save profile privately').props.onClick();await settle();assert.ok(t.text().includes('Profile already exists'));assert.ok(t.button('Save profile privately'));assert.equal(t.imported(),0);t.button('Cancel import').props.onClick();assert.equal(t.button('Save profile privately'),undefined);
});


test('a slow earlier file cannot replace a later selection',async()=>{
 let release;const t=setup();t.choose({size:100,text:()=>new Promise(r=>release=r)});t.choose(file(profile));await settle();release(JSON.stringify({schemaVersion:1,athlete:{name:'Stale earlier selection'}}));await settle();assert.ok(t.text().includes('Synthetic person'));assert.equal(t.text().includes('Stale earlier selection'),false);assert.equal(t.calls.length,0);
});

test('unknown nested fields never leave the local preview',async()=>{
 for(const athlete of [{forecastLocation:{label:'Synthetic',latitude:1,longitude:2,token:'not-allowed'}},{races:[{id:'r',name:'Race',date:'2027-01-01',distanceKm:42.195,legs:[{sport:'running',distanceKm:42.195,token:'not-allowed'}]}]},{races:[{id:'r',name:'Race',date:'2027-01-01',distanceKm:42.195,course:{distanceKm:42.195,heightsM:[1,2],points:[[1,2]]}}]}]){
  const t=setup();t.choose(file({schemaVersion:1,athlete}));await settle();assert.ok(t.text().includes('unsupported fields'));assert.equal(t.button('Save profile privately'),undefined);assert.equal(t.calls.length,0);
 }
});

test('a race may bring its course heights',async()=>{
 const course={distanceKm:42.4,heightsM:[1,2,3]};const t=setup();t.choose(file({schemaVersion:1,athlete:{races:[{id:'r',name:'Race',date:'2027-01-01',distanceKm:42.195,course,legs:[{sport:'running',distanceKm:42.195,course}]}]}}));await settle();assert.ok(t.button('Save profile privately'));
});
