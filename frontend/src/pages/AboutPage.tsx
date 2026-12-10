export function AboutPage() {
  return (
    <article className="prose">
      <h1>About KrishiCast</h1>
      <p style={{ marginTop: "0.75rem" }}>
        KrishiCast forecasts the yield of six crops in each Indian district and updates the forecast as the season's
        weather comes in. Each forecast has a range that has been checked against past seasons, and a breakdown of what
        moved it.
      </p>

      <h2>How a forecast is made</h2>
      <ul>
        <li>Start from the district's long-run trend in official yields.</li>
        <li>
          Add the weather observed so far this season, at each growth stage (sowing, early growth, flowering, grain fill).
        </li>
        <li>Fill the rest of the season with weather from each past season, giving many possible seasons.</li>
        <li>
          Run each one through a gradient-boosted model (LightGBM) and take the middle result. The range comes from how
          wrong past forecasts were at the same point in the season.
        </li>
      </ul>

      <h2>Data</h2>
      <ul>
        <li>Crop yields: Directorate of Economics and Statistics (DES), via the India Data Portal.</li>
        <li>Daily weather: NASA POWER (agroclimatology).</li>
        <li>Rainfall: India Meteorological Department 0.25° gridded rainfall.</li>
        <li>16-day forecast: Open-Meteo.</li>
        <li>Soil: ISRIC SoilGrids.</li>
        <li>El Niño and Indian Ocean Dipole: NOAA Climate Prediction Center.</li>
        <li>District boundaries: INDIAN-SHAPEFILES (MIT licence).</li>
      </ul>

      <h2>Limits</h2>
      <ul>
        <li>Official district yields are published years late; the newest year used is shown on every forecast.</li>
        <li>District yields are noisy and some districts report rarely. Ranges are wide on purpose.</li>
        <li>This is a portfolio project, not an official forecast. Don't base farm or trading decisions on it.</li>
      </ul>

      <h2>Code</h2>
      <p>
        Python (data pipeline, model, FastAPI), PostgreSQL, React and TypeScript. Source:{" "}
        <a href="https://github.com/MagnusAsmodiusBane/KrishiCast">github.com/MagnusAsmodiusBane/KrishiCast</a>
      </p>
    </article>
  );
}
