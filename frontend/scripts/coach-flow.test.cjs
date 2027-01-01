const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const settle = async () => { for (let i=0;i<5;i++) await new Promise(resolve=>setImmediate(resolve)); };
const plain = value => JSON.parse(JSON.stringify(value));
function nodes(tree, predicate) {
  if(Array.isArray(tree)) return tree.flatMap(n=>nodes(n,predicate));
  if(!tree || typeof tree!=='object') return [];
  return [...(predicate(tree)?[tree]:[]),...nodes(tree.props?.children,predicate)];
}
function harness(file, exportName, props={}, send=async()=>({answer:'Synthetic guidance',model:'sonnet'}), load=async()=>({session:{version:0,turns:[]}}), search='') {
  const slots=[]; let cursor=0;
  const calls=[],events=[],effects=[];
  class ApiError extends Error { constructor(status,message){super(message);this.status=status;} }
  const react={
    useEffect(fn){const i=cursor++;if(!slots[i]){slots[i]=true;effects.push(fn);}},
    useState(initial){const i=cursor++;if(!(i in slots))slots[i]=initial;return [slots[i],value=>{slots[i]=typeof value==='function'?value(slots[i]):value;}];},
    useRef(initial){const i=cursor++;return slots[i] ||= {current:initial};},
  };
  const jsx=(type,props,key)=>({type,props,key});
  const module={exports:{}};
  const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../components',file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2020}}).outputText;
  vm.runInNewContext(code,{module,exports:module.exports,Event,crypto:require('node:crypto'),URLSearchParams,window:{location:{search},dispatchEvent:e=>events.push(e.type)},require(name){
    if(name==='react')return react;
    if(name==='react/jsx-runtime')return {jsx,jsxs:jsx};
    if(name==='@/lib/api')return {ApiError,postJson:async(...args)=>{if(args[1]?.action==='load')return load();calls.push(plain(args));return send(...args);}};
    if(name==='@/components/VoiceMessage')return {VoiceMessage:'VoiceMessage'};
    if(name==='@/components/WeekSchedule')return {WeekSchedule:'WeekSchedule'};
    throw new Error(`Unexpected test dependency: ${name}`);
  }});
  const render=()=>{cursor=0;return module.exports[exportName](props);};
  const find=predicate=>{const match=nodes(render(),predicate)[0];assert.ok(match,'Expected UI control');return match;};
  render();effects.splice(0).forEach(fn=>fn());
  return {ready:settle(),render,find,all:predicate=>nodes(render(),predicate),calls,events,ApiError,
    text:()=>JSON.stringify(render()),
    type:text=>find(n=>n.type==='textarea').props.onChange({target:{value:text}}),
    speak:text=>find(n=>n.type==='VoiceMessage').props.onText(text),
    submit:()=>find(n=>n.type==='form').props.onSubmit({preventDefault(){}}),
  };
}
const prefs={mileageMiles:20,weekFeel:'recovery',availableDays:['Tuesday','Saturday'],doubleDays:[],runDayMiles:{Saturday:6},fullRestDays:['Sunday'],strengthSessions:0,strengthEquipment:'bodyweight',runWorkouts:'easy',note:''};
const fixturePlan=require('../data/catalog.json').plan;
const proposal={answer:'A lighter week based on available recovery.',model:'sonnet',preferences:prefs,proposal:{...fixturePlan,preferences:prefs}};
const savedPlan={...fixturePlan,preferences:{...prefs,mileageMiles:18},plannedRunMiles:18,assessment:'Updated after latest recorded session'};

