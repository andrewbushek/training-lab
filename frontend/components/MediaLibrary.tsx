"use client";
import { useEffect, useRef, useState } from 'react';
import { authenticatedFetch } from '@/lib/api';
import { mediaResponse, type MediaItem, type MediaList } from '@/lib/media';
import { useBlobUrl } from './MediaCapture';

// A 503 here means storage is switched off or down, not that a draft is at risk.
const unavailable = (e: unknown, fallback: string) => (e as { status?: number } | null)?.status === 503 ? 'Private storage is not available right now. Nothing has been lost; try again later.' : e instanceof Error ? e.message : fallback;

function MediaRow({ item, onDeleted }: { item: MediaItem; onDeleted: () => void }) {
  const [blob, setBlob] = useState<Blob>(), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const url = useBlobUrl(blob), lock = useRef(false), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  async function load() {
    if (lock.current) return; lock.current = true; setBusy(true); setError('');
    try { const response = await mediaResponse(await authenticatedFetch(`/media/${encodeURIComponent(item.id)}/content`)); const data = await response.blob(); if (alive.current) setBlob(data); }
    catch (e) { if (alive.current) setError(unavailable(e, 'Could not open attachment.')); }
    finally { lock.current = false; if (alive.current) setBusy(false); }
  }
  async function remove() {
    if (lock.current || !window.confirm('Delete this private attachment? Notes or meals that link to it will no longer be able to open it.')) return;
    lock.current = true; setBusy(true); setError('');
    try { await mediaResponse(await authenticatedFetch(`/media/${encodeURIComponent(item.id)}`, { method: 'DELETE' })); setBlob(undefined); onDeleted(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not delete attachment.'); }
    finally { lock.current = false; setBusy(false); }
  }
  const ready = !item.status || item.status === 'ready';
  return <article className="media-row">
    <p className="media-row-title"><strong>{item.kind === 'audio' ? 'Voice recording' : 'Photo'}</strong></p>
    <p className="hint">{new Date(item.createdAt).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })} · {(item.bytes / 1024 / 1024).toFixed(2)} MB · from {item.context}{!ready ? ' · Upload or deletion did not finish. Delete it to free up storage.' : ''}</p>
    {url && (item.kind === 'audio' ? <audio controls src={url} preload="metadata" aria-label="Saved voice recording"/> : <img src={url} alt="Saved meal attachment" className="media-photo"/>)}
    <div className="media-actions">{ready && !blob && <button type="button" className="btn-ghost" disabled={busy} onClick={load}>{busy ? 'Opening…' : 'Open'}</button>}<button type="button" className="btn-ghost media-delete" disabled={busy} onClick={remove}>Delete</button></div>
    {error && <p className="error" role="alert">{error}</p>}
  </article>;
}
export function MediaLibrary() {
  const [items, setItems] = useState<MediaItem[]>([]), [cursor, setCursor] = useState<string | null>(null), [usage, setUsage] = useState<MediaList>(), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const lock = useRef(false), alive = useRef(true), rerun = useRef(false);
  async function load(next?: string) {
    if (lock.current) { if (!next) rerun.current = true; return; }
    lock.current = true; setBusy(true); setError('');
    try {
      const response = await mediaResponse(await authenticatedFetch('/media?limit=20' + (next ? '&cursor=' + encodeURIComponent(next) : '')));
      const data = await response.json() as MediaList;
      if (alive.current) { setItems(old => next ? [...old, ...data.items.filter(item => !old.some(o => o.id === item.id))] : data.items); setCursor(data.nextCursor); setUsage(data); }
    } catch (e) { if (alive.current) setError(unavailable(e, 'Could not load private media.')); }
    finally { lock.current = false; if (alive.current) { setBusy(false); if (rerun.current) { rerun.current = false; void load(); } } }
  }
  useEffect(() => { alive.current = true; void load(); const refresh = () => { void load(); }; window.addEventListener('training-lab-media-refresh', refresh); return () => { alive.current = false; window.removeEventListener('training-lab-media-refresh', refresh); }; }, []);
  return <section className="media-library" aria-label="Private media library">
    <p className="hint">Photos and recordings are stored separately from your notes and meals. Deleting a note or meal does not delete its attachments. Delete them here to free up storage.</p>
    {usage && <p className="media-usage">{(usage.usage.bytes / 1024 / 1024).toFixed(1)} of {(usage.limits.maxTotalBytes / 1024 / 1024).toFixed(0)} MB used · {usage.usage.count} of {usage.limits.maxItems} items</p>}
    {error && <p className="media-unavailable" role="alert">{error}</p>}
    {!busy && !error && !items.length && <p className="hint">Nothing saved yet.</p>}
    <button type="button" className="btn-ghost media-refresh" disabled={busy} onClick={() => load()}>{busy ? 'Loading…' : error ? 'Try again' : 'Refresh'}</button>
    {items.map(item => <MediaRow key={item.id} item={item} onDeleted={() => load()}/>)}
    {cursor && <button type="button" className="btn-ghost" disabled={busy} onClick={() => load(cursor)}>Load more</button>}
  </section>;
}

function InlineAttachment({ id, index }: { id: string; index: number }) {
  const [blob, setBlob] = useState<Blob>(), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const url = useBlobUrl(blob), lock = useRef(false), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  async function open() {
    if (lock.current) return; lock.current = true; setBusy(true); setError('');
    try {
      const response = await mediaResponse(await authenticatedFetch(`/media/${encodeURIComponent(id)}/content`));
      const data = await response.blob();
      if (!data.type.startsWith('audio/') && !['image/jpeg', 'image/png', 'image/webp'].includes(data.type)) throw new Error('Unsupported attachment type.');
      if (alive.current) setBlob(data);
    } catch (e) { if (alive.current) setError(unavailable(e, 'Could not open attachment.')); }
    finally { lock.current = false; if (alive.current) setBusy(false); }
  }
  return <div className="media-row">
    {!blob && <button type="button" className="btn-ghost" disabled={busy} onClick={open}>{busy ? 'Opening…' : `Open attachment ${index + 1}`}</button>}
    {url && (blob?.type.startsWith('audio/') ? <audio controls src={url} aria-label={`Voice attachment ${index + 1}`}/> : <img src={url} alt={`Meal photo attachment ${index + 1}`} className="media-photo"/>)}
    {blob && <button type="button" className="btn-ghost" onClick={() => setBlob(undefined)}>Close attachment {index + 1}</button>}
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}
export function InlineMediaAttachments({ ids }: { ids?: string[] }) {
  if (!ids?.length) return null;
  return <div aria-label="Entry attachments">{ids.map((id, index) => <InlineAttachment key={id} id={id} index={index}/>)}</div>;
}
