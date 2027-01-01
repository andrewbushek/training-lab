export const MAX_AUDIO_BYTES = 10 * 1024 * 1024;
export const MAX_PHOTO_BYTES = 8 * 1024 * 1024;
export const MAX_DURATION_SECONDS = 300;
export type MediaContext = 'note' | 'health' | 'coach' | 'plan' | 'settings' | 'thought';
export function baseMime(type: string) { return type.split(';')[0].trim().toLowerCase(); }
export function validateMedia(kind: 'audio' | 'photo', bytes: number, type: string, duration?: number): string | null {
  const allowed = kind === 'audio' ? ['audio/webm', 'audio/mp4', 'audio/ogg', 'audio/wav'] : ['image/jpeg', 'image/png', 'image/webp'];
  if (!allowed.includes(baseMime(type))) return kind === 'photo' ? 'Choose a JPEG, PNG, or WebP photo.' : 'This browser recording format is not supported.';
  if (!Number.isFinite(bytes) || bytes <= 0) return 'The file is empty.';
  if (bytes > (kind === 'audio' ? MAX_AUDIO_BYTES : MAX_PHOTO_BYTES)) return kind === 'audio' ? 'Audio must be 10 MiB or smaller.' : 'Photos must be 8 MiB or smaller.';
  if (kind === 'audio' && (duration == null || !Number.isFinite(duration) || duration <= 0 || duration > MAX_DURATION_SECONDS)) return 'Recordings must be between 0 and 300 seconds.';
  return null;
}
export function mediaExtension(type: string) { return ({'audio/webm':'webm','audio/mp4':'m4a','audio/ogg':'ogg','audio/wav':'wav','image/jpeg':'jpg','image/png':'png','image/webp':'webp'} as Record<string,string>)[baseMime(type)] || 'bin'; }
export function contextForPath(path: string): MediaContext {
  return ({'/notes':'note','/health':'health','/coach':'coach','/plan':'plan','/settings':'settings'} as Record<string, MediaContext>)[path.replace(/\/$/, '')] || 'thought';
}