test('a sent message shows as a pending bubble and cannot be sent twice',async()=>{
  let finish;const h=harness('AskCoach.tsx','AskCoach',{},()=>new Promise(r=>{finish=r;}));
  await h.ready;h.type('Please help with my week');
  const submit=h.find(n=>n.type==='form').props.onSubmit;
  const first=submit({preventDefault(){}});const second=submit({preventDefault(){}});
  assert.equal(h.calls.length,1);
  assert.equal(h.find(n=>n.type==='textarea').props.value,'');
  assert.equal(h.find(n=>n.type==='textarea').props.disabled,true);
  assert.match(h.text(),/Please help with my week/);
  assert.match(h.text(),/Coach is thinking/);
  finish({answer:'Synthetic response',model:'sonnet'});await Promise.all([first,second]);
  assert.match(h.text(),/Synthetic response/);
  assert.doesNotMatch(h.text(),/sr-only","children":"Coach is thinking/);
  assert.deepEqual(h.calls.map(c=>c[0]),['/coach']);
});

test('a voice message is sent as text and Coach decides whether to plan',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>proposal);
  await h.ready;h.speak('  Forty miles this week, long run Saturday, no running Wednesday  ');await settle();
  assert.deepEqual(h.calls.map(c=>c[0]),['/coach']);
  const body=h.calls[0][1];
  assert.equal(body.question,'Forty miles this week, long run Saturday, no running Wednesday');
  assert.equal('proposePlan' in body,false);
  assert.equal('weekOffset' in body,false);
  assert.equal(h.all(n=>n.type==='WeekSchedule').length,1);
  assert.equal(h.all(n=>n.type==='input'&&n.props.type==='checkbox').length,0);
});

test('long spoken messages are kept up to the server limit',async()=>{
  const h=harness('AskCoach.tsx','AskCoach');
  await h.ready;h.speak('word '.repeat(2000));await settle();
  assert.equal(h.calls[0][1].question.length<=6000,true);
  assert.equal(h.calls[0][1].question.length>2000,true);
});

test('a failed request is retried once, then puts the message back and never writes a plan',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>{throw new Error('provider unavailable');});
  await h.ready;h.type('Propose a recovery week');await h.submit();
  assert.equal(h.find(n=>n.type==='textarea').props.value,'Propose a recovery week');
  assert.equal(h.find(n=>n.type==='textarea').props.disabled,false);
  assert.match(h.text(),/schedule is unchanged/);
  assert.deepEqual(h.calls.map(c=>c[0]),['/coach','/coach']);
  assert.equal(h.all(n=>n.type==='button'&&n.props.children==='Use this plan').length,0);
});

test('a failed voice message lands in the box instead of being lost',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>{throw new Error('offline');});
  await h.ready;h.speak('Easy week please');await settle();
  assert.equal(h.find(n=>n.type==='textarea').props.value,'Easy week please');
});

test('proposals require explicit acceptance and repeated acceptance collapses',async()=>{
  let finish;const h=harness('AskCoach.tsx','AskCoach',{},async route=>route==='/coach'?proposal:await new Promise(r=>{finish=r;}));
  await h.ready;h.type('Suggest a lighter week');await h.submit();
  assert.deepEqual(h.calls.map(c=>c[0]),['/coach']);
  assert.equal(h.all(n=>n.type==='WeekSchedule').length,1);
  const accept=h.find(n=>n.type==='button'&&n.props.children==='Use this plan');
  accept.props.onClick();accept.props.onClick();
  assert.deepEqual(h.calls.map(c=>c[0]),['/coach','/plan']);
  assert.deepEqual(h.calls[1][1],{...prefs,conversationVersion:0,weekOffset:0});
  assert.match(h.text(),/Saving…/);
  finish(savedPlan);await settle();
  assert.equal(h.find(n=>n.type==='WeekSchedule').props.plan,savedPlan);
  assert.equal(h.find(n=>n.type==='button'&&n.props.children==='Saved to your schedule').props.disabled,true);
  assert.deepEqual(h.events,['training-lab-data-refresh']);
});

test('a conflicting proposal cannot be accepted',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>({...proposal,proposal:{...proposal.proposal,requestConflict:true}}));
  await h.ready;h.type('Sixty miles');await h.submit();
  assert.equal(h.find(n=>n.type==='button'&&n.props.children==='Use this plan').props.disabled,true);
  assert.match(h.text(),/before accepting/);
});

