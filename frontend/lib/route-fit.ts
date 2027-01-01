// Where a route sits in its frame, and what the street map behind it is made of.
// Kept apart from street-map.ts so the tile reader loads only when a map is drawn.

export type Start = { lat: number; lon: number };
/** Meters east and north of the start, the way tracks are stored. */
export type Box = { west: number; east: number; south: number; north: number };
/** Painted in this order. */
export const INKS = ["green", "sand", "water", "stream", "path", "street", "avenue", "highway", "rail"] as const;
export type Ink = (typeof INKS)[number];

export function startPoint(lat: unknown, lon: unknown): Start | null {
  return typeof lat === "number" && typeof lon === "number" && Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) < 85 && Math.abs(lon) <= 180 ? { lat, lon } : null;
}

/** Centers a route in a frame, `pad` clear of the sides, or [sides, top and bottom]. North is up. `least` keeps a very short route from filling it. */
export function fitRoute(points: number[][], width: number, height: number, pad: number | [number, number], least = 0) {
  const [padX, padY] = typeof pad === "number" ? [pad, pad] : pad;
  let west = Infinity, east = -Infinity, south = Infinity, north = -Infinity;
  for (const [x, y] of points) { west = Math.min(west, x); east = Math.max(east, x); south = Math.min(south, y); north = Math.max(north, y); }
  const scale = Math.min((width - padX * 2) / Math.max(east - west, least, 1), (height - padY * 2) / Math.max(north - south, least, 1));
  const left = (west + east) / 2 - width / 2 / scale, top = (south + north) / 2 + height / 2 / scale;
  return {
    /** Pixels per meter. */
    scale,
    box: { west: left, east: left + width / scale, north: top, south: top - height / scale } as Box,
    project: ([x, y]: number[]): [number, number] => [(x - left) * scale, (top - y) * scale],
    /** From meters (y down) to the frame. */
    matrix: [scale, 0, 0, scale, -left * scale, top * scale],
  };
}

export type Fit = ReturnType<typeof fitRoute>;
