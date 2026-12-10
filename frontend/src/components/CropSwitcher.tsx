import { NavLink } from "react-router";
import type { Crop } from "../api/client";
import { cropName } from "../lib/format";

export function CropSwitcher({ crops }: { crops: Crop[] }) {
  return (
    <nav aria-label="Crop">
      <ul className="crops">
        {crops.map((c) => {
          const inSeason = c.latest_run != null && c.latest_run.season_observed < 0.999;
          return (
            <li key={c.crop}>
              <NavLink to={`/map/${c.crop}`} className={({ isActive }) => (isActive ? "active" : "")}>
                {cropName(c.crop)}
                {inSeason && <span className="in-season">in season</span>}
              </NavLink>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