test('an unconfirmed plan write retains proposal and does not claim acceptance',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async route=>{if(route==='/coach')return proposal;throw new Error('network lost');});
  await h.ready;h.type('Suggest a week');await h.submit();
  h.find(n=>n.type==='button'&&n.props.children==='Use this plan').props.onClick();await settle();
  assert.match(h.text(),/Could not confirm the schedule update/);
  assert.match(h.text(),/Check the Plan tab before retrying; your proposal is still here/);
  assert.equal(h.all(n=>n.type==='WeekSchedule').length,1);
  assert.deepEqual(h.events,[]);
});

test('follow-ups send only bounded recent conversation and no implicit plan write',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>({answer:'x'.repeat(2500),model:'sonnet'}));
  for(let i=0;i<4;i++){await h.ready;h.type(`Question ${i}`);await h.submit();}
  const history=h.calls[3][1].history;
  assert.equal(history.length,4);
  assert.equal(history[0].text,'Question 1');
  assert.ok(history.every(t=>t.text.length<=2000));
  assert.deepEqual(history.map(t=>t.role),['user','assistant','user','assistant']);
  assert.ok(h.calls.every(c=>c[0]==='/coach'));
});

test('kept tabs retain stable panel and child identities when hidden',()=>{
  const conversation={type:'StatefulConversation',props:{}};
  const schedule={type:'WeeklySchedule',props:{}};
  const h=harness('Sections.tsx','Sections',{keepMounted:true,tabs:[{id:'ask',label:'Conversation',body:conversation},{id:'plan',label:'Weekly schedule',body:schedule}]});
  const first=h.all(n=>n.props?.role==='tabpanel');
  assert.equal(first.length,2);assert.equal(first[0].props.children,conversation);assert.equal(first[0].props.hidden,false);
  h.find(n=>n.props?.role==='tab'&&n.props.children==='Weekly schedule').props.onClick();
  const next=h.all(n=>n.props?.role==='tabpanel');
  assert.equal(next.length,2);assert.equal(next[0].key,first[0].key);assert.equal(next[0].props.children,conversation);assert.equal(next[0].props.hidden,true);assert.equal(next[1].props.hidden,false);
  h.find(n=>n.props?.role==='tab'&&n.props.children==='Conversation').props.onClick();
  assert.equal(h.all(n=>n.props?.role==='tabpanel')[0].props.children,conversation);
});


test('revisions carry the unaccepted draft and render the revised schedule',async()=>{
  const revisedPreferences={...prefs,availableDays:['Wednesday','Saturday']};
  const revisedPlan={...fixturePlan,preferences:revisedPreferences};
  let requests=0;
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>++requests===1?proposal:{answer:'Moved Tuesday to Wednesday.',model:'sonnet',preferences:revisedPreferences,proposal:revisedPlan});
  await h.ready;h.type('Suggest a lighter week');await h.submit();
  assert.equal('draftPreferences' in h.calls[0][1],false);
  await h.ready;h.type('Move Tuesday to Wednesday');await h.submit();
  assert.deepEqual(h.calls[1][1].draftPreferences,prefs);
  assert.equal(h.find(n=>n.type==='WeekSchedule').props.plan,revisedPlan);
  assert.ok(h.calls.every(c=>c[0]==='/coach'));
});

test('an ordinary follow-up keeps the open proposal on screen',async()=>{
  let requests=0;
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>++requests===1?proposal:{answer:'The lighter mileage reflects recovery.',model:'sonnet'});
  await h.ready;h.type('Suggest a lighter week');await h.submit();
  await h.ready;h.type('Why lighter mileage?');await h.submit();
  assert.deepEqual(h.calls[1][1].draftPreferences,prefs);
  assert.equal(h.find(n=>n.type==='WeekSchedule').props.plan,proposal.proposal);
  assert.equal(h.find(n=>n.type==='button'&&n.props.children==='Use this plan').props.disabled,false);
  assert.match(h.text(),/The lighter mileage reflects recovery/);
  assert.ok(h.calls.every(c=>c[0]==='/coach'));
});

