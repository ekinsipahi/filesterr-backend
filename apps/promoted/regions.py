"""
apps/promoted/regions.py — kampanya geo hedefleme için BÖLGE ön-ayarları (Linksterr gateway/regions.py ile aynı; birlikte güncelle).

PromotedCampaign.countries alanı ISO2 kodları (US, TR) ve bölge adlarını
(EUROPE, ASIA, CHINA, MENA …) virgülle karışık alır; "-XX" hariç tutar:
    "EUROPE,-RU"        → Rusya hariç Avrupa
    "ASIA,TR,US"        → Asya + Türkiye + ABD
    "CHINA"             → CN, HK, MO
    "SPANISH"           → 21 Spanish-speaking countries/territories
    "RUSSIAN"           → 12 Russian-speaking countries (RU, UA, BY, Central Asia, Caucasus, MD)
    "-SPANISH"          → all other geos (use matches_country for exclusions)
Boş = tüm dünya. Listeler düzenlenebilir veri; bölge adları büyük/küçük duyarsız.
TR hem EUROPE hem ASIA'da (kıtalararası).
"""

_EU27 = "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE"
_NORDICS = "DK FI IS NO SE"
_DACH = "DE AT CH"
_BENELUX = "BE NL LU"
_BALKANS = "AL BA BG HR GR XK ME MK RO RS SI"
_EUROPE_EXTRA = "GB IS NO CH LI UA MD BY RU AD MC SM VA GI FO TR AL BA XK ME MK RS"
_EAST_ASIA = "CN JP KR KP TW HK MO MN"
_SOUTH_ASIA = "IN PK BD LK NP BT MV AF"
_SOUTHEAST_ASIA = "TH VN MY SG ID PH KH LA MM BN TL"
_CENTRAL_ASIA = "KZ KG TJ TM UZ"
_MIDDLE_EAST = "SA AE QA KW BH OM YE IQ IR IL JO LB SY PS"
_GCC = "SA AE QA KW BH OM"
_NORTH_AFRICA = "EG LY TN DZ MA SD"
_ARAB = "DZ BH KM DJ EG IQ JO KW LB LY MR MA OM PS QA SA SO SD SY TN AE YE"
_AFRICA = ("DZ AO BJ BW BF BI CM CV CF TD KM CD CG CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY "
           "MG MW ML MR MU MA MZ NA NE NG RW ST SN SC SL SO ZA SS SD TZ TG TN UG ZM ZW")
_NORTH_AMERICA = "US CA MX"
_CENTRAL_AMERICA = "GT BZ HN SV NI CR PA"
_CARIBBEAN = "CU DO HT JM PR TT BS BB"
_SOUTH_AMERICA = "AR BO BR CL CO EC GY PY PE SR UY VE"
_OCEANIA = "AU NZ PG FJ WS TO VU SB NC PF"
_CIS = "AM AZ BY KZ KG MD RU TJ UZ"
_TIER1 = "US CA GB AU NZ DE FR NL SE NO DK FI CH AT BE IE"
# Spain, Equatorial Guinea and the Spanish-speaking Americas including Puerto Rico.
# This is a country-level targeting preset, not a browser-language classifier.
_SPANISH = "AR BO CL CO CR CU DO EC SV ES GQ GT HN MX NI PA PY PE PR UY VE"
# owner 2026-12-05 ("rusça konuşan ülkeler, ukraynaca konuşanlar, Kazaklar falan onlar da Rusça konuşuyor, Azerbaycan
# falan"): Russia, Ukraine, Belarus and the former-Soviet states where Russian is widely spoken.
_RUSSIAN = "RU UA BY KZ KG UZ TJ TM AZ AM GE MD"


def _s(*parts: str) -> frozenset:
    return frozenset(c for p in parts for c in p.split())


REGIONS: dict[str, frozenset] = {
    "EU": _s(_EU27),
    "EUROPE": _s(_EU27, _EUROPE_EXTRA),
    "NORDICS": _s(_NORDICS),
    "DACH": _s(_DACH),
    "BENELUX": _s(_BENELUX),
    "BALKANS": _s(_BALKANS),
    "CIS": _s(_CIS),
    "ASIA": _s(_EAST_ASIA, _SOUTH_ASIA, _SOUTHEAST_ASIA, _CENTRAL_ASIA, _MIDDLE_EAST, "GE AM AZ TR"),
    "EAST_ASIA": _s(_EAST_ASIA),
    "SOUTH_ASIA": _s(_SOUTH_ASIA),
    "SOUTHEAST_ASIA": _s(_SOUTHEAST_ASIA),
    "CENTRAL_ASIA": _s(_CENTRAL_ASIA),
    "CHINA": _s("CN HK MO"),
    "MIDDLE_EAST": _s(_MIDDLE_EAST),
    "GCC": _s(_GCC),
    "MENA": _s(_MIDDLE_EAST, _NORTH_AFRICA),
    "ARAB": _s(_ARAB),
    "AFRICA": _s(_AFRICA),
    "NORTH_AMERICA": _s(_NORTH_AMERICA),
    "LATAM": _s("MX", _CENTRAL_AMERICA, _CARIBBEAN, _SOUTH_AMERICA),
    "SOUTH_AMERICA": _s(_SOUTH_AMERICA),
    "OCEANIA": _s(_OCEANIA),
    "TIER1": _s(_TIER1),
    "SPANISH": _s(_SPANISH),
    "RUSSIAN": _s(_RUSSIAN),
}
# Countries shown first on a region's card (flags), instead of alphabetical order.
REGION_LEAD = {"RUSSIAN": ("RU", "UA", "KZ")}

REGION_NAMES = ", ".join(sorted(REGIONS))


def country_filters(spec: str) -> tuple[set, set]:
    """Parse explicit included/excluded geos without enumerating the world."""
    include: set = set()
    exclude: set = set()
    for raw in (spec or "").split(","):
        tok = raw.strip().upper()
        if not tok:
            continue
        neg = tok.startswith("-")
        tok = tok.lstrip("-").replace(" ", "_")
        if tok in REGIONS:
            codes = set(REGIONS[tok])
        elif len(tok) == 2 and tok.isalpha():
            codes = {tok}
        else:
            continue
        (exclude if neg else include).update(codes)
    return include, exclude


def expand_countries(spec: str) -> set:
    """Explicit includes after exclusions; use matches_country for exclude-only specs."""
    include, exclude = country_filters(spec)
    return include - exclude


def matches_country(spec: str, country: str) -> bool:
    include, exclude = country_filters(spec)
    country = (country or '').strip().upper()
    return country not in exclude and (not include or country in include)
