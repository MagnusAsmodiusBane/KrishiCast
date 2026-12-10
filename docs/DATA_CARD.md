# Data card: KrishiCast

All inputs are public. Check each source's own terms before reusing its data; the notes
below are a summary, not legal advice.

| Data | Source | Coverage | Used for |
| --- | --- | --- | --- |
| Crop area, production and yield | Directorate of Economics and Statistics (DES), Ministry of Agriculture, via the India Data Portal | Districts, 1997–2023 (latest year varies by crop) | Targets, yield history |
| Daily weather | NASA POWER (agroclimatology community) | District centres, daily, 1997 onwards | Temperature, sunshine, humidity, soil moisture |
| Rainfall | India Meteorological Department, 0.25° gridded rainfall (yearly and real-time files) | All of India, daily | Rainfall by growth stage (replaces POWER rain where available) |
| 16-day forecast | Open-Meteo | District centres | First days of the rest of the season |
| Soil | ISRIC SoilGrids (WCS) | 0–30 cm, averaged over each district | Soil inputs |
| Climate indices | NOAA Climate Prediction Center (relative Niño 3.4), Indian Ocean Dipole | Monthly | El Niño state for analog years (option) |
| District boundaries | INDIAN-SHAPEFILES (MIT licence) | 791 districts | Map, spatial averages |

## Processing

- **Yields:** 455,359 raw rows → 52,571 clean district-crop-years. Cotton is reported in
  bales of 170 kg and converted to tonnes. Seasons are combined per crop. Rows with under
  100 ha or implausible yields are dropped; very low yields (below 0.2× the district's
  local 7-year median) are flagged as `suspect_low` rather than deleted, because real
  droughts look like that too.
- **District names:** official names are matched to boundaries by override, exact,
  successor-state and fuzzy matching (including repairs for truncated Karnataka names).
- **Weather:** averaged per district; IMD rain is area-weighted over each district's
  grid cells. Anomalies are against each district's 1997–2014 normal.
- **No leakage:** every feature for a season uses only data available before that
  season's yield would be published.

## Known issues

- Official yields arrive years late (the latest wheat year here is 2022).
- Some district series contain placeholder or repeated values.
- District boundaries change over time (new districts are split from old ones); yields
  of new districts start when they were created.
- NASA POWER is a coarse reanalysis; IMD gridded rain is preferred where available.
