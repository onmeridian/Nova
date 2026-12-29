const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const MAX_BYTES = 10 * 1024 * 1024;
const SIDE = 192;
// The server accepts up to 64,000 characters
const MAX_CHARS = 60_000;

export const AVATAR_IMAGE_ACCEPT = TYPES.join(',');

/** Crops a photo to a small square. Redrawing it also drops hidden details such as location. */
export async function imageToAvatar(file) {
  if (!TYPES.includes(file?.type)) throw new Error('Choose a PNG, JPG or WebP image.');
  if (file.size > MAX_BYTES) throw new Error('Choose an image smaller than 10 MB.');
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error('That image could not be opened. Try another one.');
  }
  const side = Math.min(bitmap.width, bitmap.height);
  const canvas = document.createElement('canvas');
  canvas.width = SIDE;
  canvas.height = SIDE;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, SIDE, SIDE);
  ctx.drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, SIDE, SIDE);
  bitmap.close();
  let quality = 0.86;
  let src = canvas.toDataURL('image/jpeg', quality);
  while (src.length > MAX_CHARS && quality > 0.3) {
    quality -= 0.14;
    src = canvas.toDataURL('image/jpeg', quality);
  }
  return { kind: 'image', src };
}
