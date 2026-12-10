"""Command-line entry point: ``krishicast <step>``.

Typical first run::

    krishicast districts      # boundaries -> districts table (~1 min)
    krishicast yields         # your APY files in data/raw/apy -> crop_yield
    krishicast climate        # El Nino + IOD indices (seconds)
    krishicast soil           # SoilGrids maps for all of India, resumable
    krishicast weather        # NASA POWER 1997-today, resumable
    krishicast forecast       # Open-Meteo 16-day forecast
    krishicast load-db        # everything above -> PostgreSQL
"""

from __future__ import annotations

import logging
from pathlib import Path

import typer

app = typer.Typer(add_completion=False, help="KrishiCast data pipeline.")


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


@app.command()
def districts(force: bool = typer.Option(False, help="Re-download the boundary file")) -> None:
    """Download district boundaries and build the districts table."""
    from krishicast.data import districts as mod

    table = mod.run(force=force)
    typer.echo(f"{len(table)} districts saved.")


@app.command()
def yields() -> None:
    """Clean APY files from data/raw/apy and match them to districts."""
    from krishicast.data import yields as mod

    table = mod.run()
    typer.echo(f"{len(table)} district-crop-years saved. Check data/interim/ for reports.")


@app.command()
def weather(
    force: bool = typer.Option(False, help="Re-download cached districts"),
    recent: bool = typer.Option(False, help="Refresh only the last 15 months (for nowcasts)"),
) -> None:
    """Download daily weather history from NASA POWER."""
    from krishicast.data import weather_power as mod

    table = mod.run(force=force, recent=recent)
    typer.echo(f"{len(table)} district-days saved.")


@app.command()
def forecast() -> None:
    """Download the 16-day Open-Meteo forecast for every district."""
    from krishicast.data import weather_forecast as mod

    table = mod.run()
    typer.echo(f"{len(table)} forecast rows saved.")


@app.command()
def rain(
    start_year: int = typer.Option(None, help="First year (default: history start)"),
    end_year: int = typer.Option(None, help="Last year (default: this year)"),
) -> None:
    """Download IMD 0.25-degree gridded rainfall and average it per district."""
    from krishicast.data import rain_imd as mod

    table = mod.run(start_year=start_year, end_year=end_year)
    typer.echo(f"{len(table):,} district-days of IMD rainfall saved.")


@app.command()
def climate() -> None:
    """Download El Nino (Nino 3.4) and Indian Ocean Dipole indices."""
    from krishicast.data import climate as mod

    table = mod.run()
    typer.echo(f"{len(table)} monthly index values saved.")


@app.command()
def soil(force: bool = typer.Option(False, help="Re-download cached map tiles")) -> None:
    """Download SoilGrids soil maps and average them over each district."""
    from krishicast.data import soil as mod

    table = mod.run(force=force)
    typer.echo(f"Soil saved for {len(table)} districts.")


@app.command()
def features(
    drop_suspect: bool = typer.Option(
        False, help="Leave out yields flagged suspect_low (for comparison runs)"
    ),
    rain: str = typer.Option("auto", help="Rainfall source: auto, imd or power"),
    history_lag: int = typer.Option(
        None, help="Years official yields trail the season (default: from the data)"
    ),
) -> None:
    """Build the model feature table (data/processed/features.parquet)."""
    from krishicast.ml import features as mod

    table = mod.run(drop_suspect=drop_suspect, rain=rain, history_lag=history_lag)
    lag = int(table["history_lag"].iloc[0])
    typer.echo(f"{len(table):,} rows x {table.shape[1]} columns saved (yield history lag {lag}).")


