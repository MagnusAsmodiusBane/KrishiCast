"""Match district names from crop files to the boundary file's district ids.

Order of rules (first match wins):

1. a manual override from ``config/district_overrides.csv``
2. exact match on the normalised name within the same state
3. fuzzy match within the same state (rapidfuzz, score >= threshold)
4. exact or fuzzy match within a state carved out of the source state later
   (for example a 2005 "Andhra Pradesh" row for a district now in Telangana)

Everything left over is written to ``data/interim/unmatched_districts.csv`` so
it can be fixed by adding an override. Unmatched rows are reported, never
silently dropped.
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz, process

from krishicast.config import CONFIG_DIR
from krishicast.data.names import name_variants, normalise_district, normalise_state

log = logging.getLogger(__name__)

FUZZY_THRESHOLD = 88

# States that later gave districts to new states (old name -> successor states).
STATE_SUCCESSORS: dict[str, tuple[str, ...]] = {
    "ANDHRA PRADESH": ("TELANGANA",),
    "TELANGANA": ("ANDHRA PRADESH",),
    "BIHAR": ("JHARKHAND",),
    "MADHYA PRADESH": ("CHHATTISGARH",),
    "UTTAR PRADESH": ("UTTARAKHAND",),
    "JAMMU AND KASHMIR": ("LADAKH",),
}


def load_overrides(path: Path | None = None) -> dict[tuple[str, str], str]:
    path = path or CONFIG_DIR / "district_overrides.csv"
    if not path.exists():
        return {}
    lines = [ln for ln in path.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    overrides = {}
    for row in csv.DictReader(lines):
        key = (normalise_state(row["source_state"]), normalise_district(row["source_district"]))
        overrides[key] = row["district_id"].strip()
    return overrides


def match_districts(
    source: pd.DataFrame,
    districts: pd.DataFrame,
    overrides: dict[tuple[str, str], str] | None = None,
    threshold: int = FUZZY_THRESHOLD,
) -> pd.DataFrame:
    """Map each unique (state, district) in ``source`` to a ``district_id``.

    Returns columns: state, district, district_id, method, score.
    ``district_id`` is None for unmatched rows.
    """
    overrides = load_overrides() if overrides is None else overrides
    by_state: dict[str, dict[str, str]] = {}
    for row in districts.itertuples():
        names = by_state.setdefault(row.state, {})
        for variant in [row.district, *name_variants(row.name)]:
            names.setdefault(variant, row.district_id)
            # "BALODA BAZAR" and "BALODABAZAR" should be the same name.
            names.setdefault(variant.replace(" ", ""), row.district_id)
    known_ids = set(districts["district_id"])

    pairs = source[["state", "district"]].drop_duplicates()
    out = []
    for state_raw, district_raw in pairs.itertuples(index=False):
        state, district = normalise_state(state_raw), normalise_district(district_raw)
        tries = [district, *name_variants(district_raw)]
        tries += [t.replace(" ", "") for t in tries]
        did, method, score = _match_one(state, district, tries, by_state, overrides, threshold)
        if did is not None and did not in known_ids:
            log.warning("Override points to unknown district_id %r; ignoring", did)
            did, method, score = None, "unmatched", 0.0
        out.append(
            {
                "state": state_raw,
                "district": district_raw,
                "district_id": did,
                "method": method,
                "score": score,
            }
        )
    result = pd.DataFrame(out)
    counts = result["method"].value_counts().to_dict()
    log.info("District matching: %s", counts)
    return result


def _match_one(state, district, tries, by_state, overrides, threshold):
    """``tries`` holds the normalised name plus its variants ("Kaimur (Bhabua)" ->
    KAIMUR BHABUA, KAIMUR, BHABUA, and space-free forms)."""
    if (state, district) in overrides:
        return overrides[(state, district)], "override", 100.0

    for candidate_state, method in [(state, "exact")] + [
        (s, "successor") for s in STATE_SUCCESSORS.get(state, ())
    ]:
        names = by_state.get(candidate_state, {})
        for name in tries:
            if name in names:
                return names[name], method, 100.0

    for candidate_state, method in [(state, "fuzzy")] + [
        (s, "successor_fuzzy") for s in STATE_SUCCESSORS.get(state, ())
    ]:
        names = by_state.get(candidate_state, {})
        if not names:
            continue
        best = process.extractOne(district, list(names), scorer=fuzz.token_sort_ratio)
        if best and best[1] >= threshold:
            return names[best[0]], method, float(best[1])

    return None, "unmatched", 0.0
