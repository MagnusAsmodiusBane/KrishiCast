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
