"use client";
import Link from 'next/link';
import { useLab } from '@/lib/api';
import { catalog } from '@/lib/catalog';
import { Chart } from './TrainingCharts';
import { dayShift, fillDates } from '@/lib/chart-data';
import { shortDate } from '@/lib/format';
import type { Vo2Info } from '@/lib/types';

// Garmin does not share its VO2 max on this connection, so the trend is the
// app's own estimate from pace and heart rate. It is always labelled as that,
// and set beside the watch's number when the athlete has typed one in.
export function Vo2Trend(){
 const result=useLab('/fitness',catalog.fitness);
 if(result.source!=='api')return <article className="chart-card fig vo2-empty"><h3 className="fig-title">VO₂ max</h3><p className="chart-summary">Your VO₂ max trend shows here once your data loads.</p></article>;
 const info=result.data as typeof result.data & Vo2Info;
 const estimated=info.vo2Source==='estimate';
 const basis=info.vo2Basis;
 const watch=info.watchVo2max ?? null;
 const end=result.data.meta.asOf.slice(0,10),start=dayShift(end,-89);
 const readings=result.data.vo2.filter(r=>r.date>=start&&r.date<=end&&Number.isFinite(r.value)&&r.value>0);
 if(!readings.length)return <article className="chart-card fig vo2-empty"><h3 className="fig-title">VO₂ max</h3>
  <p className="chart-summary">Garmin does not share its VO₂ max with this app, so the app estimates one from your runs. It needs {basis?.missing || 'a few steady runs with heart rate'} first.</p>
  <p className="quiet">Refresh Garmin data after your next few runs and it will appear here.</p></article>;
 const latest=[...readings].sort((a,b)=>b.date.localeCompare(a.date))[0];
 const data=fillDates(readings,90,end).map(r=>({...r,label:shortDate(r.date)}));
 const gap=watch!=null?latest.value-watch:null;
 return <section className="vo2-trend">
  <p className="vo2-latest"><strong className="num">{latest.value.toFixed(1)}</strong> <span>{estimated?'app estimate':'mL/kg/min'} on {shortDate(latest.date)}</span></p>
  {estimated&&<p className="vo2-compare">{watch!=null
   ? <>Your watch says <strong>{watch}</strong>. The app’s estimate is {Math.abs(gap!)<0.5?'level with it':`${Math.abs(gap!).toFixed(1)} ${gap!>0?'higher':'lower'}`}.</>
   : <>Garmin does not share its number with the app. <Link href="/settings">Add what your watch shows</Link> to compare the two.</>}</p>}
  <Chart title={estimated?'VO₂ max estimate, last 90 days':'VO₂ max, last 90 days'}
   description={estimated
    ? `Each point is the middle value of your runs over the previous ${basis?.windowDays ?? 28} days, worked out from pace against heart rate. Missing dates stay gaps.`
    : 'Garmin running estimates over the last 90 days. Missing dates stay gaps; no interpolation or invented readings.'}
   data={data} series={[{key:'value',name:estimated?'VO₂ max estimate':'VO₂ max',unit:'mL/kg/min',color:'var(--brand)'}]}
   summary={`${new Set(readings.map(r=>r.date)).size} days with readings, ${shortDate(start)} to ${shortDate(end)}.`} />
  {estimated&&basis&&<details className="chart-more"><summary>How this estimate works</summary>
   <p>On a steady run, heart rate shows how hard you are working as a share of your maximum, and pace shows how much oxygen that work costs. Dividing one by the other gives the oxygen you could use flat out. Pace is corrected for heat first, so a hot day does not read as lost fitness.</p>
   <p>It uses a maximum heart rate of {basis.maxHeartRate!=null?Math.round(basis.maxHeartRate):'unknown'} ({basis.maxHeartRateSource}) and a resting heart rate of {basis.restingHeartRate!=null?Math.round(basis.restingHeartRate):'unknown'} ({basis.restingHeartRateSource}). The latest value is the middle of {basis.runsUsed} runs.</p>
   <p>Expect it to read a few points lower than a watch and to move more slowly. It leans low because it uses your overnight resting heart rate, and because easy runs in warm weather push heart rate up. The trend is more useful than the exact number. Runs under 20 minutes, very easy jogs and all-out efforts are left out because they give unreliable readings.</p>
  </details>}
 </section>;
}
