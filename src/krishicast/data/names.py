"""Normalising Indian state and district names so different sources can be joined.

Government crop files, boundary files and older datasets spell the same place
differently ("Ahmadnagar" / "Ahmednagar", "Orissa" / "Odisha", trailing spaces,
"Dist." suffixes). Everything is normalised to an upper-case, punctuation-free
form before matching.
"""

from __future__ import annotations

import re
import unicodedata

# Old or alternative state names -> the name used in the boundary file.
STATE_ALIASES: dict[str, str] = {
    "ORISSA": "ODISHA",
    "UTTARANCHAL": "UTTARAKHAND",
    "PONDICHERRY": "PUDUCHERRY",
    "NCT OF DELHI": "DELHI",
    "THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU": "DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "DADRA AND NAGAR HAVELI": "DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "DAMAN AND DIU": "DADRA AND NAGAR HAVELI AND DAMAN AND DIU",
    "ANDAMAN AND NICOBAR": "ANDAMAN AND NICOBAR ISLANDS",
    "JAMMU KASHMIR": "JAMMU AND KASHMIR",
}

# Spelling variants inside district names that are worth fixing before fuzzy matching.
_DISTRICT_TOKEN_FIXES: dict[str, str] = {
    "AHMADNAGAR": "AHMEDNAGAR",
    "AHMADABAD": "AHMEDABAD",
    "BANGALORE": "BENGALURU",
    "GULBARGA": "KALABURAGI",
    "BELGAUM": "BELAGAVI",
    "BELLARY": "BALLARI",
    "BIJAPUR": "VIJAYAPURA",
    "SHIMOGA": "SHIVAMOGGA",
    "TUMKUR": "TUMAKURU",
    "MYSORE": "MYSURU",
    "CHIKMAGALUR": "CHIKKAMAGALURU",
    "GURGAON": "GURUGRAM",
    "ALLAHABAD": "PRAYAGRAJ",
    "FAIZABAD": "AYODHYA",
    "HOSHANGABAD": "NARMADAPURAM",
    "BALESHWAR": "BALASORE",
    "DHOLPUR": "DHAULPUR",
    "CHITTORGARH": "CHITTAURGARH",
    "JALORE": "JALOR",
    "JHUNJHUNU": "JHUNJHUNUN",
    # Spellings in the DES crop data vs the boundary file
    "SIVASAGAR": "SIBSAGAR",
    "BUDGAM": "BADGAM",
    "POONCH": "PUNCH",
    "RAJOURI": "RAJAURI",
    "REASI": "RIASI",
    "SHOPIAN": "SHUPIYAN",
    "DARJEELING": "DARJILING",
    "HOOGHLY": "HUGLI",
    "HOWRAH": "HAORA",
    "AHILYANAGAR": "AHMEDNAGAR",  # renamed 2024
    "RAIGAD": "RAIGARH",
    "NUAPADA": "NUAPARHA",
    "RAYAGADA": "RAYAGARHA",
    "SONEPUR": "SUBARNAPUR",
    "NARSIMHAPUR": "NARSINGHPUR",
    "FEROZEPUR": "FIROZPUR",
    "KANCHEEPURAM": "KANCHIPURAM",
    "KABEERDHAM": "KABIRDHAM",
    "WANAPARTHY": "WANPARTI",
    "SIAHA": "SAIHA",
    "SRIBHUMI": "KARIMGANJ",  # renamed 2024
    "MALERKOTLA": "MALER KOTLA",
}

# Multi-word variants, applied to the upper-cased name before tokenising.
_PHRASE_FIXES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bTWENTY[\s-]*FOUR\b"), "24"),
    (re.compile(r"\b24\s*PAR[AG]+ANAS\b"), "24 PARGANAS"),
    (re.compile(r"\bPARAGANAS\b"), "PARGANAS"),
    (re.compile(r"\bLEH\s*\(?LADAKH\)?"), "LEH"),
    (re.compile(r"\bANANTAPUR\b"), "ANANTHAPURAMU"),
    (re.compile(r"\bCOOCH\s+BEHAR\b"), "KOCH BIHAR"),
    (re.compile(r"\bY\.?\s*S\.?\s*R\.?(?=\s)"), "YSR"),
    (re.compile(r"\bS\.?\s*A\.?\s*S\.?\s*NAGAR\b"), "SAS NAGAR"),
    (re.compile(r"\bKUMURAM\s+BHEEM(\s+ASIFABAD)?\b"), "KOMARRAM BHEEM"),
    # Undivided Kamrup in older data: almost all of its farmland is in Kamrup Rural.
    (re.compile(r"^\s*KAMRUP\s*$"), "KAMRUP RURAL"),
]

# The boundary file stores long vowels with stand-in symbols (e.g. "MURSHID>B>D"
# for Murshidabad, "Mys#ru" for Mysuru). Map them back to plain letters.
SYMBOL_VOWELS = str.maketrans({">": "A", "|": "I", "#": "U", "@": "U", "\\": "I"})

_SUFFIXES = re.compile(r"\b(DISTRICT|DIST|DT)\b\.?")
_NON_ALNUM = re.compile(r"[^A-Z0-9 ]+")
_SPACES = re.compile(r"\s+")


def _ascii_upper(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return text.upper().replace("&", " AND ")


def normalise_state(name: str | None) -> str:
    if name is None:
        return ""
    text = _NON_ALNUM.sub(" ", _ascii_upper(name))
    text = _SPACES.sub(" ", text).strip()
    return STATE_ALIASES.get(text, text)


def normalise_district(name: str | None) -> str:
    if name is None:
        return ""
    text = _ascii_upper(fix_symbol_vowels(name))
    for pattern, replacement in _PHRASE_FIXES:
        text = pattern.sub(replacement, text)
    text = _SUFFIXES.sub(" ", text)
    text = _NON_ALNUM.sub(" ", text)
    tokens = [_DISTRICT_TOKEN_FIXES.get(tok, tok) for tok in text.split()]
    return " ".join(tokens)


def fix_symbol_vowels(name: str) -> str:
    return str(name).translate(SYMBOL_VOWELS)


def name_variants(name: str) -> list[str]:
    """Normalised spellings a district may go by.

    "Kawardha (Kabirdham)" -> ["KAWARDHA KABIRDHAM", "KAWARDHA", "KABIRDHAM"], so a
    crop file using either the old or the new name still matches.
    """
    text = fix_symbol_vowels(name)
    variants = [normalise_district(text)]
    match = re.match(r"^(.*?)\((.*)\)\s*$", text)
    # "Bengaluru (Rural)": the bracket is a qualifier, not another name, and
    # "Bengaluru" alone would be ambiguous between Rural and Urban.
    if match and match.group(2).strip().upper() not in ("RURAL", "URBAN", "GRAMIN", "CITY"):
        variants.append(normalise_district(match.group(1).strip()))
        variants.append(normalise_district(match.group(2).strip()))
    # "Balrampur-Ramanujganj", "Balodabazar-Bhatapara": also try the first part.
    if re.search(r"\w-\w", text) and not match:
        variants.append(normalise_district(text.split("-")[0]))
    return [v for i, v in enumerate(variants) if v and v not in variants[:i]]


def slugify(text: str) -> str:
    return "-".join(_NON_ALNUM.sub(" ", _ascii_upper(text)).lower().split())


def district_id(state: str, district: str) -> str:
    """Stable, readable id for a district, e.g. ``maharashtra--pune``."""
    return f"{slugify(normalise_state(state))}--{slugify(normalise_district(district))}"
