"use client";

import { preparePhoto } from "@/lib/prepare-photo";
import { useEffect, useRef, useState } from 'react';
import { protectDraftNavigation } from '@/lib/media-navigation';
import { saveMedia } from '@/lib/media';
import { MAX_AUDIO_BYTES, MAX_DURATION_SECONDS, mediaExtension, validateMedia, type MediaContext } from '@/lib/media-validation';

type Draft = { id: string; blob: Blob; duration?: number };
function clock(seconds = 0) { const whole = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0)); return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`; }
function CloseIcon() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg>; }
function SendIcon() { return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20V4m-6 6 6-6 6 6"/></svg>; }
export function MicIcon() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8"/></svg>; }
export function useBlobUrl(blob?: Blob) {
  const [url, setUrl] = useState('');
  useEffect(() => { if (!blob) { setUrl(''); return; } const next = URL.createObjectURL(blob); setUrl(next); return () => URL.revokeObjectURL(next); }, [blob]);
  return url;
}
function VoiceDraftPreview({ draft, context, attaching, onSent, onDiscard }: { draft: Draft; context: MediaContext; attaching: boolean; onSent: (id: string) => void; onDiscard: () => void }) {
  const url = useBlobUrl(draft.blob);
  const audio = useRef<HTMLAudioElement | null>(null), saving = useRef(false), alive = useRef(true);
  const [sending, setSending] = useState(false), [playing, setPlaying] = useState(false), [position, setPosition] = useState(0), [error, setError] = useState('');
  const duration = draft.duration || 0;
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  async function togglePlayback() {
    if (!audio.current || !url) return;
    if (!audio.current.paused) { audio.current.pause(); return; }
    try { setError(''); await audio.current.play(); }
    catch { if (alive.current) setError('Playback could not start. Try again or download a copy from Options.'); }
  }
  async function send() {
    if (saving.current) return;
    saving.current = true; setSending(true); setError(''); audio.current?.pause();
    let id: string;
    try { id = (await saveMedia(draft.id, draft.blob, context, draft.duration)).id; }
    catch (e) {
      if (alive.current) { setError(e instanceof Error ? e.message : 'Could not send. Your recording is still here.'); setSending(false); }
      saving.current = false; return;
    }
    // Keep the lock until this preview unmounts. A repeated tap cannot resend.
    if (alive.current) onSent(id);
  }
  return <div className="voice-preview">
    <audio ref={audio} src={url || undefined} preload="metadata" onPlaying={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => { setPlaying(false); setPosition(0); }} onTimeUpdate={() => setPosition(audio.current?.currentTime || 0)} onError={() => setError('Playback is unavailable. You can still send the recording or download it from Options.')} />
    <div className="voice-bar" aria-label="Voice note ready to send" aria-busy={sending}>
      <button type="button" className="voice-icon" aria-label="Discard voice note" title="Discard voice note" disabled={sending} onClick={onDiscard}><CloseIcon/></button>
      <button type="button" className="voice-icon voice-play" aria-label={playing ? 'Pause voice note' : 'Play voice note'} disabled={!url || sending} onClick={togglePlayback}>{playing ? <span aria-hidden="true">Ⅱ</span> : <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="m8 4 12 8-12 8z"/></svg>}</button>
      <div className="voice-track"><span className="voice-title">{sending ? 'Saving recording…' : 'Voice note'}</span><input type="range" aria-label="Seek voice note" min={0} max={duration} step="0.1" value={Math.min(position, duration)} disabled={!url || sending || !duration} onChange={event => { const next = Number(event.target.value); if (audio.current) audio.current.currentTime = next; setPosition(next); }}/></div>
      <span className="voice-time">{clock(playing || position ? position : duration)}</span>
      <button type="button" className="voice-icon voice-send" aria-label={sending ? 'Sending voice note' : attaching ? 'Send and attach voice note' : 'Send voice note to private library'} title={attaching ? 'Send and attach' : 'Send to private library'} disabled={sending} onClick={send}>{sending ? <span className="voice-spinner" aria-hidden="true"/> : <SendIcon/>}</button>
    </div>
    <div className="voice-caption"><span>{attaching ? 'Send to attach to this entry.' : 'Send to your private library.'} No AI processing.</span><details className="voice-options"><summary>Options</summary><div><a href={url} download={`training-lab-${draft.id}.${mediaExtension(draft.blob.type)}`}>Download a copy</a><p>Not sent yet. Send or download it before you leave this page. Going back in your browser may discard it.</p></div></details></div>
    {error && <p className="error voice-error" role="alert">{error}</p>}
  </div>;
}
export function VoiceCapture({ context = 'thought', onSaved, disabled = false, onPendingChange }: { context?: MediaContext; onSaved?: (id: string) => void; disabled?: boolean; onPendingChange?: (pending: boolean) => void }) {
  const [state, setState] = useState<'idle' | 'requesting' | 'recording' | 'stopping'>('idle');
  const [draft, setDraft] = useState<Draft>(), [error, setError] = useState(''), [elapsed, setElapsed] = useState(0);
  const [sent, setSent] = useState(false);
  useEffect(() => { onPendingChange?.(state !== 'idle' || Boolean(draft)); }, [state, draft, onPendingChange]);
  useEffect(() => { if (state !== 'idle' || draft) return protectDraftNavigation(); }, [state, draft]);
  const recorder = useRef<MediaRecorder | null>(null), stream = useRef<MediaStream | null>(null), timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const generation = useRef(0), permissionPending = useRef(false);
  const alive = useRef(true), cancelled = useRef(false), busy = useRef(false), started = useRef(0), stopAt = useRef(0), byteCount = useRef(0);
  const release = () => { if (timer.current) clearInterval(timer.current); timer.current = null; stream.current?.getTracks().forEach(t => { t.onended = null; t.stop(); }); stream.current = null; };
  const stop = () => { if (recorder.current?.state === 'recording') { stopAt.current = performance.now(); setState('stopping'); recorder.current.stop(); } release(); };
  useEffect(() => { alive.current = true; return () => { alive.current = false; generation.current++; cancelled.current = true; if (recorder.current?.state === 'recording') recorder.current.stop(); release(); }; }, []);
  useEffect(() => {
    const interrupt = () => { if (permissionPending.current) { generation.current++; permissionPending.current = false; cancelled.current = true; busy.current = false; setState('idle'); setError('Microphone request canceled because the page was hidden. Start again when ready.'); } if (recorder.current?.state === 'recording') { setError('Recording stopped because the page was hidden or interrupted. Review the captured audio before saving.'); stop(); } };
    const hidden = () => { if (document.visibilityState === 'hidden') interrupt(); };
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', interrupt);
    return () => { document.removeEventListener('visibilitychange', hidden); window.removeEventListener('pagehide', interrupt); };
  }, []);
  async function start() {
    if (busy.current || disabled || draft) return;
    const attempt = ++generation.current;
    busy.current = true; cancelled.current = false; setError(''); setSent(false); setState('requesting');
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') { setError('Recording is unavailable in this browser. Use a recent browser over HTTPS.'); setState('idle'); busy.current = false; return; }
    try {
      permissionPending.current = true;
      const input = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (attempt === generation.current) permissionPending.current = false;
      if (!alive.current || cancelled.current || attempt !== generation.current || document.visibilityState === 'hidden') { input.getTracks().forEach(t => t.stop()); if (alive.current && attempt === generation.current) { busy.current = false; setState('idle'); setError('Microphone request canceled because the page was hidden.'); } return; }
      stream.current = input;
      const mimeType = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus', 'audio/webm'].find(type => MediaRecorder.isTypeSupported(type));
      if (!mimeType) throw new Error('This browser has no supported audio recording format.');
      const rec = new MediaRecorder(input, { mimeType, audioBitsPerSecond: 64000 });
      recorder.current = rec; const chunks: Blob[] = []; byteCount.current = 0; stopAt.current = 0;
      rec.ondataavailable = e => { if (e.data.size) { chunks.push(e.data); byteCount.current += e.data.size; if (byteCount.current >= MAX_AUDIO_BYTES) stop(); } };
      rec.onerror = () => { if (alive.current) setError('Recording was interrupted. Review any captured audio before saving.'); stop(); };
      input.getTracks().forEach(t => { t.onended = () => { if (alive.current) setError('Microphone disconnected. Review any captured audio before saving.'); stop(); }; });
      rec.onstop = () => {
        if (attempt !== generation.current) return;
        release(); busy.current = false;
        if (!alive.current || cancelled.current) return;
        const blob = new Blob(chunks, { type: rec.mimeType });
        const duration = Math.min(MAX_DURATION_SECONDS, ((stopAt.current || performance.now()) - started.current) / 1000);
        const invalid = validateMedia('audio', blob.size, blob.type, duration);
        if (invalid) setError(invalid); else setDraft({ id: crypto.randomUUID(), blob, duration });
        setState('idle');
      };
      rec.start(250); started.current = performance.now(); setElapsed(0); setState('recording');
      timer.current = setInterval(() => { const seconds = Math.floor((performance.now() - started.current) / 1000); setElapsed(Math.min(seconds, MAX_DURATION_SECONDS)); if (seconds >= MAX_DURATION_SECONDS) stop(); }, 200);
    } catch (e) { if (attempt !== generation.current) return; permissionPending.current = false; release(); busy.current = false; if (alive.current) { setState('idle'); setError(e instanceof DOMException && e.name === 'NotAllowedError' ? 'Microphone permission was not granted. You can try again when ready.' : e instanceof Error ? e.message : 'Could not start recording.'); } }
  }
  function cancel() { permissionPending.current = false; cancelled.current = true; stop(); generation.current++; busy.current = false; setState('idle'); setError(''); }
  return <section className="voice-capture" aria-label="Voice note">
    {!draft && state === 'idle' && <button type="button" className="voice-start" disabled={disabled} onClick={start}><span className="voice-icon voice-start-icon"><MicIcon/></span><span><strong>Record a voice note</strong><small>Listen back before you send it</small></span></button>}
    {state !== 'idle' && <div className="voice-bar"><button type="button" className="voice-icon" aria-label="Cancel recording" title="Cancel recording" onClick={cancel}><CloseIcon/></button><span className={state === 'recording' ? 'voice-record-dot' : 'voice-spinner'} aria-hidden="true"/><span className="voice-record-status" role="status">{state === 'requesting' ? 'Allow microphone to record' : state === 'stopping' ? 'Preparing voice note…' : 'Recording'}</span>{state === 'recording' && <><span className="voice-time">{clock(elapsed)}</span><button type="button" className="voice-icon voice-stop" aria-label="Stop recording and preview" title="Stop and preview" onClick={stop}><span aria-hidden="true"/></button></>}</div>}
    {draft && <VoiceDraftPreview key={draft.id} draft={draft} context={context} attaching={Boolean(onSaved)} onSent={id => { setDraft(undefined); setSent(true); setError(''); onSaved?.(id); }} onDiscard={() => { setDraft(undefined); setError(''); }}/>}
    {sent && <p className="voice-receipt" role="status">{onSaved ? 'Voice note attached. Save this entry to keep it linked.' : context === 'coach' ? 'Recording saved privately. Coach has not received it. Type or dictate a question above, then tap Ask Coach for a reply.' : 'Voice note saved to your private library.'}</p>}
    {!draft && state === 'idle' && <details className="voice-about"><summary>How voice notes work</summary><p>Record up to 5 minutes (10 MB), listen back, then send it to your private library. Nothing uploads until you send.</p><p>Voice notes recorded here are not transcribed and get no Claude reply. The audio is only stored, not analyzed. Any future AI processing would need a configured provider and your approval first.</p></details>}
    {state === 'recording' && <p className="voice-caption">Tap stop to listen back. 5 minutes at most. Nothing is sent yet.</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}
function PhotoDraft({ draft, busy, onRemove }: { draft: Draft; busy: boolean; onRemove: () => void }) {
  const url = useBlobUrl(draft.blob);
  return <div className="media-draft"><img src={url} alt="Selected meal photo preview" className="media-photo"/><button type="button" className="btn-ghost" disabled={busy} onClick={onRemove}>Remove photo</button></div>;
}
export function PhotoCapture({ onSaved, disabled = false, onPendingChange, remainingSlots = 10 }: { onSaved: (id: string) => void; disabled?: boolean; onPendingChange?: (pending: boolean) => void; remainingSlots?: number }) {
  const [drafts, setDrafts] = useState<Draft[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const library = useRef<HTMLInputElement | null>(null), camera = useRef<HTMLInputElement | null>(null);
  const saving = useRef(false), alive = useRef(true);
  const prepared = useRef(new Map<string, Blob>());
  const available = Math.max(0, Math.min(3 - drafts.length, remainingSlots - drafts.length));
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { onPendingChange?.(drafts.length > 0 || busy); }, [drafts, busy, onPendingChange]);
  useEffect(() => { if (drafts.length || busy) return protectDraftNavigation(); }, [drafts, busy]);
  function choose(input: HTMLInputElement) {
    const files = Array.from(input.files || []); input.value = '';
    if (!files.length || disabled || saving.current) return;
    if (files.length > available) { setError(`Choose up to ${available} more photos. Save or remove the current drafts first.`); return; }
    const invalid = files.map(file => validateMedia('photo', file.size, file.type)).find(Boolean);
    if (invalid) { setError(invalid + ' No photos from this selection were added. For HEIC photos, export a JPEG or choose a compatible photo from your library.'); return; }
    setError(''); setDrafts(current => [...current, ...files.map(blob => ({ id: crypto.randomUUID(), blob }))]);
  }
  async function savePhotos() {
    if (disabled || saving.current || !drafts.length) return;
    saving.current = true; setBusy(true); setError('');
    try {
      for (const draft of drafts) {
        let photo = prepared.current.get(draft.id);
        if (!photo) { photo = await preparePhoto(draft.blob); prepared.current.set(draft.id, photo); }
        if (!alive.current) return;
        const item = await saveMedia(draft.id, photo, 'health');
        if (!alive.current) return;
        setDrafts(current => current.filter(value => value.id !== draft.id));
        prepared.current.delete(draft.id);
        onSaved(item.id);
      }
    } catch (e) {
      if (alive.current) setError((e instanceof Error ? e.message : 'Could not save photos.') + ' Saved photos stay attached; remaining drafts are ready to retry.');
    } finally { saving.current = false; if (alive.current) setBusy(false); }
  }
  return <section className="media-capture" aria-label="Meal photo attachment" aria-busy={busy}>
    <input ref={library} hidden type="file" aria-label="Choose meal photos from library" accept="image/jpeg,image/png,image/webp" multiple disabled={disabled || busy || !available} onChange={e => choose(e.target)}/>
    <input ref={camera} hidden type="file" aria-label="Take a meal photo" accept="image/jpeg,image/png,image/webp" capture="environment" disabled={disabled || busy || !available} onChange={e => choose(e.target)}/>
    <div className="media-actions"><button type="button" className="btn" disabled={disabled || busy || !available} onClick={() => library.current?.click()}>Choose photos</button><button type="button" className="btn-ghost" disabled={disabled || busy || !available} onClick={() => camera.current?.click()}>Take photo</button></div>
    <p className="media-hint">Choose up to 3 photos at a time from your library or files, or take a new photo. JPEG, PNG, or WebP, up to 8 MiB each. Photos are resized on your device before upload. Nothing uploads until you save.</p>
    {drafts.map(draft => <PhotoDraft key={draft.id} draft={draft} busy={busy} onRemove={() => setDrafts(current => current.filter(value => value.id !== draft.id))}/>)}
    {drafts.length > 0 && <><p role="status">{drafts.length} photo{drafts.length === 1 ? '' : 's'} ready to save.</p><button type="button" className="btn" disabled={disabled || busy} onClick={savePhotos}>{busy ? 'Saving photos…' : 'Save photos privately'}</button></>}
    <p className="media-hint">Save photos first, then save your meal to attach them. Analysis only runs when you choose Analyze selected photos.</p>
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
