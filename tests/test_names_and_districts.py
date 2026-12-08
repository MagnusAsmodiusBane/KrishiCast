from krishicast.data.names import (
    district_id,
    name_variants,
    normalise_district,
    normalise_state,
)
from krishicast.data.validate import validate_districts


def test_state_aliases():
    assert normalise_state("Orissa") == "ODISHA"
    assert normalise_state(" Uttaranchal ") == "UTTARAKHAND"
    assert normalise_state("DADRA & NAGAR HAVELI & DAMAN & DIU") == (
        "DADRA AND NAGAR HAVELI AND DAMAN AND DIU"
    )


def test_district_normalisation_handles_spelling_and_suffixes():
    assert normalise_district("Ahmadnagar") == "AHMEDNAGAR"
    assert normalise_district("Pune Dist.") == "PUNE"
    assert normalise_district("  24 Parganas (North) ") == "24 PARGANAS NORTH"


def test_symbol_vowels_and_phrase_fixes():
    # The boundary file writes long vowels as symbols.
    assert normalise_district("MURSHID>B>D") == "MURSHIDABAD"
    assert normalise_district("Mys#ru") == "MYSURU"
    assert normalise_district("North Twenty-Four Parganas") == "NORTH 24 PARGANAS"
    assert normalise_district("24 PARAGANAS NORTH") == "24 PARGANAS NORTH"


def test_name_variants_split_bracketed_names():
    assert name_variants("Kawardha (Kabirdham)") == ["KAWARDHA KABIRDHAM", "KAWARDHA", "KABIRDHAM"]
    # A qualifier in brackets is not a separate name.
    assert name_variants("Bengal#ru (Rural)") == ["BENGALURU RURAL"]


def test_district_id_is_stable_across_spellings():
    assert district_id("Maharashtra", "Ahmadnagar") == district_id("MAHARASHTRA", "AHMEDNAGAR")
    assert district_id("Maharashtra", "Pune") == "maharashtra--pune"


def test_build_districts_drops_unnamed_and_merges_pieces(districts):
    assert set(districts["district_id"]) == {
        "maharashtra--pune",
        "maharashtra--ahmednagar",
        "telangana--warangal",
        "punjab--ludhiana",
    }
    pune = districts.set_index("district_id").loc["maharashtra--pune"]
    # Two squares (0.5 deg and 0.2 deg) were merged into one district.
    assert pune["area_km2"] > 3000
    validate_districts(districts)


def test_representative_point_is_inside_district(districts):
    pune = districts.set_index("district_id").loc["maharashtra--pune"]
    assert 73.5 <= pune["lon"] <= 74.2 and 18.3 <= pune["lat"] <= 18.8


def test_des_spellings_normalise_to_boundary_spellings():
    pairs = {
        "Y.S.R. Kadapa": "YSR KADAPA",
        "Cooch Behar": "KOCH BIHAR",
        "S.A.S Nagar": "SAS NAGAR",
        "Kumuram Bheem Asifabad": "KOMARRAM BHEEM",
        "Hooghly": "HUGLI",
        "Ahilyanagar": "AHMEDNAGAR",
        "Kamrup": "KAMRUP RURAL",
    }
    for des, boundary in pairs.items():
        assert normalise_district(des) == boundary, des


def test_hyphenated_and_bracketed_source_names_have_short_variants():
    assert "BALRAMPUR" in name_variants("Balrampur-Ramanujganj")
    assert "KHANDWA" in name_variants("Khandwa (East Nimar)")


def test_truncated_karnataka_names_are_repaired_by_location():
    from shapely.geometry import box

    from krishicast.data.districts import repair_truncated_name

    hassan = box(75.8, 12.7, 76.4, 13.3)  # contains Hassan's headquarters
    haveri = box(75.1, 14.5, 75.7, 15.1)  # contains Haveri's headquarters
    assert repair_truncated_name("KARNATAKA", "H", hassan) == "Hassan"
    assert repair_truncated_name("KARNATAKA", "H", haveri) == "Haveri"
    assert repair_truncated_name("KARNATAKA", "Belag", box(74.2, 15.5, 74.8, 16.1)) == "Belagavi"
    # Complete names, and other states, are left alone.
    assert repair_truncated_name("KARNATAKA", "Mysuru", hassan) == "Mysuru"
    assert repair_truncated_name("KERALA", "H", hassan) == "H"
