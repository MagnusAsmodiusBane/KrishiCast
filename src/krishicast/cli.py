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
def weather(force: bool = typer.Option(False, help="Re-download cached districts")) -> None:
    """Download daily weather history from NASA POWER."""
    from krishicast.data import weather_power as mod

    table = mod.run(force=force)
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
) -> None:
    """Build the model feature table (data/processed/features.parquet)."""
    from krishicast.ml import features as mod

    table = mod.run(drop_suspect=drop_suspect, rain=rain)
    typer.echo(f"{len(table):,} rows x {table.shape[1]} columns saved.")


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
