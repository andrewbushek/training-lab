// Read only EXIF capture time and its UTC offset. Never read GPS or file mtime.
export type PhotoTime = { local: string; offset: string; source: string };
export function readPhotoTime(bytes: ArrayBuffer): PhotoTime | null {
  try {
    const v = new DataView(bytes); let t = -1;
    if (v.getUint16(0) !== 0xffd8) return null;
    for (let p = 2; p + 4 <= v.byteLength;) {
      const marker = v.getUint16(p), size = v.getUint16(p + 2);
      if (marker === 0xffda || marker === 0xffd9 || size < 2 || p + 2 + size > v.byteLength) break;
      if (marker === 0xffe1 && v.getUint32(p + 4) === 0x45786966 && v.getUint16(p + 8) === 0) { t = p + 10; break; }
      p += size + 2;
    }
    if (t < 0) return null;
    const le = v.getUint16(t) === 0x4949;
    if (!le && v.getUint16(t) !== 0x4d4d || v.getUint16(t + 2, le) !== 42) return null;
    const fields = (at: number) => {
      const count = v.getUint16(t + at, le), out = new Map<number, number>();
      if (count > 512) throw Error();
      for (let i = 0; i < count; i++) { const p = t + at + 2 + i * 12; v.getUint32(p + 8, le); out.set(v.getUint16(p, le), p); }
      return out;
    };
    const root = fields(v.getUint32(t + 4, le)), pointer = root.get(0x8769);
    if (pointer === undefined) return null;
    const exif = fields(v.getUint32(pointer + 8, le));
    const ascii = (tag: number) => {
      const p = exif.get(tag); if (p === undefined || v.getUint16(p + 2, le) !== 2) return '';
      const n = v.getUint32(p + 4, le); if (!n || n > 32) return '';
      const start = n <= 4 ? p + 8 : t + v.getUint32(p + 8, le);
      if (start + n > v.byteLength) return '';
      return String.fromCharCode(...new Uint8Array(bytes, start, n)).replace(/\0.*$/, '');
    };
    const raw = ascii(0x9003), offset = ascii(0x9011);
    if (!/^\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}$/.test(raw)) return null;
    const local = raw.slice(0,10).replaceAll(':','-') + 'T' + raw.slice(11,16);
    const date = new Date(local + ':00Z');
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0,16) !== local) return null;
    const validOffset = /^[+-](0\d|1[0-4]):[0-5]\d$/.test(offset) && !(offset.slice(1,3) === '14' && offset.slice(4) !== '00');
    return {local, offset: validOffset ? offset : '', source: validOffset ? 'Photo capture time and UTC offset' : 'Photo capture time; timezone missing — check offset'};
  } catch { return null; }
}
export function mealLabel(local: string) {
  const hour = Number(local.slice(11,13));
  const meal = hour < 5 ? 'snack' : hour < 11 ? 'breakfast' : hour < 16 ? 'lunch' : hour < 22 ? 'dinner' : 'snack';
  const day = new Date(local.slice(0,10)+'T12:00:00Z').toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'});
  return `${day} ${meal}`;
}
export function localNow() { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset()*60000).toISOString().slice(0,16); }
export function browserOffset() { const n = -new Date().getTimezoneOffset(); return `${n < 0 ? '-' : '+'}${String(Math.floor(Math.abs(n)/60)).padStart(2,'0')}:${String(Math.abs(n)%60).padStart(2,'0')}`; }
export function sameMeal(a: PhotoTime | null, b: PhotoTime | null) {
  if (!a || !b) return !a && !b;
  return a.local.slice(0,10) === b.local.slice(0,10) && a.offset === b.offset && Math.abs(Date.parse(a.local+'Z')-Date.parse(b.local+'Z')) <= 45*60000;
}
