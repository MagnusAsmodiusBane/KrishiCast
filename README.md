# KrishiCast

**District crop yield forecasts for India, updated as the season's weather comes in.**

**Live site:** https://magnusasmodiusbane.github.io/KrishiCast/

KrishiCast forecasts six crops (rice, wheat, maize, cotton, soybean, groundnut) in every
Indian district. Each forecast has an 80% range that has been checked against past
seasons, and a breakdown of what moved it, from rainfall at flowering to recent yields.

## Results

Backtest over 2015–2022 (15,213 district-seasons), each year predicted by a model trained
only on earlier years and only with yields that would have been published by then:

| | Typical error | Better than the district trend |
| --- | --- | --- |
| At sowing | 0.628 t/ha | 12.4% |
| At harvest | 0.622 t/ha | 13.3% |
| 80% ranges | contain 84% of actual yields | |

Details, limitations and what didn't work: [model card](docs/MODEL_CARD.md),
[data card](docs/DATA_CARD.md).

## How it's built

```
public data ──> pipeline ──> features ──> LightGBM ──> publish ──> PostgreSQL ──> FastAPI
(DES yields,    (Python,     (growth-     + conformal              (forecasts,     (read-only)
 NASA POWER,     Pandera,     stage        ranges                   reasons,            │
 IMD rain,       Alembic)     weather)     + TreeSHAP                history)     export-site
 SoilGrids,                               + in-season                                  │
 NOAA ENSO)                                 scenarios                     static snapshot
                                                                                       │
                                                        React + TypeScript site on GitHub Pages
```

- **Data:** 52,571 clean district-crop-years from 455,359 official rows; 8.6M district-days
  of weather; IMD gridded rain; soil; climate indices. Validated (Pandera), versioned in
  PostgreSQL with migrations.
- **Model:** LightGBM on weather anomalies by growth stage, trained on deviations from
  each district's trend; split-conformal 80% ranges; exact TreeSHAP explanations.
- **In-season nowcast:** weather so far + 16-day forecast + each past season for the rest
  of it; accuracy measured at 0–100% of the season.
- **Honest evaluation:** rolling-origin by year, unseen-district tests, and the same
  4-year publication lag in training, testing and live use.
- **Serving:** a publish job writes forecasts to PostgreSQL; a read-only FastAPI serves
  them; the public site is a static export of the same API responses, so there's no
  server to sleep or go down.
- **Engineering:** 100+ Python tests, frontend unit and page tests, CI for both, typed API
  client generated from OpenAPI, Docker.

## What phase 1 does

