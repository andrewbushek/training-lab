"use client";
import { useEffect, useRef, useState } from 'react';
import { postJson } from '@/lib/api';
import { preparePhoto } from '@/lib/prepare-photo';
import { saveMedia } from '@/lib/media';
import { protectDraftNavigation } from '@/lib/media-navigation';
import { browserOffset, localNow, mealLabel, readPhotoTime, sameMeal, type PhotoTime } from '@/lib/meal-photo-time';

type Estimate = {calories:number; caloriesLow:number; caloriesHigh:number; proteinG:number; carbsG:number; fatG:number; explanation:string};
type Photo = {id:string; file:File; url:string; time:PhotoTime|null; prepared?:Blob; uploaded?:boolean};
type Meal = {stage?:'preparing'|'uploading'|'analyzing'|'review'|'failed'|'saved';id:string; photos:Photo[]; title:string; local:string; offset:string; caption:string; estimate?:Estimate; calories:string; proteinG:string; carbsG:string; fatG:string; reviewed:boolean; error?:string; saved?:boolean; payload?:Record<string,unknown>};
// "Tue 10 Nov, 9:43 am" from the photo's own local clock time; no timezone conversion.
const DAYS=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'], MONTHS=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function photoTaken(local:string){const d=new Date(local+':00Z');if(!Number.isFinite(d.getTime()))return local.replace('T',' ');const h=d.getUTCHours();return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}, ${h%12||12}:${String(d.getUTCMinutes()).padStart(2,'0')} ${h<12?'am':'pm'}`;}
const fresh = (p?:Photo):Meal => ({id:crypto.randomUUID(),photos:p?[p]:[],title:p?.time?mealLabel(p.time.local):'Meal — check time',local:p?.time?.local||localNow(),offset:p?.time?.offset||browserOffset(),caption:'',calories:'',proteinG:'',carbsG:'',fatG:'',reviewed:false});
export function DailyMealPhotos({onSaved}:{onSaved:()=>void}) {
  const [meals,setMeals] = useState<Meal[]>([]), [busy,setBusy] = useState(false), [message,setMessage] = useState(''), [description,setDescription] = useState('');
  const rows = useRef<Meal[]>([]), lock = useRef(false), alive = useRef(true), urls = useRef<string[]>([]);
  const update = (next:Meal[]) => { rows.current=next; if(alive.current)setMeals(next); };
  const change = (id:string,patch:Partial<Meal>) => update(rows.current.map(m=>m.id===id?{...m,...patch}:m));
  useEffect(()=>{alive.current=true;return ()=>{alive.current=false;urls.current.forEach(URL.revokeObjectURL);};},[]);
  const pending=meals.some(m=>!m.saved&&(m.photos.length>0||Boolean(m.caption.trim())));
  useEffect(()=>{if(pending||busy||description.trim())return protectDraftNavigation();},[pending,busy,description]);
  async function analyze(id:string) {
    const m=rows.current.find(m=>m.id===id); if(!m||(!m.photos.length&&!m.caption.trim())||m.saved||m.payload)return;
    change(id,{error:undefined,reviewed:false,stage:'preparing'});
    try {
      // Upload sequentially with stable IDs and prepared bytes for safe retries.
      for(const p of m.photos){
        if(!alive.current)return;
        change(id,{stage:'preparing'});setMessage(`Getting photo ${m.photos.indexOf(p)+1} of ${m.photos.length} ready for ${m.title}…`);
        p.prepared ||= await preparePhoto(p.file);
        if(!alive.current)return;
        if(!p.uploaded){change(id,{stage:'uploading'});setMessage(`Uploading photo ${m.photos.indexOf(p)+1} of ${m.photos.length} to private storage…`);await saveMedia(p.id,p.prepared,'health');p.uploaded=true;}
      }
      if(!alive.current)return;
      change(id,{stage:'analyzing'});setMessage(`Estimating ${m.title} with Anthropic…`);
      const estimate=await postJson<Estimate>('/meal-analysis',{mediaIds:m.photos.slice(0,3).map(p=>p.id),caption:m.caption});
      if(alive.current)change(id,{stage:'review',estimate,calories:String(estimate.calories),proteinG:String(estimate.proteinG),carbsG:String(estimate.carbsG),fatG:String(estimate.fatG)});
    }catch(e){if(alive.current)change(id,{stage:'failed',error:e instanceof Error?e.message:'The estimate failed. Your draft is still here.'});}
  }
  async function choose(files:File[]) {
    if(lock.current||!files.length)return;
    if(files.length+rows.current.reduce((n,m)=>n+m.photos.length,0)>20){setMessage('Choose up to 20 photos at a time. Save these meals, then add more.');return;}
    lock.current=true;setBusy(true);setMessage('Reading your photos…');
    try{
      const incoming:Photo[]=[];
      for(const file of files){
        // Metadata stays on this device. Resized upload strips all metadata.
        if(file.size>8*1024*1024||!['image/jpeg','image/png','image/webp'].includes(file.type))throw Error('Choose JPEG, PNG or WebP photos up to 8 MB each. Export HEIC photos as JPEG first.');
        const time=readPhotoTime(await file.arrayBuffer()),url=URL.createObjectURL(file);urls.current.push(url);
        incoming.push({id:crypto.randomUUID(),file,url,time});
      }
      if(!alive.current)return;
      incoming.sort((a,b)=>(a.time?.local||'').localeCompare(b.time?.local||''));
      const added:Meal[]=[];
      for(const p of incoming){const m=added.find(m=>m.photos.length<10&&sameMeal(m.photos[0].time,p.time));if(m)m.photos.push(p);else added.push({...fresh(p),caption:description.trim()});}
      update([...rows.current,...added]);setDescription('');
      for(const m of added){if(!alive.current)break;await analyze(m.id);}
      if(alive.current)setMessage('Check each meal below, then save. Photos of the same meal belong on one card; different meals need their own. Nothing is added to your meal log until you save.');
    }catch(e){if(alive.current)setMessage(e instanceof Error?e.message:'Could not read photos.');}
    finally{lock.current=false;if(alive.current)setBusy(false);}
  }
  function move(photoId:string,from:string,to:string){
    const source=rows.current.find(m=>m.id===from)!,photo=source.photos.find(p=>p.id===photoId)!;
    const destination=to==='new'?fresh():rows.current.find(m=>m.id===to)!;
    if(destination.photos.length>=10){setMessage('A meal can have up to 10 photos.');return;}
    const invalidate={estimate:undefined,calories:'',proteinG:'',carbsG:'',fatG:'',reviewed:false,error:undefined};
    const next=rows.current.map(m=>m.id===from?{...m,photos:m.photos.filter(p=>p.id!==photoId),...invalidate}:m.id===to?{...m,photos:[...m.photos,photo],...invalidate}:m);
    if(to==='new')next.push({...destination,photos:[photo],local:photo.time?.local||source.local,offset:photo.time?.offset||source.offset,title:photo.time?mealLabel(photo.time.local):'Meal — check time'});
    update(next.filter(m=>m.photos.length||m.caption.trim()));setMessage('Grouping changed. Get a new estimate for those meals, or enter the numbers yourself, before you confirm.');
  }
  async function retry(id:string){if(lock.current)return;lock.current=true;setBusy(true);await analyze(id);lock.current=false;if(alive.current){setBusy(false);const m=rows.current.find(m=>m.id===id);setMessage(m?.stage==='review'?'Check the meal below, then save. Nothing is added to your meal log until you save.':'');}}
  async function saveAll(event:React.FormEvent){
    event.preventDefault();if(lock.current)return;
    const todo=rows.current.filter(m=>!m.saved&&(m.photos.length||m.caption.trim()));
    if(!todo.length||todo.some(m=>!m.reviewed))return;
    lock.current=true;setBusy(true);setMessage('Saving…');
    try{
      for(const m of todo){
        if(!alive.current)break;
        if(!m.payload){
          if(!/^[+-](0\d|1[0-4]):[0-5]\d$/.test(m.offset))throw Error('Use a UTC offset such as -03:00.');
          const occurredAt=m.local+':00'+m.offset;if(!Number.isFinite(Date.parse(occurredAt)))throw Error('Check each meal date and time.');
          const numeric=(s:string)=>s.trim()===''?undefined:Number(s);
          m.payload={requestId:m.id,kind:'meal',title:m.title.trim()||'Meal',occurredAt,notes:m.caption,mediaIds:m.photos.map(p=>p.id),calories:numeric(m.calories),proteinG:numeric(m.proteinG),carbsG:numeric(m.carbsG),fatG:numeric(m.fatG),nutritionSource:m.estimate?(m.photos.length?'photo-estimate-reviewed':'text-estimate-reviewed'):'manual',...(m.estimate?{nutritionEstimate:m.estimate}:{})};
          change(m.id,{payload:m.payload});
        }
        for(const p of m.photos){if(!p.uploaded){p.prepared ||= await preparePhoto(p.file);await saveMedia(p.id,p.prepared,'health');p.uploaded=true;}}
        if(!alive.current)break;
        await postJson('/health-log',m.payload);change(m.id,{saved:true,stage:'saved',error:undefined});onSaved();
      }
      if(alive.current)setMessage('Saved to your meal log. Saved meals are locked so they cannot be added twice.');
    }catch(e){if(alive.current)setMessage((e instanceof Error?e.message:'Save failed.')+' Meals already saved stay saved. Saving again only sends the ones that are left.');}
    finally{lock.current=false;if(alive.current)setBusy(false);}
  }
  const drafts=meals.filter(m=>!m.saved&&(m.photos.length>0||Boolean(m.caption.trim()))).length;
  const stageLabel={preparing:'Getting photos ready',uploading:'Uploading privately',analyzing:'Estimating with Anthropic',review:'Ready to check',failed:'No estimate yet',saved:'Saved to your log'};
  return <section className="daily-meals" aria-label="Log a meal">
    <div className="composer-box">
      <label className="sr-only" htmlFor="meal-description">What did you eat?</label>
      <textarea id="meal-description" maxLength={4000} disabled={busy} value={description} onChange={e=>setDescription(e.target.value)} placeholder="What did you eat? For example: two eggs, toast and coffee." />
      <div className="composer-bar">
        <label className={`composer-tool${busy?' is-disabled':''}`}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.6"/><path d="m4 18 5-5 4 4 3-3 4 4"/></svg><span>Photos</span><input aria-label="Choose daily meal photos" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={busy} onChange={e=>{const files=Array.from(e.target.files||[]);e.target.value='';void choose(files);}} /></label>
        <label className={`composer-tool${busy?' is-disabled':''}`}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 8h3l1.5-2.5h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1Z"/><circle cx="12" cy="13" r="3.4"/></svg><span>Camera</span><input aria-label="Take meal photo" type="file" accept="image/jpeg" capture="environment" disabled={busy} onChange={e=>{const files=Array.from(e.target.files||[]);e.target.value='';void choose(files);}} /></label>
        <button type="button" className={drafts?'btn-ghost composer-go':'btn composer-go'} disabled={busy||!description.trim()} onClick={()=>{const m={...fresh(),title:mealLabel(localNow()),caption:description.trim()};update([...rows.current,m]);setDescription('');void retry(m.id);}}>Get estimate</button>
      </div>
    </div>
    <p className="upload-disclosure">Choosing photos sends them and your description to Anthropic for an estimate right away. Text on its own is only sent when you tap Get estimate. Nothing is added to your meal log until you save.</p>
    <details className="more upload-details"><summary>How photos, grouping and privacy work</summary><p>When you choose photos, resized copies upload to your private storage, and up to 3 photos per suggested meal go to Anthropic with the description for a nutrition estimate. Capture times stay on your device; GPS and other metadata are stripped.</p><p>Photos taken within 45 minutes of each other are suggested as one meal. Photos without a capture time are grouped for you to check; times are never guessed from file dates. Meal names are suggestions. Check the grouping, dates and time zone before saving.</p><p>You can add up to 20 photos at a time, covering several meals. JPEG, PNG or WebP, up to 8 MB each. Export HEIC photos as JPEG first.</p></details>
    {message&&<p className="meal-progress" role="status" aria-live="polite">{busy&&<span className="voice-spinner" aria-hidden="true"/>}<span>{message}</span></p>}
    <form onSubmit={saveAll} className="meal-drafts">
      {meals.map((m,index)=><div className="meal-review" data-stage={m.stage||'review'} key={m.id}><fieldset className="meal-review-fields" disabled={busy||m.saved||Boolean(m.payload)}><legend>{m.saved?'Saved':'Review'} meal {index+1}</legend><p className="meal-stage"><i aria-hidden="true"/>{stageLabel[m.stage||'review']}</p>
        {m.photos.length>0&&<div className={`meal-photo-grid${m.photos.length>1?' is-multi':''}`}>{m.photos.map(p=><div key={p.id}><img src={p.url} alt={`Meal ${index+1} photo`} /><p className="quiet" title={p.time?.source}>{p.time?<>Photo taken <time dateTime={p.time.local}>{photoTaken(p.time.local)}</time>{p.time.offset?'':'. Time zone missing, so check the UTC offset below.'}</>:'No capture time'}</p><label>Belongs to<select aria-label={`Assign photo ${m.photos.indexOf(p)+1} from meal ${index+1}`} value={m.id} onChange={e=>move(p.id,m.id,e.target.value)}>{(m.saved||m.payload)&&<option value={m.id}>{m.title}</option>}{meals.filter(g=>!g.saved&&!g.payload).map((g,i)=><option key={g.id} value={g.id}>{g.title} ({i+1})</option>)}<option value="new">A new, separate meal</option></select></label></div>)}</div>}
        {m.photos.length>3&&<p className="meal-note">Only the first 3 photos are analyzed as views of this meal; all {m.photos.length} are attached. Move other meals to their own cards, and check for missing foods.</p>}
        <label>Meal name<input maxLength={140} value={m.title} onChange={e=>change(m.id,{title:e.target.value,reviewed:false})}/></label>
        <div className="meal-when"><label>When you ate<input required type="datetime-local" value={m.local} onChange={e=>change(m.id,{local:e.target.value,reviewed:false})}/></label><label>UTC offset<input required pattern="[+-](0[0-9]|1[0-4]):[0-5][0-9]" placeholder="-03:00" value={m.offset} onChange={e=>change(m.id,{offset:e.target.value,reviewed:false})}/></label></div>
        {m.photos.some(p=>!p.time)&&<p className="meal-note">A photo here has no capture time, so this is the time on your device now. Change it if you ate earlier.</p>}
        <label>What you ate<textarea placeholder="Foods, portions, sauces, or how much of the plate you ate" maxLength={4000} value={m.caption} onChange={e=>change(m.id,{caption:e.target.value,estimate:undefined,calories:'',proteinG:'',carbsG:'',fatG:'',reviewed:false})}/></label>
        {m.error&&<p role="alert" className="meal-error">{m.error} Try again or enter the numbers yourself; no estimate is assumed.</p>}
        {m.estimate&&<div className="meal-estimate"><p className="estimate-figure"><span className="num">{m.calories||'–'}</span><span>kcal</span></p><p className="estimate-why">Rough estimate: {m.estimate.caloriesLow}–{m.estimate.caloriesHigh} kcal. {m.estimate.explanation}</p></div>}
        <div className="macro-grid">{(['calories','proteinG','carbsG','fatG'] as const).map(k=><label key={k}>{{calories:'Calories',proteinG:'Protein (g)',carbsG:'Carbs (g)',fatG:'Fat (g)'}[k]}<input type="number" inputMode="decimal" min="0" max={k==='calories'?10000:k==='carbsG'?2000:1000} step={k==='calories'?1:'any'} value={m[k]} onChange={e=>change(m.id,{[k]:e.target.value,reviewed:false})}/></label>)}</div>
        <button type="button" className="btn-ghost meal-again" onClick={()=>void retry(m.id)}>{m.estimate?'Estimate again':m.stage==='failed'?'Try the estimate again':'Get an estimate'}</button>
        <label className="check-row"><input type="checkbox" checked={m.reviewed} onChange={e=>change(m.id,{reviewed:e.target.checked})}/><span>I checked the grouping, date and time, portions and numbers. Everything here is one meal, not separate servings.</span></label>
      </fieldset></div>)}
      {pending&&<button className="btn meal-save" disabled={busy||meals.some(m=>!m.saved&&!m.reviewed)}>{busy?'Working…':drafts===1?'Save meal':`Save ${drafts} meals`}</button>}
      {pending&&!busy&&meals.some(m=>!m.saved&&!m.reviewed)&&<p className="hint">Tick the box on each meal to confirm you checked it.</p>}
    </form>
    {meals.length>0&&<button type="button" className="btn-ghost meal-clear" disabled={busy} onClick={()=>{if(pending&&!confirm('Discard these unsaved meal drafts? Uploaded photos remain in your private media library.'))return;urls.current.forEach(URL.revokeObjectURL);urls.current=[];update([]);setMessage('');}}>{pending?'Discard drafts':'Log another meal'}</button>}
  </section>;
}
