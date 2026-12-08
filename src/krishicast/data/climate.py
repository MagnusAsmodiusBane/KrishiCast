"""Large-scale climate drivers: El Nino (Nino 3.4) and the Indian Ocean Dipole.

* Nino 3.4: NOAA CPC's *relative* Nino 3.4 anomaly (the basis of the Relative
  Oceanic Nino Index CPC now uses to classify El Nino), monthly since 1981.
* IOD: NOAA CPC's monthly Dipole Mode Index (DMI), since 1950.

Both are single global numbers per month, so they are tiny downloads. The
output table is long-format: (index_name, year, month, value).
"""

from __future__ import annotations

import io
import logging
import re

import lxml.html
import pandas as pd

from krishicast.config import get_settings
from krishicast.data import http

log = logging.getLogger(__name__)

NINO34_URL = "https://www.cpc.ncep.noaa.gov/data/indices/rel_mthsst9120.txt"
DMI_URL = (
    "https://www.cpc.ncep.noaa.gov/products/international/ocean_monitoring/IODMI/DMI_month.html"
)


def parse_nino34(text: str) -> pd.DataFrame:
    """Parse CPC's whitespace table: ``YEAR MON rNINO1+2 rNINO3 rNINO4 rNINO3.4``."""
    df = pd.read_csv(io.StringIO(text), sep=r"\s+")
    year_col = next(c for c in df.columns if c.upper() in ("YEAR", "YR"))
    month_col = next(c for c in df.columns if c.upper() in ("MON", "MONTH"))
    value_col = next((c for c in df.columns if "3.4" in c), df.columns[-1])
    out = pd.DataFrame(
        {
            "index_name": "nino34",
            "year": df[year_col].astype(int),
            "month": df[month_col].astype(int),
            "value": pd.to_numeric(df[value_col], errors="coerce"),
        }
    )
    return out.dropna(subset=["value"]).reset_index(drop=True)


def parse_dmi_html(html: str) -> pd.DataFrame:
    """Parse CPC's DMI page into monthly values.

    The page is laid out for reading, not for machines: the "Year Jan ... Dec"
    header repeats every decade, the current year's row simply stops after the
    latest month, and values past the +/-0.4 threshold are wrapped in bold tags.
    So instead of relying on one tidy table, every table row (and every plain
    text line) is scanned for "<year> <up to 12 numbers>".
    """
    rows: dict[int, list[float]] = {}
    for tokens in _candidate_rows(html):
        if not tokens or not re.fullmatch(r"(19|20)\d{2}", tokens[0]):
            continue
        values = []
        for tok in tokens[1:13]:
            try:
                values.append(float(tok))
            except ValueError:
                break
        year = int(tokens[0])
        if values and len(values) > len(rows.get(year, [])):
            rows[year] = values
    if not rows:
        raise ValueError("Found no '<year> <monthly values>' rows on the DMI page")
    records = [
        {"index_name": "dmi", "year": year, "month": m + 1, "value": v}
        for year, values in sorted(rows.items())
        for m, v in enumerate(values)
    ]
    return pd.DataFrame(records)


def _candidate_rows(html: str):
    """Yield token lists from table rows and from plain-text lines of the page."""
    doc = lxml.html.fromstring(html)
    for tr in doc.iter("tr"):
        cells = [" ".join(td.text_content().split()) for td in tr if td.tag in ("td", "th")]
        yield [c for c in cells if c]
    for line in doc.text_content().splitlines():
        yield line.replace("*", " ").split()


def run() -> pd.DataFrame:
    from krishicast.data.validate import validate_climate

    settings = get_settings()
    settings.ensure_dirs()
    with http.make_client() as client:
        nino_text = http.get(client, NINO34_URL).text
        dmi_html = http.get(client, DMI_URL).text
    (settings.raw_dir / "nino34.txt").write_text(nino_text)
    (settings.raw_dir / "dmi.html").write_text(dmi_html)

    table = pd.concat([parse_nino34(nino_text), parse_dmi_html(dmi_html)], ignore_index=True)
    validate_climate(table)
    table.to_parquet(settings.processed_dir / "climate_index.parquet", index=False)
    latest = table.sort_values(["year", "month"]).groupby("index_name").tail(1)
    for row in latest.itertuples():
        log.info("Latest %s: %d-%02d = %+.2f", row.index_name, row.year, row.month, row.value)
    return table