| Step | Source | Output |
| --- | --- | --- |
| `krishicast districts` | District boundaries ([INDIAN-SHAPEFILES](https://github.com/datta07/INDIAN-SHAPEFILES), MIT) | ~785 districts with an interior point, plus a simplified GeoJSON for the map |
| `krishicast yields` | Ministry of Agriculture (DES) district-wise area, production, yield | `crop_yield`: one row per district × crop × year, in t/ha |
| `krishicast weather` | [NASA POWER](https://power.larc.nasa.gov/) daily agroclimatology, 1997 → today | `weather_daily`: Tmax, Tmin, rain, radiation, humidity, root-zone soil wetness |
| `krishicast rain` | [IMD](https://imdpune.gov.in/) 0.25° gridded daily rainfall (rain-gauge based) | `rain_imd.parquet`: district-average daily rainfall; replaces NASA POWER rainfall in the features |
| `krishicast forecast` | [Open-Meteo](https://open-meteo.com/) 16-day forecast | `weather_forecast`, stored per issue date |
| `krishicast climate` | NOAA CPC relative Niño 3.4 and Dipole Mode Index | `climate_index`, monthly |
| `krishicast soil` | [ISRIC SoilGrids 2.0](https://soilgrids.org/) maps via WCS | `soil`: district-average texture, organic carbon, pH, CEC, nitrogen (0–30 cm) |
| `krishicast load-db` | all of the above | PostgreSQL tables, loaded with idempotent upserts |

Six crops are configured in [`config/crops.yaml`](config/crops.yaml): rice, wheat, maize,
cotton, soybean and groundnut, each with its seasons, units, plausible yield range and
growth-stage calendar.

### Data quality, built in

- **District name matching.** Crop files, boundary files and older datasets spell districts
  differently ("Ahmadnagar" / "Ahmednagar", "24 Paraganas North" / "North Twenty-Four
  Parganas", 2005 "Andhra Pradesh" rows for districts now in Telangana). The crosswalk tries
  overrides, then exact, fuzzy and successor-state matches, and writes every unmatched name
  to `data/interim/unmatched_districts.csv`. Fix those by adding rows to
  `config/district_overrides.csv`.
- **Units.** Cotton is reported in bales of 170 kg; it is converted to tonnes.
- **Outliers.** Yields outside the crop's plausible range, or more than 3× above or below the
  district's own median, are removed and logged with a reason in
  `data/interim/yield_rejected_rows.csv`.
- **Contracts.** Every processed table is checked with a [Pandera](https://pandera.readthedocs.io/)
  schema before it is saved, so bad data fails loudly at the step that produced it.

## Quick start

Needs Python 3.11+ and Docker.

```bash
# 1. Environment
python -m venv .venv && source .venv/bin/activate      # or: conda create -n krishicast python=3.12
pip install -e ".[dev]"
cp .env.example .env

# 2. Database
docker compose up -d db
alembic upgrade head

# 3. Data (see "Getting the crop data" first)
krishicast districts
krishicast yields
krishicast climate
krishicast forecast
krishicast weather     # ~800 requests; resumable if interrupted
krishicast rain        # IMD gridded rainfall, ~25 MB per year; resumable
krishicast soil        # 84 map tiles (~60 MB) for all of India; resumable
krishicast load-db
```

`make data` runs the whole pipeline. Browse the database at http://localhost:8080
(Adminer; system *PostgreSQL*, server `db`, user/password/database `krishicast`).

### Without Docker (PostgreSQL inside a conda environment)

If you use conda and don't want Docker, PostgreSQL can live inside the project's conda
environment. Removing the environment later removes PostgreSQL with it. These commands
work in Anaconda Prompt on Windows and in a terminal on macOS/Linux; run them from the
project folder.

```bash
# One-time setup
conda create -n krishicast python=3.12 -y
conda activate krishicast
pip install -e ".[dev]"
conda install -c conda-forge postgresql -y
initdb -D ../pgdata -U krishicast --auth=trust -E UTF8   # database files, outside the repo
pg_ctl -D ../pgdata -l ../pgdata/log.txt start
createdb -U krishicast krishicast
cp .env.example .env                                     # Windows: copy .env.example .env
alembic upgrade head
```

Each working session starts with `conda activate krishicast` and the `pg_ctl ... start`
line; `pg_ctl -D ../pgdata stop` shuts the database down. `--auth=trust` skips passwords,
which is fine for a database only reachable from your own machine; the password in `.env`
is simply ignored.

Notes:

- On Windows there is no `make`: run the `krishicast ...` commands one by one.
- If `pg_ctl` reports the port is in use, another PostgreSQL is running. Start this one on
  another port with `pg_ctl -D ../pgdata -o "-p 5433" -l ../pgdata/log.txt start`, add
  `-p 5433` to `createdb`, and change the port in `KRISHICAST_DATABASE_URL` in `.env`.
- To remove everything afterwards: `conda deactivate`, `conda env remove -n krishicast`,
  `conda clean --all -y`, then delete the `pgdata` folder.

### Getting the crop data

The government portal has no stable download API, so this one step is manual. Put the files
in `data/raw/apy/` (CSV or XLSX, any number of files):

1. Go to **data.desagri.gov.in → Crop APY report**, choose district-wise data for all states
   and seasons and the six crops, and export. Alternatively, use the per-crop files on
   **dataful.in** (same source, 1997–98 onward) or the older data.gov.in "District-wise,
   season-wise crop production statistics" CSV (1997–2015).
2. Run `krishicast yields`. If an export uses column names the loader doesn't know, the error
   message lists them; add them to `COLUMN_ALIASES` in `src/krishicast/data/yields.py`.
3. Open `data/interim/unmatched_districts.csv` and add overrides for anything important.

## Why these weather sources

Open-Meteo's free tier weights requests by days × locations × variables, so downloading
30 years for ~800 districts would use about a month of the free quota. NASA POWER returns
the full history for a point in one request and is built for agricultural modelling, so it
supplies all observed weather. Open-Meteo supplies only the 16-day forecast (~16 batched
requests a day). Phase 2 bias-corrects the forecast against POWER so the two join cleanly.

## Phase 2: features and models

```bash
krishicast features            # -> data/processed/features.parquet (~1 min)
krishicast train               # evaluate, write reports/, save models/lightgbm.txt
krishicast train --spatial     # also test on districts the model never saw
krishicast experiment          # compare model setups side by side (reports/experiments_*.md)
krishicast intervals           # calibrated 80% prediction ranges
krishicast explain             # why each forecast is what it is
krishicast nowcast-backtest    # accuracy as the season unfolds (--reuse: rewrite reports fast)
krishicast nowcast --crop wheat  # this season's forecast, updated with the weather so far
```

Rainfall comes from IMD's gridded dataset when `krishicast rain` has been run
(`--rain power` switches back to NASA POWER for comparison).

**Feature table** (one row per district × crop × season year):

- *Growth-stage weather*: for each crop's sowing, vegetative, flowering and grain-fill
  months (from `config/crops.yaml`): rainfall, mean Tmax/Tmin, growing degree days,
  heat-stress days, longest dry spell, radiation, humidity, soil wetness, plus
  whole-season totals. Rabi months after the new year count towards the sowing year.
- *Climate drivers*: El Niño (Niño 3.4) for Apr–Jun, Jun–Sep and Oct–Dec; Indian Ocean
  Dipole for Jun–Sep and Sep–Nov.
- *History*: the latest published yield, the 5-year mean and a linear trend, all computed
  from **published years only**. Official district yields trail the season by several
  years (in this data, 2022 is the latest wheat year for the 2026 season), so with
  `--history-lag N` a season-Y forecast only sees yields up to Y − N. The default works
  the lag out from the data, and the same lag is used for training, the backtest and live
  forecasts.
- *Soil* (district averages; gaps filled from the 3 nearest districts) and *location*.

**Models**: two baselines (last year's yield; the district trend) and LightGBM, which
predicts the relative departure from trend, `(yield − trend) / trend`, so one model serves
crops whose yields differ tenfold. Model inputs come from an allow-list, so current-year
area or production can never leak in.

**Evaluation**: for each of the last 8 years *Y*, a model trained only on years before *Y*
predicts *Y*. With `--spatial`, districts are also split into 5 groups and each group is
predicted by a model that never saw it. Scores are RMSE, MAE, MAPE, R² and
**skill = 1 − RMSE_model / RMSE_trend**. Results land in `reports/metrics.md`.

### Results so far

Out-of-sample, test years 2015–2022 (15,992 district-crop-years), each year predicted by a
model trained only on earlier years, with a 1-year history lag (last year's yield known):

| Model | RMSE (t/ha) | Skill vs trend | Variation explained* |
| --- | --- | --- | --- |
| District trend (baseline) | 0.565 | 0 | 0 |
| Last year's yield (baseline) | 0.622 | −10.1% | — |
| First LightGBM: raw weather, NASA POWER rainfall | 0.552 | 2.2% | 4.3% |
| Best setup, NASA POWER rainfall | 0.537 | 4.9% | 9.5% |
| **Default model, IMD gridded rainfall** | **0.528** | **6.6%** | **12.7%** |
| Default model, districts never seen in training | 0.529 | 6.4% | 12.3% |

\* Share of the year-to-year variation the trend misses that the model explains:
1 − (RMSE / RMSE_trend)².

**Realistic setting: 4-year history lag.** Official district yields trail the season (the
latest wheat year here is 2022, for the 2026 season), so the deployed model only sees
yields up to Y − 4. Same test years (15,213 district-crop-years with enough history):

| Model | RMSE (t/ha) | Skill vs trend | Variation explained |
| --- | --- | --- | --- |
| District trend, extended 4 years | 0.717 | 0 | 0 |
| Latest published yield (4 years old) | 0.719 | −0.4% | — |
| **Default model** | **0.622** | **13.3%** | **24.8%** |

Skill vs trend is higher than with a 1-year lag, but accuracy is not: RMSE grows from
0.528 to 0.622 t/ha. A trend extended 4 years is a much weaker baseline, and the model
recovers more of it. Both settings are reported so that neither number is read alone.

What moved the numbers (`reports/experiments_round*.md`): expressing weather relative to
each district's normal; dropping El Niño and state as direct inputs (with only ~15 years of
history, both let the model memorise particular years and regions); area-weighted
training; and switching rainfall from a single NASA POWER point to district-averaged IMD
gridded rainfall. Rain-fed crops gain most (cotton, soybean); irrigated wheat and rice are
shielded from weather, so they gain least. Skill is almost unchanged for districts the model
has never seen, so it is learning weather effects, not memorising districts.

The tests include a synthetic world with known weather effects (February heat cuts wheat
yields; monsoon rain lifts rice) to check that the pipeline finds real signal and that no
future information reaches a model.

### Prediction ranges and explanations

```bash
krishicast intervals                                  # 80% ranges + coverage check (~5 min)
krishicast explain                                    # reports/drivers.md, explanations_sample.md
krishicast explain --district maharashtra--pune --crop soybean
```

Every forecast comes with an **80% range** and the **reasons** behind it:

```text
  Trend: 3.61 t/ha   Forecast: 2.86 t/ha   80% range: 2.78-3.23 t/ha
  Why:
    Rain over the season: 29% below normal                     -0.48 t/ha
    Rain at sowing: 27% below normal                           -0.07 t/ha
```

- *Ranges* use conformal prediction on the model's own out-of-sample errors. Each error is
  scaled by how volatile the district's yields have been, so rain-fed districts get wider
  ranges than steady irrigated ones; lower and upper limits are set separately, so ranges
  can be lopsided (droughts cut deeper than good years lift). Each test year is calibrated
  only on the 6 years before it, and `reports/intervals.md` checks that about 80% of actual
  yields really fall inside.
- *Explanations* are exact TreeSHAP values from LightGBM (`pred_contrib`), converted to
  t/ha and grouped into readable drivers. They add up: trend + contributions = forecast.

### In-season nowcast

```bash
krishicast nowcast-backtest --compare     # replay 2009-2022 (~20 min)
krishicast weather --recent               # refresh the last 15 months of weather (minutes)
krishicast forecast                       # next 16 days (Open-Meteo)
krishicast climate                        # latest El Niño reading
krishicast nowcast --crop wheat           # this season, every district
krishicast nowcast --crop wheat --district punjab--ludhiana --analogs enso
```

A forecast made at sowing knows nothing about the season's weather; one made at harvest
knows all of it. In between, the nowcast completes the season with scenarios: weather
observed so far, then the 16-day forecast, then the rest of the season borrowed from each
earlier year. Each scenario goes through the trained model and the nowcast is their median.
With `--analogs enso`, only the 8 years whose El Niño state at the same time of year was
closest are used.

The backtest replays every season at 0%, 25%, 50%, 75% and 100% of the season, with
models trained only on earlier years and analog years only from before the target year.
Results, test years 2015-2022 (15,992 district-crop-years), 1-year history lag:

| Season observed | Skill, 1-year lag | Skill, 4-year lag (deployed) | Variation explained, 4-year lag |
| --- | --- | --- | --- |
| 0% (at sowing) | 3.9% | 12.4% | 23.3% |
| 25% | 4.0% | 12.5% | 23.5% |
| 50% | 4.6% | 12.7% | 23.7% |
| 75% | 5.7% | 13.0% | 24.3% |
| 100% (harvest) | 6.5% | 13.3% | 24.8% |

80% ranges contain 82-84% of actual yields at every stage (`reports/nowcast.md`).

Even before sowing the model beats the trend (recent yields, soil and area carry
information); weather adds the rest as it arrives: about 2.6 points of skill with a
1-year lag, about 1 point with the realistic 4-year lag, where most of the gain comes from
correcting the stale trend. **El Niño analogs did not help**: they
matched or trailed using all earlier years at every stage (3.3% vs 3.9% skill at sowing),
consistent with phase 2a, where El Niño as a direct input also hurt. With only ~12-25
earlier seasons, keeping 8 of them adds more sampling noise than the weak district-level
El Niño signal removes, so all years is the default and El Niño matching is an option.

The first live run exposed a gap: last season's yield was always known in the backtest
but never live, and live forecasts came out shifted (86% of districts below trend, median
−6.5%). Training, backtesting and forecasting now share one publication lag, so the
scores describe the situation the live forecast is actually in. After the fix, the
2026 wheat nowcast is centred on the trend (median −2.1%, 61% of districts below).

## Phase 3: the API

```bash
pip install -e ".[dev,api]"
alembic upgrade head            # adds the forecast tables (migration 0003)
krishicast publish              # nowcast every crop, write forecasts + reasons to the database
krishicast serve                # http://127.0.0.1:8000/docs
```

**Design: batch scoring, then serving.** `publish` does the heavy work (weather scenarios,
LightGBM, TreeSHAP) and writes the results to four tables: `forecast_run`, `forecast`,
`forecast_driver` and `report`. The API only reads them. Responses come back in
milliseconds, the server never loads the model, pandas or the 8.6M weather rows (about
80 MB of memory), and the database it needs is small enough for a free cloud tier.
Each publish adds a run; earlier runs keep their forecasts, so the site can show how a
forecast moved through the season.

| Endpoint | What it returns |
| --- | --- |
| `GET /health` | API and database status |
| `GET /api/v1/meta` | Crops published, latest weather date, El Niño state |
| `GET /api/v1/crops` | Each crop's season months and latest run |
| `GET /api/v1/forecasts/{crop}` | Every district's forecast and 80% range (map and table) |
| `GET /api/v1/forecasts/{crop}/{district_id}` | One forecast: range, reasons, how it moved this season, recent yields |
| `GET /api/v1/districts` | Districts, filterable by `state`, `q` (name search) and `crop` |
| `GET /api/v1/districts/geojson` | Simplified district boundaries for the map |
| `GET /api/v1/districts/{district_id}` | District facts and the crops it reports |
| `GET /api/v1/districts/{district_id}/yields?crop=` | Official yield history |
| `GET /api/v1/accuracy` | Backtest scores, range coverage, model facts |

Reasons are grouped by weather type across the season ("Rain: mostly at flowering,
204 mm vs normal 109 mm (+87%)") and always add up to forecast − trend. The API is
read-only (GET only), sends cache headers and gzip, and allows browser calls from the
origins in `KRISHICAST_API_CORS_ORIGINS` (the React dev server by default).

With Docker: `docker compose up -d --build api` starts the API next to the database; run
`krishicast publish` on the host to fill it.

## Phase 4: the website

```bash
conda install -c conda-forge nodejs=22   # once, inside the krishicast environment
cd frontend
npm install
npm run dev                               # http://localhost:5173 (needs `krishicast serve`)
```

Three pages, all reading the API:

- **Map:** every district coloured by forecast vs its trend, the season strip (months
  observed so far vs filled from past seasons), biggest drops and gains, district search.
- **District:** the forecast with its 80% range, trend and latest published yield; a
  waterfall of the reasons from trend to forecast; yield history with the unpublished
  years hatched; how the forecast moved through the season.
- **Accuracy:** backtest error vs the trend, skill through the season, range coverage,
  and what didn't work.

Built with Vite, React 19, TypeScript, React Router, TanStack Query and d3 (SVG map and
charts, no map tiles or API keys). API types are generated from the backend's OpenAPI
schema (`make api-types`); CI fails if the API changes without regenerating them.
`npm test` runs Vitest unit and page tests. For a production build, set
`VITE_API_BASE_URL` to the API's address and add the site's origin to
`KRISHICAST_API_CORS_ORIGINS`.

## Phase 5: release and deploy

The public website is static: GitHub Pages serves the built site plus a snapshot of every
API response. Static hosting doesn't sleep (free API hosts spin down after ~15 minutes
idle and take about a minute to wake), and each deploy replaces the old version only once
the new one is complete.

**Releasing new forecasts** (from your laptop, whenever you like):

```bash
pg_ctl -D ..\pgdata -l ..\pgdata\log.txt start    # PostgreSQL running
krishicast release            # refresh recent weather, publish, export site-data/
git add site-data
git commit -m "Forecasts with weather to <date>"
git push                      # GitHub builds and deploys the site (~2 minutes)
```

`release` keeps going if a source is down (it uses the data already on disk and says
which step it skipped). Exporting the same forecasts twice gives a byte-identical
snapshot, so there's nothing to commit unless something changed. The site keeps serving
the last snapshot indefinitely, even if the local environment is deleted.

**One-time setup:** repository Settings → Pages → Source: **GitHub Actions**. The
`Website` workflow then builds on every push that touches `site-data/` or `frontend/`,
deploys, and smoke-tests the live site; a failure emails the repository owner.

**Running the API publicly (optional):** the Dockerfile serves the API on any container
host (for example Render, with a free Neon PostgreSQL). Set `KRISHICAST_DATABASE_URL`,
point `krishicast publish` at the same database, and add the site's origin to
`KRISHICAST_API_CORS_ORIGINS`. The public site doesn't need it.

## Project layout

```text
config/                 crop calendar, district name overrides
src/krishicast/
  config.py             settings (env vars KRISHICAST_*) and crop config loader
  cli.py                `krishicast` command
  data/                 one module per source + names, crosswalk, validation
  db/                   SQLAlchemy models, engine, bulk upsert loader
  ml/                   features, baselines, LightGBM, evaluation, training,
                        prediction ranges, explanations, in-season nowcast
  publish.py            writes forecasts to the database for the API
  site.py               static snapshot export and the one-command release
  api/                  FastAPI app, response schemas, endpoints
frontend/               React + TypeScript website (map, district pages, accuracy)
site-data/              snapshot of the published forecasts (built into the website)
docs/                   model card, data card
alembic/                database migrations
tests/                  unit and end-to-end tests on small fixture files
data/                   raw / interim / processed (git-ignored)
```

## Tests

```bash
pytest                    # unit tests + end-to-end pipeline on fixtures (SQLite)
KRISHICAST_TEST_DATABASE_URL=postgresql+psycopg://krishicast:krishicast@localhost:5432/krishicast pytest
ruff check src tests
```

CI (GitHub Actions) runs lint, applies the migrations to a real PostgreSQL service and runs
the full test suite, including the PostgreSQL COPY fast path.

## Data credits and licences

- District boundaries: INDIAN-SHAPEFILES by datta07 on GitHub (MIT).
- Crop statistics: Directorate of Economics and Statistics, Ministry of Agriculture and
  Farmers Welfare, Government of India.
- Weather history: NASA Langley Research Center POWER Project.
- Weather forecast: Open-Meteo.com, CC BY 4.0 (free tier is for non-commercial use).
- El Niño and IOD indices: NOAA Climate Prediction Center.
- Soil: ISRIC SoilGrids 2.0, CC BY 4.0.

## Roadmap

1. **Data foundation** (done)
2. **ML core** (done): growth-stage features, baselines, LightGBM, rolling-year and
   unseen-district evaluation, conformal ranges, TreeSHAP explanations, in-season nowcast
   with El Niño analogs tested, realistic publication lag (a PyTorch sequence model was
   deferred: LightGBM on ~15 years of seasons leaves little for it to add)
3. **Backend** (done): FastAPI over precomputed forecasts (publish job, read-only API)
4. **Frontend** (done): React + TypeScript map, district pages, accuracy page
5. **Ship** (done): static snapshot export, one-command release, GitHub Pages deploy with
   smoke test, model and data cards
