// Streets, parks and water around a route, read from OpenFreeMap's vector tiles.
// StreetMap.tsx draws them in the app's own colors, so light and dark both work.
//
// OpenFreeMap is free and needs no key or account. It can see which map squares
// are loaded, so roughly which neighborhood. The route itself stays in the app.
import { VectorTile } from "@mapbox/vector-tile";
import { PbfReader } from "pbf";
import { type Box, type Ink, type Start } from "@/lib/route-fit";

const SERVICE = "https://tiles.openfreemap.org";
const EQUATOR = 40_075_016.686;
// Tracks are stored as meters east and north of the start, made with this same scale.
const METERS_PER_DEGREE = 111_320;
const KEPT_TILES = 80;

export type TileId = { z: number; x: number; y: number };
export type MapLabel = { x: number; y: number; text: string; rank: number };
export type TileDrawing = { extent: number; paths: Partial<Record<Ink, string>>; labels: MapLabel[] };

const radians = (degrees: number) => (degrees * Math.PI) / 180;

/** The tile level whose detail suits this scale. */
export function tileLevel(lat: number, pixelsPerMeter: number, extra = 0): number {
  const world = EQUATOR * Math.cos(radians(lat)) * pixelsPerMeter;
  return Math.max(6, Math.min(14, Math.round(Math.log2(world / 512) + extra)));
}

const lonAt = (column: number, z: number) => (column / 2 ** z) * 360 - 180;
const latAt = (row: number, z: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * row) / 2 ** z))) * 180) / Math.PI;
const columnAt = (lon: number, z: number) => Math.floor(((lon + 180) / 360) * 2 ** z);
const rowAt = (lat: number, z: number) => Math.floor(((1 - Math.asinh(Math.tan(radians(lat))) / Math.PI) / 2) * 2 ** z);

export function tilesFor(start: Start, box: Box, z: number): TileId[] {
  const perLon = METERS_PER_DEGREE * Math.cos(radians(start.lat));
  const tiles: TileId[] = [];
  for (let x = columnAt(start.lon + box.west / perLon, z); x <= columnAt(start.lon + box.east / perLon, z); x += 1)
    for (let y = rowAt(start.lat + box.north / METERS_PER_DEGREE, z); y <= rowAt(start.lat + box.south / METERS_PER_DEGREE, z); y += 1) tiles.push({ z, x, y });
  return tiles;
}

/** From tile units to meters from the start (y down), as an SVG matrix. */
export function tileMatrix(start: Start, { z, x, y }: TileId, extent: number): number[] {
  const perLon = METERS_PER_DEGREE * Math.cos(radians(start.lat));
  const west = (lonAt(x, z) - start.lon) * perLon, east = (lonAt(x + 1, z) - start.lon) * perLon;
  const north = (latAt(y, z) - start.lat) * METERS_PER_DEGREE, south = (latAt(y + 1, z) - start.lat) * METERS_PER_DEGREE;
  return [(east - west) / extent, 0, 0, (north - south) / extent, west, -north];
}

const ROADS: Record<string, Ink> = {
  motorway: "highway", trunk: "highway", primary: "avenue", secondary: "avenue", tertiary: "avenue",
  minor: "street", path: "path", track: "path", service: "path", pier: "path", rail: "rail",
};
const NAMED_PLACES = new Set(["city", "town", "village", "suburb", "quarter", "neighbourhood"]);

function inkFor(layer: string, kind: string, area: boolean): Ink | null {
  if (layer === "transportation") return area ? null : ROADS[kind] ?? null;
  if (layer === "waterway") return area ? null : "stream";
  if (!area) return null;
  if (layer === "water") return "water";
  if (layer === "landcover") return kind === "sand" ? "sand" : kind === "grass" || kind === "wood" ? "green" : null;
  if (layer === "landuse") return kind === "cemetery" || kind === "pitch" ? "green" : null;
  return layer === "park" && kind === "public_park" ? "green" : null;
}

export function readTile(data: ArrayBuffer | Uint8Array): TileDrawing {
  const { layers } = new VectorTile(new PbfReader(data instanceof Uint8Array ? data : new Uint8Array(data)));
  const paths: Partial<Record<Ink, string>> = {};
  const labels: MapLabel[] = [];
  const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
  let extent = 4096;
  for (const name of ["landcover", "landuse", "park", "water", "waterway", "transportation"]) {
    const layer = layers[name];
    if (!layer) continue;
    extent = layer.extent;
    for (let index = 0; index < layer.length; index += 1) {
      const feature = layer.feature(index);
      const { class: kind, brunnel } = feature.properties;
      const area = feature.type === 3;
      // Piped streams, subways and road tunnels are not what a runner sees.
      const ink = feature.type === 1 || brunnel === "tunnel" ? null : inkFor(name, String(kind), area);
      if (!ink) continue;
      let d = "";
      for (const ring of feature.loadGeometry()) {
        // The reader repeats the first corner to close an area; z does that here.
        const line = area ? ring.slice(0, -1) : ring;
        if (line.length < (area ? 3 : 2)) continue;
        let { x, y } = line[0];
        d += `M${x} ${y}l`;
        for (const point of line.slice(1)) { d += `${point.x - x} ${point.y - y} `; x = point.x; y = point.y; }
        if (area) d += "z";
      }
      paths[ink] = (paths[ink] ?? "") + d;
    }
  }
  const named = (name: string, wanted: (kind: string) => boolean, base: number) => {
    const layer = layers[name];
    for (let index = 0; layer && index < layer.length; index += 1) {
      const feature = layer.feature(index);
      const label = text(feature.properties["name:latin"]) || text(feature.properties.name);
      if (feature.type !== 1 || !label || !wanted(String(feature.properties.class))) continue;
      const [[point]] = feature.loadGeometry();
      labels.push({ x: point.x, y: point.y, text: label, rank: base + (Number(feature.properties.rank) || 50) });
    }
  };
  named("place", (kind) => NAMED_PLACES.has(kind), 0);
  named("poi", (kind) => kind === "park", 100);
  return { extent, paths, labels };
}

let address: Promise<string> | null = null;
/** The service publishes its current tile address; each map update gets a new one. */
function tileAddress(): Promise<string> {
  address ??= fetch(`${SERVICE}/planet`, { credentials: "omit", referrerPolicy: "no-referrer" })
    .then(async (response) => {
      const template = response.ok ? (await response.json())?.tiles?.[0] : null;
      if (typeof template !== "string" || !template.startsWith(`${SERVICE}/`)) throw new Error("No map address");
      return template;
    })
    .catch((error) => { address = null; throw error; });
  return address;
}

const loaded = new Map<string, Promise<TileDrawing>>();
/** Each square is read once and shared by every run that crosses it. */
export function loadTile({ z, x, y }: TileId): Promise<TileDrawing> {
  const key = `${z}/${x}/${y}`;
  const kept = loaded.get(key);
  if (kept) return kept;
  const tile = tileAddress()
    .then((template) => fetch(template.replace("{z}", String(z)).replace("{x}", String(x)).replace("{y}", String(y)), { credentials: "omit", referrerPolicy: "no-referrer" }))
    .then(async (response) => {
      if (!response.ok) throw new Error("No map square");
      return readTile(await response.arrayBuffer());
    });
  loaded.set(key, tile);
  // A failed square can be tried again the next time it is needed.
  tile.catch(() => loaded.delete(key));
  if (loaded.size > KEPT_TILES) loaded.delete(loaded.keys().next().value!);
  return tile;
}
