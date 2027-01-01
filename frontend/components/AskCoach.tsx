"use client";

import { VoiceMessage } from "@/components/VoiceMessage";
import { WeekSchedule } from "@/components/WeekSchedule";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, postJson } from "@/lib/api";
import type { PlanResponse, PlanPreferences } from "@/lib/types";

type Turn = { role: "user" | "assistant"; text: string };
type Session = {version:number;turns:Turn[];reply?:Reply;weekOffset?:number;accepted?:boolean;requestId?:string};
type Proposal = PlanResponse & { carriedOver?: boolean };
type Reply = {answer:string; model:string; proposal?:Proposal; preferences?:PlanPreferences; proposalRejected?:boolean; session?:Session};

export const MAX_MESSAGE_CHARS = 6000;
const STARTERS = ["Plan my week", "How is my recovery looking?", "What should I do today?", "How do I train for my race?"];
const WEEK_FEEL: Record<string, string> = { normal: "Normal week", recovery: "Recovery week", hard: "Hard week", sharpening: "Sharpening week" };
const RUN_WORKOUTS: Record<string, string> = { balanced: "workouts included", easy: "easy running only" };
const EQUIPMENT: Record<string, string> = { bodyweight: "no equipment", dumbbells: "dumbbells at home", gym: "at a gym" };

function weekLabel(start: string): string {
  const first = new Date(`${start}T12:00:00Z`);
  if (Number.isNaN(first.getTime())) return start;
  const last = new Date(first.getTime() + 6 * 86400000);
  const day = (value: Date, month: boolean) => value.toLocaleDateString(undefined, { timeZone: "UTC", day: "numeric", ...(month ? { month: "short" } : {}) });
  return `${day(first, true)} – ${day(last, first.getUTCMonth() !== last.getUTCMonth())}`;
}

