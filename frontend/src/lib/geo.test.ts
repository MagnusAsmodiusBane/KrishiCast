import { geoArea } from "d3-geo";
import type { Feature, MultiPolygon, Polygon } from "geojson";
import { rewind } from "./geo";

// A 1°x1° square near Pune, wound counter-clockwise (RFC 7946) and clockwise (d3).
const ccw = [[73, 18], [74, 18], [74, 19], [73, 19], [73, 18]];
const cw = [...ccw].reverse();
const feature = <G extends Polygon | MultiPolygon>(geometry: G): Feature<G, Record<string, never>> => ({
  type: "Feature",
  properties: {},
  geometry,
});

describe("rewind", () => {
  it("fixes a polygon d3 would read as the whole globe minus the district", () => {
    const f = feature<Polygon>({ type: "Polygon", coordinates: [ccw] });
    expect(geoArea(f)).toBeGreaterThan(2 * Math.PI);
    expect(geoArea(rewind(f))).toBeLessThan(0.001);
  });

  it("leaves correctly wound polygons alone", () => {
    const f = feature<Polygon>({ type: "Polygon", coordinates: [cw] });
    expect(rewind(f)).toEqual(f);
  });

  it("fixes only the wrongly wound parts of a multi-part district", () => {
    const shifted = cw.map(([x, y]) => [x! + 2, y!]);
    const f = feature<MultiPolygon>({ type: "MultiPolygon", coordinates: [[ccw], [shifted]] });
    const fixed = rewind(f);
    expect(geoArea(fixed)).toBeLessThan(0.001);
    expect(fixed.geometry.coordinates[1]).toEqual([shifted]);
  });
});
