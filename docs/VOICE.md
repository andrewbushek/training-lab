# Voice

There are two voice features. They are deliberately separate.

## Voice messages to Coach (transcribed)

On the Coach screen, tap the mic, talk, tap send. The app records in the
browser, sends the recording to the backend, gets text back, and sends that text
to Coach exactly as if it had been typed. The transcript appears as the
athlete's own message, so a mis-heard word is visible and can be corrected with
a follow-up.

Flow: `components/VoiceMessage.tsx` → `POST /api/coach/transcribe` →
`backend/app/services/transcribe.py` → text → `POST /api/coach`.

What happens to the audio:

- It is held in memory for one request and then discarded. It is never written
  to the media bucket, Firestore or logs. Storage cost is zero.
- It is sent to a Google model on Vertex AI in the same cloud project
  (`TRANSCRIBE_MODEL`, default `gemini-3.8-flash`, region `TRANSCRIBE_LOCATION`,
  default `global`), authenticated as the Cloud Run service identity. No
  API key is stored.
- Only the transcript goes to Claude, with the same training context a typed
  message carries.

Limits: five minutes or 10 MiB per recording, transcript capped at 6,000
characters (the Coach message limit). If the app goes to the background
mid-recording, the recording is held on the device with Send and Discard
buttons rather than sent automatically. If transcription fails, the recording
stays on the device for a retry; if Coach fails after transcription, the text
is put back in the message box.

The feature is off unless `TRANSCRIBE_ENABLED=true` and Coach is enabled. With it
off the endpoint returns 503 and the mic reports that voice is not switched on.

Why not Google Speech-to-Text: its synchronous API stops at 60 seconds per
clip and does not take the AAC/MP4 audio that iPhone Safari records without a
conversion step. A week described out loud often runs longer than a minute.

Why not send audio to Claude directly: the Claude API takes text and images,
not audio.

### Turning it on

1. Enable the Vertex AI API in the project.
2. Grant the API service account `roles/aiplatform.user`.
3. Set `TRANSCRIBE_ENABLED=true` on the API service (optionally
   `TRANSCRIBE_MODEL` / `TRANSCRIBE_LOCATION`).
4. Regenerate and deploy the gateway config so `/api/coach/transcribe` is routed.
5. Record a short test message on a real iPhone and confirm the transcript.

## Voice notes (stored, not transcribed)

On Notes, Meals, Settings and the schedule editor, the recorder
(`VoiceCapture` in `components/MediaCapture.tsx`) saves the original audio to
the private media library and nothing else. It is not transcribed and not sent
to Coach or any AI. See `MEDIA.md`.

## Coach replies

Coach decides from the message whether to answer in conversation or to come
back with a schedule proposal; there is no "create a proposal" switch. It can
also ask one clarifying question. A proposal is never saved until the athlete
taps "Use this plan". See `coach/src/coach.mjs` for the instruction and
`backend/app/services/coach.py` (`interpret_reply`) for how a reply is read.