test('a fresh request after accepting does not resend an obsolete draft',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async route=>route==='/coach'?proposal:savedPlan);
  await h.ready;h.type('Suggest a week');await h.submit();
  h.find(n=>n.type==='button'&&n.props.children==='Use this plan').props.onClick();await settle();
  assert.equal(h.find(n=>n.type==='WeekSchedule').props.plan,savedPlan);
  await h.ready;h.type('Now suggest a further adjustment');await h.submit();
  assert.equal('draftPreferences' in h.calls[2][1],false);
  assert.equal(h.calls[2][0],'/coach');
});

test('a schedule the planner cannot build is explained, not shown as a plan',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>({answer:'Try this.',model:'sonnet',proposalRejected:true}));
  await h.ready;h.type('Run every day twice');await h.submit();
  assert.match(h.text(),/planner can.t build/);
  assert.equal(h.all(n=>n.type==='WeekSchedule').length,0);
});

test('a reply saved while the app was away is picked up instead of asked twice',async()=>{
  let sentId;
  const answeredSession=()=>({version:1,requestId:sentId,turns:[{role:'user',text:'Move my long run'},{role:'assistant',text:'Saved answer'}],reply:{answer:'Saved answer',model:'sonnet'}});
  const h=harness('AskCoach.tsx','AskCoach',{},async(route,body)=>{sentId=body.requestId;throw new Error('Load failed');},async()=>({session:sentId?answeredSession():{version:0,turns:[]}}));
  await h.ready;h.type('Move my long run');await h.submit();
  assert.equal(h.calls.length,1);
  assert.match(h.text(),/Saved answer/);
  assert.equal(h.find(n=>n.type==='textarea').props.value,'');
  assert.doesNotMatch(h.text(),/back in the box/);
});

test('an out-of-date screen catches up and sends once more without an error',async()=>{
  let h,attempts=0;
  h=harness('AskCoach.tsx','AskCoach',{},async()=>{
    if(!attempts++)throw new h.ApiError(409,'Conversation changed in another tab. Reload the conversation before continuing.');
    return {answer:'Fresh answer',model:'sonnet',session:{version:4,turns:[{role:'user',text:'Shorter tomorrow'},{role:'assistant',text:'Fresh answer'}]}};
  },async()=>({session:{version:attempts?3:0,turns:[]}}));
  await h.ready;h.type('Shorter tomorrow');await h.submit();
  assert.equal(h.calls.length,2);
  assert.equal(h.calls[1][1].sessionVersion,3);
  assert.equal(h.calls[0][1].requestId,h.calls[1][1].requestId);
  assert.match(h.text(),/Fresh answer/);
  assert.doesNotMatch(h.text(),/another tab/);
});

test('sending the same words again after a failure reuses the request id',async()=>{
  const h=harness('AskCoach.tsx','AskCoach',{},async()=>{throw new Error('offline');});
  await h.ready;h.type('Plan my week');await h.submit();await h.submit();
  assert.equal(new Set(h.calls.map(c=>c[1].requestId)).size,1);
});

test('arriving from a race’s course starts the question and leaves sending to the runner',async()=>{
  const opened=search=>harness('AskCoach.tsx','AskCoach',{},undefined,undefined,search);
  const h=opened('?ask=race');await h.ready;
  assert.equal(h.find(n=>n.type==='textarea').props.value,'How should I train for my race’s course?');
  assert.equal(h.calls.length,0);
  const other=opened('?ask=<script>');await other.ready;
  assert.equal(other.find(n=>n.type==='textarea').props.value,'');
});
