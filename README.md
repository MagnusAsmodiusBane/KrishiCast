# KrishiCast

In-season crop yield forecasting for Indian districts. KrishiCast combines 25+ years of
official district crop statistics with daily weather, soil and El Niño / Indian Ocean
Dipole signals, and (in later phases) serves forecasts through a FastAPI backend and a
React map dashboard.

> **Status: phase 1 of 5, the data foundation.** The pipeline below downloads, cleans,
> validates and loads every data source into PostgreSQL. Modelling, the API and the
> dashboard come next.

## What phase 1 does

| Step | Source | Output |
| --- | --- | --- |
| `krishicast districts` | District boundaries ([INDIAN-SHAPEFILES](https://github.com/datta07/INDIAN-SHAPEFILES), MIT) | ~785 districts with an interior point, plus a simplified GeoJSON for the map |
| `krishicast yields` | Ministry of Agriculture (DES) district-wise area, production, yield | `crop_yield`: one row per district × crop × year, in t/ha |
| `krishicast weather` | [NASA POWER](https://power.larc.nasa.gov/) daily agroclimatology, 1997 → today | `weather_daily`: Tmax, Tmin, rain, radiation, humidity, root-zone soil wetness |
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

## Project layout

```text
config/                 crop calendar, district name overrides
src/krishicast/
  config.py             settings (env vars KRISHICAST_*) and crop config loader
  cli.py                `krishicast` command
  data/                 one module per source + names, crosswalk, validation
  db/                   SQLAlchemy models, engine, bulk upsert loader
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

1. **Data foundation** ← you are here
2. ML core: growth-stage features, baselines, LightGBM + PyTorch, rolling-year and
   unseen-district evaluation, conformal intervals, SHAP, El Niño-aware scenarios
3. Backend: FastAPI, precomputed forecasts, what-if scenarios, daily refresh job
4. Frontend: React + TypeScript map dashboard
5. Ship: CI/CD, deployment, model and data cards
