"use client";

import { useEffect, useState } from "react";
import { placeLabels, type PlacedLabel } from "@/lib/map-labels";
import { INKS, type Fit, type Start } from "@/lib/route-fit";
import type { TileDrawing, TileId } from "@/lib/street-map";

type Placed = { id: TileId; matrix: number[]; drawing: TileDrawing };
const matrix = (values: number[]) => `matrix(${values.map((value) => Number(value.toPrecision(8))).join(" ")})`;

/** The map squares behind a frame. Empty until they arrive, and for good if they never do. */
function useSquares(start: Start | null, fit: Fit | null, extra: number): Placed[] {
  const [placed, setPlaced] = useState<Placed[]>([]);
  const area = start && fit ? [start.lat, start.lon, fit.scale, fit.box.west, fit.box.east, fit.box.south, fit.box.north].join() : "";
  useEffect(() => {
    if (!start || !fit) return;
    let current = true;
    void import("@/lib/street-map").then(async (map) => {
      const squares = map.tilesFor(start, fit.box, map.tileLevel(start.lat, fit.scale, extra));
      // Far more than any real route needs; a bad track must not flood the service.
      if (squares.length > 12) return;
      const drawings = await Promise.allSettled(squares.map(map.loadTile));
      if (current) setPlaced(drawings.flatMap((result, index) => result.status === "fulfilled" ? [{ id: squares[index], drawing: result.value, matrix: map.tileMatrix(start, squares[index], result.value.extent) }] : []));
    }).catch(() => { /* The route stands on its own. */ });
    return () => { current = false; };
    // `area` stands for everything read from start and fit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [area, extra]);
  return placed;
}

/** At most a few names, best known first. Never on top of each other, under the route or over the edge. */
function pickLabels(placed: Placed[], fit: Fit, width: number, height: number, route: number[][]): PlacedLabel[] {
  const all = placed.flatMap(({ matrix: [a, , , d, e, f], drawing }) => drawing.labels.map((label) => {
    const [x, y] = fit.project([label.x * a + e, -(label.y * d + f)]);
    return { x, y, text: label.text, rank: label.rank };
  }));
  return placeLabels(all, route.map(fit.project), width, height);
}

/** Streets, parks and water, drawn under a route inside its own SVG. */
export function StreetMap({ start, fit, width, height, extra = 0, labelsAround }: { start: Start | null; fit: Fit | null; width: number; height: number; extra?: number; /** The route the names must keep clear of. Leave it out for a map without names. */ labelsAround?: number[][] }) {
  const placed = useSquares(start, fit, extra);
  if (!fit || !placed.length) return null;
  return <g className="street-map" aria-hidden="true">
    <g transform={matrix(fit.matrix)}>
      {INKS.map((ink) => placed.map(({ id, drawing, matrix: place }) => drawing.paths[ink]
        ? <path key={`${ink}/${id.z}/${id.x}/${id.y}`} data-ink={ink} transform={matrix(place)} d={drawing.paths[ink]} /> : null))}
    </g>
    {labelsAround ? pickLabels(placed, fit, width, height, labelsAround).map((label) => <text key={label.text} x={label.x.toFixed(1)} y={label.y.toFixed(1)}>{label.text}</text>) : null}
  </g>;
}

/** Required wherever the maps appear. */
export function MapCredit() {
  return <p className="map-credit">Maps: <a href="https://openfreemap.org" target="_blank" rel="noreferrer">OpenFreeMap</a> <a href="https://www.openmaptiles.org/" target="_blank" rel="noreferrer">© OpenMapTiles</a> Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a></p>;
}