export function AskCoach() {
  const [question, setQuestion] = useState("");
  const [turns,setTurns] = useState<Turn[]>([]);
  const [reply,setReply] = useState<Reply|null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState("");
  const [applying,setApplying] = useState(false);
  const [accepted,setAccepted] = useState(false);
  const [rejected,setRejected] = useState(false);
  const [voiceActive,setVoiceActive] = useState(false);
  const lock=useRef(false);
  // The box grows with what is typed, a line at a time, up to its CSS max-height.
  const box=useRef<HTMLTextAreaElement|null>(null);
  const [multiline,setMultiline]=useState(false);
  useEffect(()=>{
    const el=box.current; if(!el) return;
    el.style.height='auto';
    const max=parseFloat(getComputedStyle(el).maxHeight)||Infinity;
    el.style.height=`${Math.min(el.scrollHeight+2,max)}px`;
    el.style.overflowY=el.scrollHeight+2>max?'auto':'hidden';
    setMultiline(el.scrollHeight>60);
  },[question]);
  const end=useRef<HTMLDivElement|null>(null);
  const latest=useRef<HTMLElement|null>(null);
  const [version,setVersion]=useState<number|null>(null);
  const [weekOffset,setWeekOffset]=useState(0);
  const [loading,setLoading]=useState(true);
  function restore(session:Session){setVersion(session.version);setTurns(session.turns);setReply(session.reply||null);setWeekOffset(session.weekOffset||0);setAccepted(Boolean(session.accepted));}
  // The last message sent and its id. Sending the same words again reuses the
  // id, so a reply the server already saved comes back instead of a duplicate.
  const lastSend=useRef<{text:string;id:string}|null>(null);
  const failed=useRef(false);
  async function fetchSession(){return (await postJson<{session:Session}>("/coach",{question:"Load saved conversation",action:"load"})).session;}
  // True when the saved conversation already holds Coach's reply to the last message.
  function answered(session:Session){return Boolean(lastSend.current&&session.requestId===lastSend.current.id&&session.reply);}
  function settle(session:Session){
    restore(session);
    if(answered(session)){setQuestion(current=>current===lastSend.current?.text?"":current);setError("");failed.current=false;lastSend.current=null;}
  }
  async function loadConversation(){
    setLoading(true);setError("");
    try{settle(await fetchSession());}
    catch{setError("Could not open your conversation. Check your connection and try again; your saved plan is unchanged.");}
    finally{setLoading(false);}
  }
  useEffect(()=>{void loadConversation();},[]);
  // Arriving from a run ("Talk to Coach about this run") or a race's course: start
  // the message for the runner. This app is a static export, so the address is read here in the
  // browser. Only the short label is used, and never over words already typed.
  useEffect(()=>{
    if(typeof window==="undefined"||!window.location?.search)return;
    const params=new URLSearchParams(window.location.search);
    if(params.get("ask")==="race")setQuestion(current=>current||"How should I train for my race’s course?");
    if(!params.get("about"))return;
    const label=(params.get("label")||"").replace(/[^\p{L}\p{N} .,:()'/-]/gu," ").replace(/\s+/g," ").trim().slice(0,80);
    setQuestion(current=>current||`About my ${label||"last session"}: `);
  },[]);
  // A reply can land while the phone is locked or the app is in the background,
  // where the answer never reaches this screen. On return, pick it up quietly.
  useEffect(()=>{
    if(typeof document==="undefined")return;
    const back=()=>{
      if(document.visibilityState!=="visible"||lock.current||!failed.current)return;
      fetchSession().then(session=>{if(!lock.current)settle(session);}).catch(()=>{});
    };
    document.addEventListener("visibilitychange",back);
    return ()=>document.removeEventListener("visibilitychange",back);
  },[]);
  // While waiting, keep the newest message in view. When Coach answers, show
  // the start of the answer rather than the bottom of a long proposal.
  useEffect(()=>{
    if(pending)end.current?.scrollIntoView?.({block:"nearest",behavior:"smooth"});
    else latest.current?.scrollIntoView?.({block:"start",behavior:"smooth"});
  },[turns.length,pending]);

  // One path for typed and spoken messages. Coach decides whether the message
  // calls for a schedule proposal; nothing is saved until it is accepted.
  async function send(raw: string) {
    const text = raw.trim().slice(0, MAX_MESSAGE_CHARS);
    if (!text || lock.current || version===null) { if (text && version===null) setQuestion(text); return; }
    lock.current=true;setPending(text);setError("");setRejected(false);setQuestion("");
    const id = lastSend.current?.text===text ? lastSend.current.id : crypto.randomUUID();
    lastSend.current={text,id};failed.current=false;
    let base:{version:number;turns:Turn[];draft?:PlanPreferences} = {version,turns,draft:!accepted?reply?.preferences:undefined};
    try {
      let result:Reply|undefined;
      for (let attempt=0;!result;attempt++) {
        try {
          result = await postJson<Reply>("/coach", { question:text, sessionVersion:base.version, requestId:id, ...(base.draft ? {draftPreferences:base.draft} : {}), history:base.turns.slice(-4).map(t=>({...t,text:t.text.slice(0,2000)})) });
        } catch (cause) {
          const status = cause instanceof ApiError ? cause.status : 0;
          // Out of date ("Conversation changed"), Coach briefly unavailable, or
          // the connection dropped. Each is worth one quiet second try; a busy
          // Coach, a rejected message or a plan the planner can't build is not.
          const stale = status===409 && /^Conversation changed/.test((cause as Error).message);
          if (attempt>=1 || !(stale || status===0 || status>=500)) throw cause;
          // The reply may already be saved even though it never reached this
          // screen. Look before asking Coach again.
          const saved = await fetchSession();
          restore(saved);
          if (answered(saved)) result = {...saved.reply!, session:saved};
          else base = {version:saved.version,turns:saved.turns,draft:!saved.accepted?saved.reply?.preferences:undefined};
        }
      }
      if(result.session)restore(result.session); else setTurns(current=>[...current,{role:"user",text},{role:"assistant",text:result.answer}]);
      setReply(previous=>result.proposal ? result : previous?.proposal ? {...previous,answer:result.answer} : result);
      if(result.proposal)setAccepted(Boolean(result.session?.accepted));
      setRejected(Boolean(result.proposalRejected));
      lastSend.current=null;
    } catch (cause) {
      // Put the message back so nothing typed or spoken is lost.
      setQuestion(text);failed.current=true;
      const status = cause instanceof ApiError ? cause.status : 0;
      setError(status===429 ? "Coach is still working on your last message. Yours is back in the box; send it again in a moment."
        : status===409 && !/^Conversation changed/.test((cause as Error).message) ? (cause as Error).message
        : status===0 ? "The connection dropped before Coach’s answer arrived. Your schedule is unchanged and your message is back in the box; send it again to pick up where it left off."
        : "Coach could not answer just now. Your schedule is unchanged and your message is back in the box.");
    } finally { lock.current=false;setPending(""); }
  }
  function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); return send(question); }
  function keys(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); void send(question); }
  }

  async function acceptProposal(){
    if(lock.current||!reply?.preferences||accepted)return;
    lock.current=true;setApplying(true);setError("");
    try{
      const saved=await postJson<PlanResponse>("/plan",{...reply.preferences,conversationVersion:version,weekOffset:reply.proposal?.basis?.weekOffset ?? weekOffset});
      setReply(current=>current ? {...current,proposal:saved,preferences:saved.preferences}:current);
      setAccepted(true);setVersion(v=>v===null?null:v+1);window.dispatchEvent(new Event("training-lab-data-refresh"));
    }catch(cause){
      const unconfirmed="Could not confirm the schedule update. Check the Plan tab before retrying; your proposal is still here.";
      if(!(cause instanceof ApiError&&cause.status===409)){setError(unconfirmed);return;}
      // The server refused because this screen was behind the saved conversation. Catch up so the next tap works.
      try{restore(await fetchSession());setError("The plan on screen was out of date, so nothing was saved. It’s refreshed now: check it and tap Use this plan again.");}
      catch{setError(unconfirmed);}
    }
    finally{lock.current=false;setApplying(false);}
  }

  const busy = Boolean(pending) || applying;
  const proposal = reply?.proposal, preferences = reply?.preferences;
  const empty = !loading && version!==null && turns.length===0 && !pending;
  return <section className="coach-chat" aria-label="Conversation with Coach">
    <div className="coach-thread" aria-live="polite">
      {loading&&<p className="coach-note" role="status">Opening your conversation…</p>}
      {version===null&&!loading&&<button className="btn" type="button" onClick={()=>void loadConversation()}>Retry loading conversation</button>}
      {empty&&<div className="coach-empty">
        <h1>What are we training for this week?</h1>
        <p>Tap the mic and tell me how the week looks: how you feel, what you want to hit, which days are out. I’ll come back with a plan you can accept or change.</p>
        <div className="coach-starters">{STARTERS.map(text=><button key={text} type="button" className="coach-starter" disabled={busy} onClick={()=>void send(text)}>{text}</button>)}</div>
      </div>}
      {turns.map((turn,i)=><article className={`coach-turn coach-turn-${turn.role}`} key={i} ref={i===turns.length-1?latest:undefined}><h2 className="sr-only">{turn.role==='user'?'You':'Coach'}</h2><p>{turn.text}</p></article>)}
      {pending&&<><article className="coach-turn coach-turn-user is-pending"><h2 className="sr-only">You</h2><p>{pending}</p></article>
        <div className="coach-turn coach-turn-assistant coach-thinking" role="status"><span className="sr-only">Coach is thinking</span><i aria-hidden="true"/><i aria-hidden="true"/><i aria-hidden="true"/></div></>}
      {rejected&&!pending&&<p className="coach-note" role="status">Coach suggested a schedule the planner can’t build as described. Ask it to adjust the days or distances.</p>}
      {proposal&&!pending&&<section className={`coach-proposal${accepted?' is-accepted':''}`} aria-label={accepted?'Saved plan':'Proposed plan'}>
        <header>
          <p className="eyebrow">{accepted?'Saved':'Proposed'} · {weekLabel(proposal.weekStart)}</p>
          <h2>{proposal.targetMiles!=null?`${Math.round(proposal.targetMiles)} miles`:'Your week'}{preferences?.availableDays?.length?` · ${preferences.availableDays.length} run days`:''}</h2>
          {proposal.carriedOver&&<p className="coach-note">This draft was made last week. It’s shown against this week’s dates.</p>}
        </header>
        {proposal.requestConflict&&<p className="coach-conflict" role="alert">What you asked for and what recovery allows don’t match yet. Talk it through with Coach before accepting. {proposal.forcedNote}</p>}
        <WeekSchedule plan={proposal}/>
        {preferences&&<details className="coach-proposal-detail"><summary>What this changes</summary>
          <dl className="proposal-changes"><dt>Weekly target</dt><dd>{preferences.mileageMiles??'Automatic'} mi</dd><dt>Run days</dt><dd>{preferences.availableDays.join(', ')||'None'}</dd><dt>Pinned distances</dt><dd>{Object.entries(preferences.runDayMiles||{}).map(([d,m])=>`${d}: ${m} mi`).join(' · ')||'Automatic'}</dd><dt>One-off runs</dt><dd>{Object.entries(preferences.datedRunMiles||{}).map(([d,m])=>`${d}: ${m.toFixed(1)} mi`).join(" · ")||"None"}</dd><dt>Intensity</dt><dd>{WEEK_FEEL[preferences.weekFeel]||"Normal week"}, {RUN_WORKOUTS[preferences.runWorkouts||"balanced"]||"workouts included"}</dd><dt>Full rest</dt><dd>{preferences.fullRestDays?.join(', ')||'None selected'}</dd><dt>Doubles</dt><dd>{preferences.doubleDays.join(', ')||'None'}</dd><dt>Rides</dt><dd>{[...Object.entries(preferences.rideDays||{}).map(([d,m])=>`${d}s: ${m} min`),...Object.entries(preferences.datedRides||{}).map(([d,m])=>`${d}: ${m} min`)].join(" · ")||"None"}</dd><dt>Strength</dt><dd>{preferences.strengthSessions?`${preferences.strengthSessions} a week, ${EQUIPMENT[preferences.strengthEquipment||"bodyweight"]||"no equipment"}`:"Off"}</dd></dl>
          <p className="quiet">Requested {proposal.requestedMiles ?? preferences.mileageMiles ?? 'automatic'} mi · logged + scheduled {(proposal.loggedMiles+proposal.plannedRunMiles).toFixed(1)} mi. These settings carry forward to later weeks until you change them. Completed activities are never rewritten.</p>
        </details>}
        <div className="coach-proposal-actions">
          <button className="btn" type="button" disabled={busy||accepted||Boolean(proposal.requestConflict)} onClick={()=>void acceptProposal()}>{applying?'Saving…':accepted?'Saved to your schedule':'Use this plan'}</button>
          {!accepted&&<span className="quiet">Or tell Coach what to change.</span>}
        </div>
      </section>}
      {error&&<div className="coach-error"><p className="auth-error" role="alert">{error}</p><button type="button" className="btn-ghost" disabled={busy||loading} onClick={()=>void loadConversation()}>Refresh conversation</button></div>}
      <div ref={end}/>
    </div>
    <form className={`coach-composer${voiceActive?' is-voice':''}`} onSubmit={submit}>
      {!voiceActive&&<><label className="sr-only" htmlFor="coach-question">Message Coach</label>
      <textarea id="coach-question" value={question} onChange={event=>setQuestion(event.target.value)} onKeyDown={keys} maxLength={MAX_MESSAGE_CHARS} ref={box} rows={1} className={multiline?"is-multiline":undefined} disabled={busy||version===null} placeholder={pending?"Coach is thinking…":"Message Coach"}/></>}
      <VoiceMessage disabled={busy||loading||version===null} onText={text=>void send(text)} onActiveChange={setVoiceActive}/>
      {!voiceActive&&<button className="coach-send" type="submit" aria-label="Send message" title="Send" disabled={loading||version===null||busy||!question.trim()}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20V4m-6 6 6-6 6 6"/></svg></button>}
    </form>
    <details className="coach-privacy"><summary>What Coach sees</summary><p>Your message, recent conversation, and a summary of training, recovery, reviewed nutrition and your main race’s date, goal and hills go to Claude. Voice messages are turned into text by Google inside your own cloud project; the audio is not saved, and you see the text as your message. Your last eight messages, eight proposal revisions and latest proposal are saved privately to your account so you can resume, plus up to 20 records of plans you accepted. Raw health summaries and credentials are not saved in the conversation.</p><p>If you set up the scheduled notes, Coach also reads your recent training numbers each morning and each Sunday evening, and writes a short note. No names, notes or locations are sent.</p></details>
  </section>;
}
