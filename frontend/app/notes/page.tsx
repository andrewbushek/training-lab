"use client";

import { useRef, useState } from "react";
import { Shell } from "@/components/Shell";
import { patchJson, postJson, useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { longDate } from "@/lib/format";
import type { Note } from "@/lib/types";

import { VoiceCapture } from "@/components/MediaCapture";
import { MediaLibrary, InlineMediaAttachments } from "@/components/MediaLibrary";

function Star({ filled }: { filled: boolean }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="m12 3.5 2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8-4.3-4.1 5.9-.8z" /></svg>;
}

export default function NotesPage() {
  const { data, source, reload } = useLab("/notes", catalog.notes);
  const [notes, setNotes] = useState<Note[] | null>(null);
  const shown = notes || data.notes;
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState("");

  const [captureKey, setCaptureKey] = useState(0);
  const [mediaPending, setMediaPending] = useState(false);
  const [mediaIds, setMediaIds] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);

  async function add(event: React.FormEvent) {
    event.preventDefault();
    if (saveLock.current || mediaPending) return;
    saveLock.current = true; setSaving(true);
    setError("");
    try {
      const note = await postJson<Note>("/notes", { title, body, mediaIds });
      setNotes([note, ...shown]);
      setTitle("");
      setBody("");
      setMediaIds([]); setCaptureKey(key => key + 1);
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally { saveLock.current = false; setSaving(false); }
  }

  async function star(note: Note) {
    try {
      const updated = await patchJson<Note>(`/notes/${note.id}`, { starred: !note.starred });
      setNotes(shown.map((item) => (item.id === note.id ? updated : item)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update.");
    }
  }

  // Newest first, whatever order the server or a fresh save left them in.
  const ordered = [...shown].sort((a, b) => (b.createdAt || b.date).localeCompare(a.createdAt || a.date));

  return (
    <Shell meta={data.meta} source={source}>
      <div className="notes">
        <header className="today-top"><h1>Notes</h1><p>{ordered.length} {ordered.length === 1 ? "note" : "notes"}</p></header>

        <form className="note-composer" onSubmit={add} aria-label="Add a note">
          <div className="composer-box">
            <label className="sr-only" htmlFor="note-title">Title</label>
            <input id="note-title" className="composer-title" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Title" required />
            <label className="sr-only" htmlFor="note-body">Note</label>
            <textarea id="note-body" value={body} onChange={(event) => setBody(event.target.value)} placeholder="What do you want to remember?" required />
            <div className="composer-bar">
              <span className="composer-status">{mediaIds.length > 0 ? <span role="status">{mediaIds.length} saved attachment(s) will be linked to this note.</span> : null}</span>
              <button className="btn composer-go" disabled={saving || mediaPending} type="submit">{saving ? "Saving…" : "Save note"}</button>
            </div>
          </div>
          <VoiceCapture key={captureKey} context="note" onPendingChange={setMediaPending} disabled={saving || mediaIds.length >= 10} onSaved={id => setMediaIds(ids => ids.includes(id) ? ids : [...ids, id])} />
          {mediaPending && <p className="hint">Send or discard your recording before saving the note.</p>}
          {error ? <p className="error" role="alert">{error}</p> : null}
        </form>

        <section aria-label="Your notes">
          {ordered.length ? <div className="note-list">
            {ordered.map((note) => (
              <article className="note-item" key={note.id} data-starred={note.starred ? "true" : undefined}>
                <header>
                  <div className="note-heading">
                    <h3>{note.title}</h3>
                    <p className="note-when">{longDate(note.date)}{note.sample ? " · Sample note" : ""}</p>
                  </div>
                  <button className="star-btn" type="button" aria-pressed={Boolean(note.starred)} aria-label={note.starred ? `Remove star from ${note.title}` : `Star ${note.title}`} title={note.starred ? "Remove star" : "Star"} onClick={() => star(note)}><Star filled={Boolean(note.starred)} /></button>
                </header>
                <p className="note-body">{note.body}</p>
                <InlineMediaAttachments ids={note.mediaIds} />
              </article>
            ))}
          </div> : <p className="empty">No notes yet. Write the first one above.</p>}
        </section>

        <div className="fold-group">
          <details className="fold"><summary>Saved photos and recordings</summary><MediaLibrary /></details>
          <details className="fold"><summary>About notes</summary>
            <p>Notes are a short, private log of decisions. Sample notes are labeled. There is no AI chat on this screen, and voice notes added here are only saved to your private library.</p>
          </details>
        </div>
      </div>
    </Shell>
  );
}
