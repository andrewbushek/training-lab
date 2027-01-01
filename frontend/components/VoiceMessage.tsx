"use client";

import { useEffect, useRef, useState } from 'react';
import { MAX_AUDIO_BYTES, MAX_DURATION_SECONDS, validateMedia } from '@/lib/media-validation';
import { transcribeVoice } from '@/lib/voice-message';

type Phase = 'idle' | 'requesting' | 'recording' | 'transcribing' | 'held';
type Held = { blob: Blob; duration: number };

function clock(seconds: number) { const whole = Math.max(0, Math.floor(seconds)); return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`; }
function Mic() { return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>; }
function Arrow() { return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20V4m-6 6 6-6 6 6"/></svg>; }
function Cross() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg>; }

// An iPhone Home Screen app does not remember a microphone grant: every new
// request shows the permission prompt again. So the granted microphone is kept
// between voice messages, switched off (no audio flows), and reused. It is
// let go after ten idle minutes or when the page closes.
const KEEP_MIC_MS = 10 * 60 * 1000;
let parked: MediaStream | null = null;
let parkedTimer: ReturnType<typeof setTimeout> | undefined;
function usable(input: MediaStream) {
  const tracks = input.getTracks();
  return tracks.length > 0 && tracks.every(track => track.readyState === 'live' && !track.muted);
}
function dropParked() {
  clearTimeout(parkedTimer);
  parked?.getTracks().forEach(track => track.stop());
  parked = null;
}
function park(input: MediaStream) {
  input.getTracks().forEach(track => { track.onended = null; });
  if (!usable(input)) { input.getTracks().forEach(track => track.stop()); return; }
  if (parked && parked !== input) dropParked();
  input.getTracks().forEach(track => { track.enabled = false; });
  parked = input;
  clearTimeout(parkedTimer);
  parkedTimer = setTimeout(dropParked, KEEP_MIC_MS);
}
async function microphone(): Promise<MediaStream> {
  if (parked && usable(parked)) {
    const input = parked;
    parked = null; clearTimeout(parkedTimer);
    input.getTracks().forEach(track => { track.enabled = true; });
    return input;
  }
  dropParked();
  return navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
}

/**
 * Voice message for Coach: tap the mic, talk, tap send. The recording is
 * transcribed and handed to `onText`; nothing is saved to the media library.
 * If the app is backgrounded or transcription fails, the recording is held on
 * this device so it can be sent again or discarded.
 */
export function VoiceMessage({ disabled = false, onText, onActiveChange }: { disabled?: boolean; onText: (text: string) => void; onActiveChange?: (active: boolean) => void }) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState('');
  const [held, setHeld] = useState<Held | null>(null);
  const recorder = useRef<MediaRecorder | null>(null), stream = useRef<MediaStream | null>(null), timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const alive = useRef(true), attempt = useRef(0), started = useRef(0), stoppedAt = useRef(0), bytes = useRef(0);
  // What to do when the recorder stops: send it, hold it for review, or drop it.
  const outcome = useRef<'send' | 'hold' | 'drop'>('send');

  useEffect(() => { onActiveChange?.(phase !== 'idle'); }, [phase, onActiveChange]);

  function release() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    if (stream.current) park(stream.current);
    stream.current = null;
  }
  function finish(next: 'send' | 'hold' | 'drop') {
    outcome.current = next;
    if (recorder.current?.state === 'recording') { stoppedAt.current = performance.now(); recorder.current.stop(); }
    else if (next === 'drop') { attempt.current++; release(); setPhase('idle'); }
    release();
  }
  async function transcribe(recording: Held) {
    setPhase('transcribing'); setError('');
    try {
      const text = await transcribeVoice(recording.blob, recording.duration);
      if (!alive.current) return;
      setHeld(null); setPhase('idle'); onText(text);
    } catch (cause) {
      if (!alive.current) return;
      setHeld(recording); setPhase('held');
      setError(cause instanceof Error && cause.message ? cause.message : 'Could not transcribe that recording. It is still here; try again.');
    }
  }

  useEffect(() => {
    alive.current = true;
    const interrupt = () => {
      if (recorder.current?.state === 'recording') { setError('Recording paused because the app went to the background. Send what you have, or discard it.'); finish('hold'); }
      else if (!recorder.current && !stream.current) {
        // A microphone prompt left open in the background must not start recording later.
        attempt.current++;
        setPhase(current => current === 'requesting' ? 'idle' : current);
      }
    };
    const hidden = () => { if (document.visibilityState === 'hidden') interrupt(); };
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', interrupt);
    window.addEventListener('pagehide', dropParked);
    return () => {
      window.removeEventListener('pagehide', dropParked);
      alive.current = false; attempt.current++; outcome.current = 'drop';
      if (recorder.current?.state === 'recording') recorder.current.stop();
      release();
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', interrupt);
    };
  }, []);

  async function start() {
    if (disabled || phase !== 'idle') return;
    const mine = ++attempt.current;
    setError(''); setHeld(null); setElapsed(0); setPhase('requesting');
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('Recording is not available in this browser. Type your message instead.'); setPhase('idle'); return;
    }
    try {
      const input = await microphone();
      if (!alive.current || mine !== attempt.current || document.visibilityState === 'hidden') {
        park(input);
        if (alive.current && mine === attempt.current) setPhase('idle');
        return;
      }
      stream.current = input;
      const mimeType = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus', 'audio/webm'].find(type => MediaRecorder.isTypeSupported(type));
      if (!mimeType) throw new Error('This browser cannot record a supported audio format. Type your message instead.');
      const rec = new MediaRecorder(input, { mimeType, audioBitsPerSecond: 48000 });
      const chunks: Blob[] = [];
      recorder.current = rec; bytes.current = 0; stoppedAt.current = 0; outcome.current = 'send';
      rec.ondataavailable = event => { if (event.data.size) { chunks.push(event.data); bytes.current += event.data.size; if (bytes.current >= MAX_AUDIO_BYTES) finish('send'); } };
      rec.onerror = () => { if (alive.current) setError('Recording was interrupted. Send what you have, or discard it.'); finish('hold'); };
      input.getTracks().forEach(track => { track.onended = () => { if (alive.current) setError('The microphone disconnected. Send what you have, or discard it.'); finish('hold'); }; });
      rec.onstop = () => {
        release(); recorder.current = null;
        if (!alive.current || mine !== attempt.current || outcome.current === 'drop') { if (alive.current && mine === attempt.current) setPhase('idle'); return; }
        const blob = new Blob(chunks, { type: rec.mimeType });
        const duration = Math.min(MAX_DURATION_SECONDS, Math.max(0.1, ((stoppedAt.current || performance.now()) - started.current) / 1000));
        const invalid = duration < 0.6 ? 'That was too short to hear. Hold on a little longer and try again.' : validateMedia('audio', blob.size, blob.type, duration);
        if (invalid) { setError(invalid); setPhase('idle'); return; }
        const recording = { blob, duration };
        if (outcome.current === 'hold') { setHeld(recording); setPhase('held'); } else void transcribe(recording);
      };
      rec.start(250); started.current = performance.now(); setPhase('recording');
      timer.current = setInterval(() => {
        const seconds = (performance.now() - started.current) / 1000;
        setElapsed(Math.min(seconds, MAX_DURATION_SECONDS));
        if (seconds >= MAX_DURATION_SECONDS) finish('send');
      }, 250);
    } catch (cause) {
      if (mine !== attempt.current) return;
      release();
      if (alive.current) {
        setPhase('idle');
        setError(cause instanceof DOMException && cause.name === 'NotAllowedError' ? 'Microphone access is off for this app. Allow it in your browser settings, or type your message.' : cause instanceof Error && cause.message ? cause.message : 'Could not start recording.');
      }
    }
  }

  const remaining = MAX_DURATION_SECONDS - elapsed;
  return <div className={`voice-msg${phase !== 'idle' ? ' is-active' : ''}`}>
    {phase === 'idle' && <button type="button" className="voice-msg-mic" aria-label="Record a voice message" title="Record a voice message" disabled={disabled} onClick={() => void start()}><Mic/></button>}
    {phase === 'requesting' && <div className="voice-msg-bar" role="status"><span className="voice-spinner" aria-hidden="true"/><span className="voice-msg-label">Allow the microphone to start</span><button type="button" className="voice-msg-icon" aria-label="Cancel" onClick={() => finish('drop')}><Cross/></button></div>}
    {phase === 'recording' && <div className="voice-msg-bar">
      <button type="button" className="voice-msg-icon" aria-label="Discard recording" title="Discard" onClick={() => finish('drop')}><Cross/></button>
      <span className="voice-record-dot" aria-hidden="true"/>
      <span className="voice-msg-label" role="status">{remaining <= 30 ? `${Math.ceil(remaining)}s left` : 'Listening'}</span>
      <span className="voice-time" aria-label="Recording length">{clock(elapsed)}</span>
      <button type="button" className="voice-msg-icon voice-msg-send" aria-label="Send voice message" title="Send" onClick={() => finish('send')}><Arrow/></button>
    </div>}
    {phase === 'transcribing' && <div className="voice-msg-bar" role="status"><span className="voice-spinner" aria-hidden="true"/><span className="voice-msg-label">Writing down what you said…</span></div>}
    {phase === 'held' && held && <div className="voice-msg-bar">
      <button type="button" className="voice-msg-icon" aria-label="Discard recording" title="Discard" onClick={() => { setHeld(null); setError(''); setPhase('idle'); }}><Cross/></button>
      <span className="voice-msg-label">Voice message · {clock(held.duration)}</span>
      <button type="button" className="voice-msg-icon voice-msg-send" aria-label="Send voice message" title="Send" onClick={() => void transcribe(held)}><Arrow/></button>
    </div>}
    {error && <p className="voice-msg-error" role="alert">{error}</p>}
  </div>;
}
