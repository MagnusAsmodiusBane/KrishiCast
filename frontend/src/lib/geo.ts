import { geoArea } from "d3-geo";
import type { Feature, GeoJsonProperties, Geometry, Polygon } from "geojson";

// GeoJSON (RFC 7946) winds outer rings counter-clockwise; d3-geo expects clockwise
// and reads the other way round as "the whole globe minus this shape". A district
// piece is far smaller than a hemisphere, so any piece larger than one is wound the
// wrong way. Pieces are checked one by one: in a multi-part district (islands,
// enclaves) only some parts may be wound wrongly.

type Rings = Polygon["coordinates"];

function fixPolygon(rings: Rings): Rings {
  const area = geoArea({ type: "Polygon", coordinates: rings });
  return area > 2 * Math.PI ? rings.map((ring) => [...ring].reverse()) : rings;
}

export function rewind<G extends Geometry, P extends GeoJsonProperties>(
  feature: Feature<G, P>,
): Feature<G, P> {
  const g = feature.geometry as Geometry | null;
  if (!g) return feature;
  if (g.type === "Polygon") {
    return { ...feature, geometry: { ...g, coordinates: fixPolygon(g.coordinates) } as G };
  }
  if (g.type === "MultiPolygon") {
    return { ...feature, geometry: { ...g, coordinates: g.coordinates.map(fixPolygon) } as G };
  }
  return feature;
}
