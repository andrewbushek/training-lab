const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const compile = file => ts.transpileModule(fs.readFileSync(path.join(__dirname,'..',file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText;
const validation={exports:{}};vm.runInNewContext(compile('lib/media-validation.ts'),{exports:validation.exports});
function setup(width=6000,height=4000,{decodeError=false,encodeError=false}={}) {
 const events=[],canvas={width:0,height:0,getContext:()=>({fillRect:()=>{},drawImage:(...args)=>events.push(['draw',...args.slice(1)])}),toBlob:(cb,type,quality)=>{events.push(['encode',type,quality]);cb(encodeError?null:new Blob(['jpeg'],{type}));}};
 class Picture {naturalWidth=width;naturalHeight=height;set src(value){if(value)queueMicrotask(()=>decodeError?this.onerror?.():this.onload?.());}}
 const mod={exports:{}};
 vm.runInNewContext(compile('lib/prepare-photo.ts'),{exports:mod.exports,require:()=>validation.exports,Image:Picture,document:{createElement:()=>canvas},URL:{createObjectURL:()=> 'blob:synthetic',revokeObjectURL:url=>events.push(['revoke',url])}});
 return {prepare:mod.exports.preparePhoto,events,canvas};
}
test('24 MP camera image is flattened to a bounded standard JPEG and cleaned up',async()=>{
 const s=setup();const result=await s.prepare(new Blob(['synthetic PNG'],{type:'image/png'}));assert.equal(result.type,'image/jpeg');assert.deepEqual(s.events[0],['draw',0,0,2048,1365]);assert.deepEqual(s.events[1],['encode','image/jpeg',0.88]);assert.equal(s.canvas.width,0);assert.equal(s.events.at(-1)[0],'revoke');
});
test('portrait dimensions are preserved and small images are not upscaled',async()=>{
 for(const [w,h,ew,eh] of [[4000,6000,1365,2048],[40,30,40,30]]){const s=setup(w,h);await s.prepare(new Blob(['x'],{type:'image/jpeg'}));assert.deepEqual(s.events[0],['draw',0,0,ew,eh]);}
});
test('decoding and encoding failures retain an actionable error and release the object URL',async()=>{
 for(const options of [{decodeError:true},{encodeError:true}]){const s=setup(40,30,options);await assert.rejects(s.prepare(new Blob(['x'],{type:'image/jpeg'})),/photo|JPEG/);assert.equal(s.events.at(-1)[0],'revoke');}
});
test('unsupported input and excessive dimensions are rejected',async()=>{
 const s=setup();await assert.rejects(s.prepare(new Blob(['x'],{type:'image/heic'})),/JPEG/);assert.equal(s.events.length,0);
 const huge=setup(10000,10000);await assert.rejects(huge.prepare(new Blob(['x'],{type:'image/jpeg'})),/too large/);assert.equal(huge.events.at(-1)[0],'revoke');
});
