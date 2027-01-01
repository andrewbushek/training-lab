const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
function harness(save = async id => ({ id }), remainingSlots = 10) {
  const state = [], refs = [], effects = []; let cursor, ec, queue, ids = 0, guards = 0;
  const pending = [], attached = [], calls = [];
  const react = {
    useState(initial) { const i = cursor++; if (!(i in state)) state[i] = initial; return [state[i], next => state[i] = typeof next === 'function' ? next(state[i]) : next]; },
    useRef(current) { const i = cursor++; return refs[i] || (refs[i] = { current }); },
    useEffect(fn, deps) { const i = ec++, prev = effects[i]; if (!prev || deps.some((v,n) => !Object.is(v,prev.deps[n]))) queue.push(() => { prev?.cleanup?.(); effects[i] = {deps,cleanup:fn()}; }); },
  };
  const transpile = file => ts.transpileModule(fs.readFileSync(path.join(__dirname, '..', file), 'utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2020}}).outputText;
  const validation = {exports:{}}; new Function('exports',transpile('lib/media-validation.ts'))(validation.exports);
  const jsx = (type,props,key) => ({type,props,key}); const mod = {exports:{}};
  const dependencies = {react,'react/jsx-runtime':{jsx,jsxs:jsx},'@/lib/media-validation':validation.exports,
    '@/lib/media-navigation':{protectDraftNavigation:()=>{guards++;return ()=>guards--;}},
    '@/lib/prepare-photo':{preparePhoto:async blob=>blob},
    '@/lib/media':{saveMedia:(...args)=>{calls.push(args);return save(...args);}}};
  new Function('exports','require','crypto',transpile('components/MediaCapture.tsx'))(mod.exports,n=>dependencies[n],{randomUUID:()=>`photo-${++ids}`});
  const props = {remainingSlots,onPendingChange:v=>pending.push(v),onSaved:id=>{attached.push(id);props.remainingSlots--;}};
  function render() { cursor=ec=0;queue=[];const tree=mod.exports.PhotoCapture(props);queue.forEach(f=>f());return tree; }
  function all(node,p,result=[]) {if (!node || typeof node !== 'object')return result;if(p(node))result.push(node);for(const child of [node.props?.children].flat(Infinity))all(child,p,result);return result;}
  const find = p => all(render(),p)[0];
  const choose = files => {const target={files,value:'chosen'};find(n=>n.type==='input'&&n.props.multiple).props.onChange({target});render();return target;};
  return {render,all,find,choose,calls,pending,attached,props,guards:()=>guards,
    drafts:()=>all(render(),n=>n.type?.name==='PhotoDraft'),
    save:()=>find(n=>n.type==='button'&&/Save photos privately|Saving photos/.test(n.props.children)).props.onClick(),
    unmount:()=>effects.forEach(e=>e.cleanup?.())};
}
const photo = () => new Blob(['synthetic'],{type:'image/jpeg'});
test('library permits multiple files without forcing camera; camera is a separate explicit choice',()=>{
 const h=harness();const inputs=h.all(h.render(),n=>n.type==='input');assert.equal(inputs.length,2);
 assert.equal(inputs[0].props.multiple,true);assert.equal(inputs[0].props.capture,undefined);
 assert.equal(inputs[1].props.capture,'environment');assert.equal(inputs[1].props.multiple,undefined);
 h.choose([photo(),photo(),photo()]);assert.equal(h.drafts().length,3);assert.equal(h.calls.length,0);assert.equal(h.guards(),1);assert.equal(h.pending.at(-1),true);h.unmount();
});
test('cancel preserves drafts; mixed invalid and over-limit selections add nothing',()=>{
 const h=harness();h.choose([photo()]);h.choose([]);assert.equal(h.drafts().length,1);
 h.choose([photo(),new Blob(['x'],{type:'image/heic'})]);assert.equal(h.drafts().length,1);
 h.choose([photo(),photo(),photo()]);assert.equal(h.drafts().length,1);
 assert.ok(h.find(n=>n.props.role==='alert'));h.unmount();
 const limited=harness(undefined,1);limited.choose([photo(),photo()]);assert.equal(limited.drafts().length,0);limited.unmount();
});
test('batch saving is explicit, sequential and duplicate taps cannot upload twice',async()=>{
 let finish;const h=harness(id=>new Promise(resolve=>finish=()=>resolve({id})));
 h.choose([photo(),photo()]);const p=h.save();await h.save();await new Promise(resolve=>setImmediate(resolve));assert.equal(h.calls.length,1);
 finish();await new Promise(resolve=>setImmediate(resolve));assert.equal(h.calls.length,2);finish();await p;h.render();
 assert.deepEqual(h.attached,['photo-1','photo-2']);assert.equal(h.drafts().length,0);assert.equal(h.pending.at(-1),false);assert.equal(h.guards(),0);h.unmount();
});
test('partial failure retains unsaved photos and retries their original upload IDs',async()=>{
 let fail=true;const h=harness(async id=>{if(id==='photo-2'&&fail)throw Error('offline');return {id};});
 h.choose([photo(),photo(),photo()]);await h.save();assert.deepEqual(h.attached,['photo-1']);assert.equal(h.drafts().length,2);assert.equal(h.guards(),1);
 fail=false;await h.save();assert.deepEqual(h.attached,['photo-1','photo-2','photo-3']);assert.deepEqual(h.calls.map(c=>c[0]),['photo-1','photo-2','photo-2','photo-3']);h.unmount();
});
test('unmount during upload never attaches into another meal or uploads remaining photos',async()=>{
 let finish;const h=harness(id=>new Promise(resolve=>finish=()=>resolve({id})));
 h.choose([photo(),photo()]);const p=h.save();await new Promise(resolve=>setImmediate(resolve));h.unmount();finish();await p;assert.equal(h.attached.length,0);assert.equal(h.calls.length,1);
});
