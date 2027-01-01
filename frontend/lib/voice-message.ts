import { ApiError, authenticatedFetch } from './api';
import { baseMime } from './media-validation';

// Sends one recording for transcription. The server keeps no copy of the audio;
// only the transcript text comes back, for the athlete to send to Coach.
export async function transcribeVoice(blob: Blob, durationSeconds: number): Promise<string> {
  const query = new URLSearchParams({ duration_seconds: String(durationSeconds) });
  const response = await authenticatedFetch(`/coach/transcribe?${query}`, {
    method: 'POST', headers: { 'Content-Type': baseMime(blob.type) }, body: blob,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(response.status, typeof body.detail === 'string' ? body.detail : 'Could not transcribe that recording. It is still here; try again.');
  }
  const text = typeof body.text === 'string' ? body.text.trim() : '';
  if (!text) throw new ApiError(422, 'No speech was heard in that recording.');
  return text;
}
