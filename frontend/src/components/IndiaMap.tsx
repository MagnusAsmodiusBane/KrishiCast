import { geoMercator, geoPath } from "d3-geo";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import type { DistrictShapes, ForecastRow } from "../api/client";
import { BINS, changeColor } from "../lib/colors";
import { signedPct, tha, titleCase } from "../lib/format";
import { rewind } from "../lib/geo";

const W = 760;
const H = 820;

type Props = { shapes: DistrictShapes; forecasts: ForecastRow[]; crop: string };

export function IndiaMap({ shapes, forecasts, crop }: Props) {
  const navigate = useNavigate();
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);
  const byId = useMemo(() => new Map(forecasts.map((f) => [f.district_id, f])), [forecasts]);

  const paths = useMemo(() => {
    const fixed = { ...shapes, features: shapes.features.map(rewind) };
    const projection = geoMercator().fitSize([W, H], fixed);
    const path = geoPath(projection);
    return fixed.features.map((f) => ({ id: String(f.properties.district_id), d: path(f) ?? "" }));
  }, [shapes]);

  const hovered = hover ? byId.get(hover.id) : undefined;
  const hoveredShape = hover ? shapes.features.find((f) => f.properties.district_id === hover.id) : undefined;

  return (
    <div className="map-frame">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Map of India's districts coloured by forecast change versus trend"
        onMouseLeave={() => setHover(null)}
      >
        {paths.map((p) => {
          const f = byId.get(p.id);
          return (
            <path
              key={p.id}
              d={p.d}
              className={`district${f ? "" : " nodata"}${hover?.id === p.id ? " hovered" : ""}`}
              fill={changeColor(f?.change_vs_trend_pct)}
              onMouseMove={(e) => {
                const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).parentElement!.getBoundingClientRect();
                setHover({ id: p.id, x: e.clientX - box.left, y: e.clientY - box.top });
              }}
              onClick={() => f && navigate(`/forecast/${crop}/${p.id}`)}
            />
          );
        })}
      </svg>
      {hover && hoveredShape && (
        <div className="tooltip" style={{ left: hover.x, top: hover.y }} role="status">
          <strong>{hoveredShape.properties.name}</strong>, {titleCase(hoveredShape.properties.state)}
          <br />
          {hovered ? (
            <>
              {tha(hovered.nowcast_t_ha)}{" "}
              <span>({signedPct(hovered.change_vs_trend_pct)} vs trend)</span>
            </>
          ) : (
            <span>No forecast for this crop</span>
          )}
        </div>
      )}
      <div className="legend" aria-label="Legend: forecast versus the district's trend">
        {BINS.map((b) => (
          <span key={b.label}>
            <span className="swatch" style={{ background: b.color }} aria-hidden />
            {b.label}
          </span>
        ))}
        <span>
          <span className="swatch" style={{ background: "#DDE1E6" }} aria-hidden />
          Not grown or no data
        </span>
      </div>
    </div>
  );
}
