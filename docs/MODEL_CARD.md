# Model card: KrishiCast district yield forecaster

## What it does

Forecasts the yield (tonnes per hectare) of six crops (rice, wheat, maize, cotton,
soybean, groundnut) for each Indian district and season, updated as the season's weather
arrives. Each forecast has an 80% prediction range and a breakdown of the reasons behind
it.

**Intended use:** a portfolio demonstration of an end-to-end forecasting system, and a
starting point for anyone exploring district yield variation. **Not for** farm, credit,
insurance, procurement or trading decisions. It is not an official forecast.

## How it works

| Part | Choice |
| --- | --- |
| Baseline | Each district's linear yield trend (up to 15 published years, at least 5) |
| Target | Relative deviation from that trend: (yield − trend) / trend |
| Model | LightGBM gradient-boosted trees: 1,200 trees, 63 leaves, learning rate 0.02, Huber loss |
| Weighting | √(area sown in the latest published year): big growing districts count more |
| Inputs | Weather anomalies by growth stage (sowing, early growth, flowering, grain fill, whole season): rain, day and night temperature, growing degree days, hot days, longest dry spell, sunshine, humidity, soil moisture. Yield history (latest published yield, 5-year mean, trend, area). Soil (clay, sand, silt, organic carbon, pH, CEC, nitrogen). Latitude, longitude, crop |
| Not used | El Niño/IOD indices and state (both made backtests worse), raw (non-anomaly) weather |
| In-season | Weather observed so far, the 16-day forecast, then each past season's weather for the rest: one forecast per scenario, the median is reported |
| Ranges | Split conformal prediction on out-of-sample errors, scaled by each district's yield volatility, calibrated separately at each stage of the season |
| Explanations | Exact TreeSHAP values (LightGBM `pred_contrib`), converted to t/ha and grouped by weather type; they add up to forecast − trend |

**Publication lag.** Official district yields are published years after the season. In
this data the latest wheat year is 2022, so a 2026 forecast uses yields up to 2022. The
model is trained, tested and run with the same 4-year lag.

## Evaluation

Rolling-origin backtest: each test year (2015–2022) is predicted by a model trained only
on earlier years, using only yields published by then. 15,213 district-crop-years.

| Forecast | Typical error (RMSE, t/ha) | Better than trend |
| --- | --- | --- |
| District trend, extended 4 years | 0.717 | 0 |
| Latest published yield (4 years old) | 0.719 | −0.4% |
| **KrishiCast model, end of season** | **0.622** | **13.3%** |

Through the season (all crops): 12.4% better than trend at sowing, 12.7% at mid-season,
13.3% at harvest. With a 1-year lag (last season's yield known) the model's error is
lower (0.528 t/ha) but its edge over the trend is smaller (6.5%): the trend is a much
stronger baseline when it is fresh.

80% ranges contained 84% of actual yields (82–89% by crop); average width 2.0 t/ha.

## Limitations

- **Stale yields.** A 4-year-old trend and history limit accuracy more than any weather
  input. Fresher official data would help most.
- **Noisy district records.** Some districts report rarely or with placeholder values
  (for example a flat 1.0 t/ha series for years); ranges are wide partly for this reason.
- **Small districts.** Districts with little of a crop have erratic yields and large
  percentage swings; the site ranks only districts with at least 5,000 ha.
- **Weather, not management.** Irrigation, seed, prices and pests are only captured
  indirectly, through history and location.
- **Climate drift.** Past seasons fill the rest of the season, so an unusual future
  season is under-represented until it is observed.

## What didn't work

- El Niño analog years (the 8 most similar seasons) did not beat using all past seasons
  at any stage of the season.
- El Niño/IOD indices and state as direct inputs lowered backtest skill.
- The first live run assumed last season's yield was known; it never is, and forecasts
  came out shifted low (86% of districts below trend). Fixed by the shared publication lag.
