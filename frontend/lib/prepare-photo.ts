import { validateMedia } from './media-validation';

// Flatten the browser-visible photo before upload. Phone JPEGs may include an
// auxiliary HDR image, and full-resolution camera photos can exceed the server's
// decoding budget. The server still validates and strips metadata independently.
export async function preparePhoto(blob: Blob): Promise<Blob> {
  const invalid = validateMedia('photo', blob.size, blob.type);
  if (invalid) throw new Error(invalid);
  const url = URL.createObjectURL(blob);
  const picture = new Image();
  try {
    await new Promise<void>((resolve, reject) => {
      picture.onload = () => resolve();
      picture.onerror = () => reject(new Error('This photo could not be opened. Export it as JPEG or choose another photo.'));
      picture.src = url;
    });
    const width = picture.naturalWidth, height = picture.naturalHeight;
    if (!width || !height || width * height > 80_000_000) throw new Error('This photo is too large to prepare. Export a smaller JPEG and try again.');
    const scale = Math.min(1, 2048 / Math.max(width, height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    try {
      const context = canvas.getContext('2d');
      if (!context) throw new Error('Photo preparation is unavailable in this browser.');
      context.fillStyle = '#fff';
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(picture, 0, 0, canvas.width, canvas.height);
      const prepared = await new Promise<Blob>((resolve, reject) => canvas.toBlob(result => result ? resolve(result) : reject(new Error('Could not prepare this photo. Please try another JPEG.')), 'image/jpeg', 0.88));
      const error = validateMedia('photo', prepared.size, prepared.type);
      if (error) throw new Error(error);
      return prepared;
    } finally { canvas.width = canvas.height = 0; }
  } finally { picture.onload = picture.onerror = null; picture.src = ''; URL.revokeObjectURL(url); }
}