@app.command()
def train(
    test_years: int = typer.Option(8, help="How many of the latest years to test on"),
    spatial: bool = typer.Option(
        False, help="Also hold out districts: test on districts never seen in training"
    ),
    models: str = typer.Option("last_year,trend,lightgbm", help="Comma-separated models"),
) -> None:
    """Evaluate models year by year, write reports/, and save the final LightGBM model."""
    from krishicast.ml import train as mod

    metrics = mod.run(n_test_years=test_years, spatial=spatial, model_names=models.split(","))
    overall = metrics[metrics["crop"] == "all"][
        ["model", "n", "rmse_t_ha", "mape_pct", "r2", "skill_vs_trend", "skill_area_w"]
    ]
    typer.echo(overall.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    name = "metrics_unseen_districts.md" if spatial else "metrics.md"
    typer.echo(f"Per-crop results: reports/{name}")


@app.command()
def experiment(
    test_years: int = typer.Option(8, help="How many of the latest years to test on"),
    round_: int = typer.Option(2, "--round", help="Which set of experiments (1 or 2)"),
) -> None:
    """Compare model setups (raw vs relative weather, weighting, ...) in one table."""
    from krishicast.ml import experiments as mod

    result = mod.run(n_test_years=test_years, round_=round_)
    cols = ["rmse_t_ha", "skill", "var_explained", "skill_area_w"]
    typer.echo(result[cols].to_string(float_format=lambda v: f"{v:.3f}"))
    typer.echo(f"Per-crop skill: reports/experiments_round{round_}_*.md")


@app.command()
def intervals(
    test_years: int = typer.Option(8, help="How many of the latest years to test on"),
) -> None:
    """Calibrate 80% prediction ranges and check their coverage year by year."""
    from krishicast.ml import intervals as mod

    summary = mod.run(n_test_years=test_years)
    typer.echo(summary.to_string(float_format=lambda v: f"{v:.3f}"))
    typer.echo("Details: reports/intervals.md; live multipliers: models/intervals.json")


@app.command()
def explain(
    district: str = typer.Option(None, help="District id, e.g. maharashtra--pune"),
    crop: str = typer.Option(None, help="Crop, e.g. soybean"),
    year: int = typer.Option(None, help="Season year (default: latest)"),
) -> None:
    """Explain forecasts: one district, or reports for the latest year."""
    from krishicast.ml import explain as mod

    typer.echo(mod.run(district=district, crop=crop, year=year))


@app.command()
def nowcast(
    crop: str = typer.Option(..., help="Crop, e.g. wheat"),
    district: str = typer.Option(None, help="One district id (default: all)"),
    as_of: str = typer.Option(None, help="Date, e.g. 2026-12-01 (default: latest weather)"),
    year: int = typer.Option(None, help="Season year (default: the season under way)"),
    analogs: str = typer.Option("all", help="Fill the rest of the season from: all | enso"),
    top: int = typer.Option(10, help="Rows to print"),
) -> None:
    """This season's forecast from the weather so far plus past years' weather."""
    from krishicast.ml import nowcast as mod

    res = mod.run_live(crop, district=district, as_of=as_of, year=year, method=analogs)
    r0 = res.iloc[0]
    n_analogs = len(str(r0["analogs"]).split(","))
    typer.echo(
        f"{crop} {int(r0['year'])}: weather to {r0['as_of']} ({r0['season_observed']:.0%} of "
        f"season); rest of season from {n_analogs} past years ({analogs}); "
        f"Nino 3.4 now {r0['nino_state']:+.2f}; latest official yields: {r0['latest_yield_year']}"
    )
    cols = ["district_id", "trend_pred", "nowcast", "lower", "upper", "change_vs_trend_pct"]
    cols = [c for c in cols if c in res]
    typer.echo(res[cols].head(top).to_string(index=False, float_format=lambda v: f"{v:.2f}"))
    typer.echo(f"All {len(res)} districts: reports/nowcast_{crop}_{int(r0['year'])}.csv")


@app.command("nowcast-backtest")
def nowcast_backtest(
    test_years: int = typer.Option(8, help="How many of the latest years to test on"),
    compare: bool = typer.Option(False, help="Also try El Nino analogs (vs all past years)"),
    reuse: bool = typer.Option(False, help="Rewrite reports from the saved backtest (fast)"),
) -> None:
    """Replay past seasons: accuracy at 0-100% of the season observed."""
    from krishicast.ml import nowcast as mod

    summary = mod.run_backtest(n_test_years=test_years, compare=compare, reuse=reuse)
    cols = ["method", "fraction", "n", "rmse_t_ha", "skill_vs_trend", "var_explained"]
    typer.echo(summary[cols].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    typer.echo("Details: reports/nowcast.md")


@app.command()
def publish(
    crops: str = typer.Option(None, help="Comma-separated crops (default: all)"),
    as_of: str = typer.Option(None, help="Date (default: latest weather)"),
    analogs: str = typer.Option("all", help="Fill the rest of the season from: all | enso"),
) -> None:
    """Nowcast every crop and write forecasts + explanations to the database (for the API)."""
    from krishicast import publish as mod

    names = [c.strip() for c in crops.split(",")] if crops else None
    try:
        done = mod.run(crops=names, as_of=as_of, method=analogs)
    except mod.DatabaseUnavailableError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(1) from exc
    typer.echo(done.to_string(index=False))


@app.command("export-site")
def export_site(
    out: str = typer.Option("site-data/snapshot.tar.gz", help="Where to write the snapshot"),
) -> None:
    """Write every API response the website needs into one compressed snapshot."""
    from krishicast import site
    from krishicast.db.session import make_engine

    manifest = site.export_site(make_engine(), Path(out))
    typer.echo(
        f"Wrote {out}: {manifest['files']:,} responses, {manifest['bytes'] / 1e6:.1f} MB, "
        f"weather to {manifest['weather_to']}"
    )


@app.command()
def release(
    refresh: bool = typer.Option(True, help="Download recent weather first (--no-refresh: skip)"),
) -> None:
    """Refresh recent data, publish forecasts and export the website snapshot."""
    from krishicast import publish, site

    try:
        manifest = site.release(refresh=refresh)
    except publish.DatabaseUnavailableError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(1) from exc
    for line in manifest["skipped"]:
        typer.secho(f"Skipped (older data used): {line}", fg="yellow")
    for row in manifest["published"]:
        note = f"  {row['note']}" if row.get("note") else ""
        typer.echo(f"  {row['crop']:<10} {row.get('districts', 0):>4} districts{note}")
    typer.echo(
        f"Snapshot: {manifest['files']:,} responses, {manifest['bytes'] / 1e6:.1f} MB, "
        f"weather to {manifest['weather_to']}.\n"
        "To update the website:\n"
        "  git add site-data\n"
        '  git commit -m "Forecasts with weather to '
        f'{manifest["weather_to"]}"\n'
        "  git push"
    )


@app.command()
def openapi(
    out: str = typer.Option("frontend/openapi.json", help="Where to write the schema"),
) -> None:
    """Write the API's OpenAPI schema (the frontend generates its types from it)."""
    import json

    from sqlalchemy import create_engine

    from krishicast.api.app import create_app

    schema = create_app(create_engine("sqlite://")).openapi()
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(schema, indent=2) + "\n")
    typer.echo(f"Wrote {path} ({len(schema['paths'])} endpoints)")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Address to listen on"),
    port: int = typer.Option(8000, help="Port"),
    reload: bool = typer.Option(False, help="Restart on code changes (development)"),
) -> None:
    """Run the API (docs at http://127.0.0.1:8000/docs)."""
    import uvicorn

    uvicorn.run("krishicast.api.app:app", host=host, port=port, reload=reload)


@app.command("load-db")
def load_db() -> None:
    """Upsert every processed table into the database (run `alembic upgrade head` first)."""
    from krishicast.db.load import load_all
    from krishicast.db.session import make_engine

    counts = load_all(make_engine())
    for name, n in counts.items():
        typer.echo(f"{name:18s} {n:>10,d} rows")


if __name__ == "__main__":
    app()
