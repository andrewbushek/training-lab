import { ApiError, authenticatedMediaUpload } from './api';
import { baseMime, type MediaContext } from './media-validation';
export type MediaItem = { id: string; status?: 'ready' | 'pending' | 'deleting'; kind: 'audio' | 'photo'; contentType: string; bytes: number; createdAt: string; context: MediaContext; durationSeconds?: number };
export type MediaList = { items: MediaItem[]; nextCursor: string | null; usage: { bytes: number; count: number }; limits: { maxAudioBytes: number; maxPhotoBytes: number; maxDurationSeconds: number; maxTotalBytes: number; maxItems: number }; available: true };
export async function mediaResponse(response: Response) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, response.status === 503 ? 'Private storage is unavailable. Your local draft is still here; download it before leaving this page.' : typeof body.detail === 'string' ? body.detail : 'Could not access private media. Please retry.');
  }
  return response;
}
export async function saveMedia(id: string, blob: Blob, context: MediaContext, duration?: number): Promise<MediaItem> {
  const query = new URLSearchParams({ context });
  if (duration != null) query.set('duration_seconds', String(duration));
  const response = await mediaResponse(await authenticatedMediaUpload(`/media/${encodeURIComponent(id)}?${query}`, { method: 'PUT', headers: { 'Content-Type': baseMime(blob.type) }, body: blob }));
  const item = await response.json() as MediaItem;
  window.dispatchEvent(new Event('training-lab-media-refresh'));
  return item;
}
