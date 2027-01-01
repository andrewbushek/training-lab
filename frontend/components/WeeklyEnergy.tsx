"use client";
import { useState } from 'react';
import { postJson, useLab } from '@/lib/api';
import { Chart } from './TrainingCharts';
import { shortDate } from '@/lib/format';
import { catalog } from '@/lib/catalog';
type Day={date:string;intake:number|null;intakeComplete:boolean;mealCount:number;burn:number|null;workoutCalories:number|null;workouts:number;balance:number|null;status:string};
type Week={start:string;days:Day[];completeDays:number;balance:number|null;partialBalance:number|null};
const num=(n:number)=>Math.round(n).toLocaleString();
const kcal=(n:number|null)=>n==null?'Unavailable':`${num(n)} kcal`;
const signedKcal=(n:number)=>`${n>0?'+':n<0?'−':''}${num(Math.abs(n))}`;
const verdict=(n:number)=>n<0?'estimated deficit':n>0?'estimated surplus':'balanced';
const dayName=(iso:string)=>new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short'});
function dayStatus(d:Day):{label:string;tone:'done'|'part'|'none'}{
 if(d.intakeComplete)return{label:'Fully logged',tone:'done'};
 if(d.status==='today-in-progress')return{label:'Today, in progress',tone:'part'};
 if(d.mealCount>0)return{label:'Partly logged',tone:'part'};
 return{label:'No food logged',tone:'none'};
}
export function WeeklyEnergy({review=false}:{review?:boolean}){
 const data=useLab('/notes',catalog.notes as typeof catalog.notes & {energy?:{weeks:Week[];basis:string}});
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 async function mark(d:Day){if(busy)return;setBusy(true);setError('');try{await postJson('/health-log',{requestId:crypto.randomUUID(),kind:'weekly-review',title:'Daily intake review',occurredAt:new Date().toISOString(),intakeCompleteDate:d.date,intakeComplete:!d.intakeComplete,notes:''});data.reload();}catch(e){setError(e instanceof Error?e.message:'Could not save review.');}finally{setBusy(false);}}
 const [selected,setSelected]=useState('');
 const [chartsOpen,setChartsOpen]=useState(false);
 const weeks=data.source==='api'&&!data.data.meta.sample?data.data.energy?.weeks:undefined;
 const week=weeks?.find(w=>w.start===selected)||weeks?.[0];
 if(!week)return <div className="energy">
  <header className="today-top"><h1>Energy</h1></header>
  <section className="energy-hero" aria-label="This week">
   <p className="energy-lede is-headline">Nothing to compare yet</p>
   <p className="energy-explain">Eaten versus burned is not available until your latest data loads. It needs your own Garmin days and logged meals, so sample data has no balance.</p>
   <div className="hero-actions"><a className="btn" href="/health/">Log a meal</a></div>
  </section>
 </div>;
 const rows=week.days.map(d=>({label:shortDate(d.date),burn:d.burn,balance:d.balance,workoutCalories:d.workoutCalories,completeIntake:d.intakeComplete?d.intake:null,partialIntake:!d.intakeComplete?d.intake:null}));
 // Totals only over days the server already cleared for a balance.
 const matched=week.days.filter(d=>d.balance!=null&&d.intake!=null&&d.burn!=null);
 const eaten=matched.reduce((n,d)=>n+(d.intake||0),0),burned=matched.reduce((n,d)=>n+(d.burn||0),0);
 const net=week.balance??week.partialBalance;
 const logged=week.days.filter(d=>d.intake!=null),burnDays=week.days.filter(d=>d.burn!=null);
 const scale=Math.max(1,...week.days.flatMap(d=>[d.intake||0,d.burn||0]));
 const heroScale=Math.max(1,eaten,burned);
 return <div className="energy">
  <header className="today-top energy-top"><h1>Energy</h1><div className="energy-week"><label className="sr-only" htmlFor="energy-week">Week beginning</label><select id="energy-week" value={week.start} onChange={e=>setSelected(e.target.value)}>{weeks!.map(w=><option key={w.start} value={w.start}>Week of {shortDate(w.start)}</option>)}</select></div></header>

  <section className="energy-hero" aria-label="This week, eaten versus burned">
   {matched.length?<>
    <p className="energy-lede">{matched.length===7?'All seven days, fully logged':`Across ${matched.length} fully logged ${matched.length===1?'day':'days'}`}</p>
    <div className="energy-versus">
     <div><span className="vital-label">Eaten</span><p><span className="num">{num(eaten)}</span><small>kcal</small></p><span className="versus-track" aria-hidden="true"><i className="is-eaten" style={{width:`${eaten/heroScale*100}%`}}/></span></div>
     <div><span className="vital-label">Burned</span><p><span className="num">{num(burned)}</span><small>kcal</small></p><span className="versus-track" aria-hidden="true"><i style={{width:`${burned/heroScale*100}%`}}/></span></div>
    </div>
    {net!=null&&<p className="energy-net"><strong className="num">{signedKcal(net)}</strong><span>kcal · {verdict(net)}</span></p>}
    <p className="energy-explain">{net!=null&&matched.length>1?`About ${signedKcal(net/matched.length)} kcal a day. `:''}{week.completeDays}/7 complete comparison days{week.balance==null?'. This covers matched days only, not the full week':''}. Today stays in progress.</p>
   </>:<>
    <p className="energy-lede is-headline">No fully logged days yet</p>
    <div className="energy-versus">
     <div><span className="vital-label">Logged so far</span><p><span className="num">{logged.length?num(logged.reduce((n,d)=>n+(d.intake||0),0)):'–'}</span><small>kcal</small></p></div>
     <div><span className="vital-label">Burned so far</span><p><span className="num">{burnDays.length?num(burnDays.reduce((n,d)=>n+(d.burn||0),0)):'–'}</span><small>kcal</small></p></div>
    </div>
    <p className="energy-explain">There is no balance yet, because partial food logs never count as a deficit. Tick a day below once everything you ate and drank is logged.</p>
    <div className="hero-actions"><a className="btn" href="/health/">Log a meal</a></div>
   </>}
  </section>

  <section aria-label="Days this week">
   <div className="section-head"><h2>Days</h2><a href="/health/">Add or edit meals</a></div>
   {review&&<p className="hint">Tick a day only after logging all its food and drinks. Changing that day’s meals clears the tick. Missing meals never count as zero.</p>}
   <ol className="energy-day-list">{week.days.map(d=>{const status=dayStatus(d);return <li key={d.date}><div className="energy-day" data-tone={status.tone}>
    <div className="energy-day-head"><h3>{dayName(d.date)}</h3><span className="day-status">{status.label}</span></div>
    <div className="energy-pair">
     <span className="pair-label">Eaten</span><span className="pair-track" aria-hidden="true"><i className={d.intakeComplete?'is-eaten':'is-eaten is-partial'} style={{width:`${(d.intake||0)/scale*100}%`}}/></span><span className="pair-value">{d.intake==null?'–':num(d.intake)}</span>
     <span className="pair-label">Burned</span><span className="pair-track" aria-hidden="true"><i style={{width:`${(d.burn||0)/scale*100}%`}}/></span><span className="pair-value">{d.burn==null?'–':num(d.burn)}</span>
    </div>
    <p className="energy-day-note">{d.balance==null?'No balance for this day':`${signedKcal(d.balance)} kcal · ${verdict(d.balance)}`}{d.workouts?` · ${d.workouts} ${d.workouts===1?'workout':'workouts'}${d.workoutCalories==null?'':`, ${kcal(d.workoutCalories)} already in burn`}`:''}</p>
    {review&&d.mealCount>0&&<label className="check-row"><input type="checkbox" checked={d.intakeComplete} disabled={busy} onChange={()=>void mark(d)}/><span>I logged all food and drinks with calorie values for {dayName(d.date)}.</span></label>}
   </div></li>;})}</ol>
   {error&&<p role="alert" className="error">{error}</p>}
  </section>

  <div className="fold-group">
   <details className="fold" onToggle={e=>setChartsOpen(e.currentTarget.open)}><summary>Charts</summary>
    {chartsOpen&&<>
     <Chart title="Intake and total burn" description="Daily kcal. Partial food logs are shown separately and never treated as a deficit. Garmin total burn already includes exercise." data={rows} series={[
     {key:'completeIntake',name:'Complete intake',unit:'kcal',color:'var(--olive)',kind:'bar'},
     {key:'partialIntake',name:'Partial intake · not comparable',unit:'kcal',color:'var(--chart-blue)',kind:'bar'},
     {key:'burn',name:'Garmin total burn',unit:'kcal',color:'var(--heat)'}]} summary={`${week.days.filter(d=>d.burn!=null).length} days with burn · ${week.completeDays} complete comparison days. Missing values stay gaps.`}/>
     <div className="chart-grid" style={{marginTop:16}}><Chart zeroBaseline yDomain={["auto", "auto"]} title="Deficit / surplus" description="Intake minus total burn, only on confirmed complete days before today. Below zero is an estimated deficit; above zero is a surplus." data={rows} series={[{key:'balance',name:'Estimated balance',unit:'kcal',color:'var(--steel)',kind:'bar'}]} summary={`${week.completeDays} eligible days. Incomplete days have no balance.`}/>
     <Chart title="Exercise energy" description="Workout calories for context. Already included in Garmin total burn; do not add these again." data={rows} series={[{key:'workoutCalories',name:'Recorded workouts',unit:'kcal',color:'var(--chart-blue)',kind:'bar'}]} summary={`${week.days.reduce((n,d)=>n+d.workouts,0)} workouts recorded. Missing calories stay unavailable.`}/></div>
    </>}
   </details>
   <details className="fold"><summary>How this is worked out</summary>
    <p>Eaten is the food you logged. Burned is Garmin’s total for the day, which already includes exercise, so workout calories are shown for context and never added again.</p>
    <p>A balance is intake minus total burn, worked out only for days you confirmed as fully logged, before today. Partial food logs never count as a deficit, and missing values stay blank.</p>
    <p>Photo nutrition and Garmin burn are estimates, not measurements.</p>
   </details>
  </div>
 </div>;
}
