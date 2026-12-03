"""Shared paths, configuration and small helpers for the RIFFLE pipeline."""
import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))


def path(key):
    """A configured path, with the RIFFLE_<KEY> environment override."""
    v = os.environ.get("RIFFLE_" + key.upper(), CFG[key])
    p = Path(v)
    return p if p.is_absolute() else (ROOT / p).resolve()


# The three output roots can be moved with environment variables, to build a trial copy next to the real one
# (used to test the NWM path with a few reaches before the full extraction is in).
DATA = Path(os.environ.get("RIFFLE_DATA_DIR", ROOT / "data"))
RAW = DATA / "raw"
INTERIM = DATA / "interim"
FLOWS = DATA / "flows"
CATALOGUE = Path(os.environ.get("RIFFLE_CATALOGUE_DIR", ROOT / "catalogue"))
SITE_DATA = Path(os.environ.get("RIFFLE_SITE_DATA_DIR", ROOT / "assets" / "data"))
REFERENCE = ROOT / "engine" / "reference"          # small tracked tables the pipeline reads (lake and reservoir crosswalk)
for _d in (RAW, INTERIM, FLOWS, CATALOGUE, SITE_DATA, SITE_DATA / "basin", SITE_DATA / "gage"):
    _d.mkdir(parents=True, exist_ok=True)

CATEGORIES = ["agriculture", "business_industry", "energy", "fire", "plants_wildlife",
              "relief_response_restrictions", "society_public_health",
              "tourism_recreation", "water_supply_quality"]
SECTOR_LABEL = {"agriculture": "Agriculture", "business_industry": "Business and industry", "energy": "Energy",
                "fire": "Fire", "plants_wildlife": "Plants and wildlife",
                "relief_response_restrictions": "Relief, response and restrictions",
                "society_public_health": "Society and public health",
                "tourism_recreation": "Tourism and recreation",
                "water_supply_quality": "Water supply and quality"}
SECTOR_CODE = {"agriculture": "AG", "business_industry": "BI", "energy": "EN", "fire": "FI", "plants_wildlife": "PW",
               "relief_response_restrictions": "RR", "society_public_health": "SH", "tourism_recreation": "TR",
               "water_supply_quality": "WS"}
# impact classes of lowflow_filter.py, in the order the interface lists them
CLASS_LABEL = {"streamflow_terms": "Streamflow stated", "river_low": "River low", "dry_streams": "Dry stream",
               "navigation": "Navigation", "hydropower": "Hydropower", "instream_ecology": "Fish and habitat",
               "river_recreation": "River recreation", "water_rights_diversions": "Water rights and diversions",
               "water_supply_surface": "Surface water supply", "lake_reservoir_levels": "Lake and reservoir levels",
               "groundwater_springs": "Groundwater and springs"}
CLASS_CODE = {"streamflow_terms": "SF", "river_low": "RL", "dry_streams": "DS", "navigation": "NV", "hydropower": "HP",
              "instream_ecology": "EC", "river_recreation": "RC", "water_rights_diversions": "WR",
              "water_supply_surface": "SS", "lake_reservoir_levels": "LR", "groundwater_springs": "GW"}

STATE_FIPS = {"01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE", "11": "DC",
              "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA", "20": "KS", "21": "KY",
              "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT",
              "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND", "39": "OH",
              "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT",
              "50": "VT", "51": "VA", "53": "WA", "54": "WV", "55": "WI", "56": "WY", "72": "PR"}
CONUS_FIPS = sorted(k for k in STATE_FIPS if k not in ("02", "15", "72"))


def log(*a):
    print(*a, flush=True)
    sys.stdout.flush()


# ---------------------------------------------------------------- stream names
_ABBR = [
    (r"\bN\.? ?F(?:OR)?K\b", "NORTH FORK"), (r"\bS\.? ?F(?:OR)?K\b", "SOUTH FORK"), (r"\bE\.? ?F(?:OR)?K\b", "EAST FORK"),
    (r"\bW\.? ?F(?:OR)?K\b", "WEST FORK"), (r"\bM\.? ?F(?:OR)?K\b", "MIDDLE FORK"),
    (r"\bNF\b", "NORTH FORK"), (r"\bSF\b", "SOUTH FORK"), (r"\bEF\b", "EAST FORK"), (r"\bWF\b", "WEST FORK"), (r"\bMF\b", "MIDDLE FORK"),
    (r"\bN\.? ?BR\b", "NORTH BRANCH"), (r"\bS\.? ?BR\b", "SOUTH BRANCH"), (r"\bE\.? ?BR\b", "EAST BRANCH"), (r"\bW\.? ?BR\b", "WEST BRANCH"),
    (r"\bRV\b|\bRIV\b|\bR\b", "RIVER"), (r"\bCR\b|\bCK\b|\bCRK\b|\bC\b", "CREEK"), (r"\bFK\b", "FORK"), (r"\bBR\b", "BRANCH"),
    (r"\bBK\b", "BROOK"), (r"\bLK\b", "LAKE"), (r"\bRES\b", "RESERVOIR"), (r"\bCN\b|\bCYN\b", "CANYON"), (r"\bMT\b", "MOUNT"),
    (r"\bFT\b", "FORT"), (r"\bST\b", "SAINT"), (r"\bTRIB\b", "TRIBUTARY"), (r"\bBYU\b", "BAYOU"), (r"\bSPGS\b", "SPRINGS"),
    (r"\bSPG\b", "SPRING"), (r"\bSL\b", "SLOUGH"), (r"\bDR\b", "DRAIN"), (r"\bLTL\b|\bL\b", "LITTLE"),
    (r"\bN\b", "NORTH"), (r"\bS\b", "SOUTH"), (r"\bE\b", "EAST"), (r"\bW\b", "WEST"), (r"\bM\b", "MIDDLE"),
]
_ABBR = [(re.compile(p), r) for p, r in _ABBR]
_SPLIT = re.compile(r"\s(?:AT|NEAR|NR|ABOVE|ABV|AB|BELOW|BLW|BL|BLO|BEL|IN|ON|AND|BETWEEN|BTWN|UPSTREAM|DOWNSTREAM|FROM|OFF|@|US|DS|A|BY|UNDER|AFTER|OUTLET|INLET)\s")
_KIND = r"(?:RIVER|CREEK|FORK|BRANCH|BROOK|BAYOU|RUN|KILL|WASH|ARROYO|SLOUGH|CANAL|DITCH|LAKE|RESERVOIR|SPRINGS?|DRAIN|STREAM|RIO)"


def stream_name(station_name):
    """The stream a USGS station name refers to, upper case with abbreviations expanded.
    'N Fk Guadalupe Rv nr Hunt, TX' -> 'NORTH FORK GUADALUPE RIVER'."""
    s = re.sub(r"[\.,]", " ", str(station_name).upper())
    s = re.sub(r"\s+", " ", s).strip()
    s = _SPLIT.split(" " + s + " ", maxsplit=1)[0].strip()
    for rx, rep in _ABBR:
        s = rx.sub(rep, s)
    s = re.sub(r"\s+", " ", s).strip()
    if s.startswith("RIO ") and s.endswith(" RIVER"):
        s = s[:-6]
    return s


def expand_name(station_name):
    """The whole station name, upper case with abbreviations expanded (used to find lake and dam names in it)."""
    s = re.sub(r"[\.,']", " ", str(station_name).upper())
    s = re.sub(r"\s+", " ", s).strip()
    for rx, rep in _ABBR:
        s = rx.sub(rep, s)
    return re.sub(r"\s+", " ", s).strip()


def name_key(name):
    """Comparison key of a water body name: upper case, punctuation and 'the' removed, RIO GRANDE RIVER folded."""
    s = re.sub(r"[\.,']", "", str(name).upper())
    s = re.sub(r"\bTHE\b", " ", s)
    s = re.sub(r"\bST\b", "SAINT", s)
    s = re.sub(r"\bMT\b", "MOUNT", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s.startswith("RIO ") and s.endswith(" RIVER"):
        s = s[:-6]
    return s


def is_stream_name(name):
    return bool(re.search(r"\b" + _KIND + r"\b", str(name).upper()))


def is_lake_name(name):
    return bool(re.search(r"\b(?:LAKE|RESERVOIR)\b", str(name).upper()))


def lake_core(name):
    """A lake, reservoir or dam name without its kind word, so that Lake Lavon, Lavon Lake and Lavon Dam compare
    equal: 'Lake Sidney Lanier' -> 'SIDNEY LANIER'."""
    return " ".join(w for w in name_key(name).split() if w not in ("LAKE", "RESERVOIR", "DAM"))


_NOT_A_GIVEN_NAME = {"BIG", "LITTLE", "UPPER", "LOWER", "MIDDLE", "NORTH", "SOUTH", "EAST", "WEST", "NEW", "OLD", "GREAT",
                     "LEFT", "RIGHT", "FIRST", "SECOND", "THIRD", "NUMBER", "NO"}


def same_lake(a, b):
    """Two lake_core names are one water body: equal, or one is the other with given names in front of it
    (LANIER and SIDNEY LANIER, THURMOND and J STROM THURMOND), but not BEAR and LITTLE BEAR."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) < len(b) else (b, a)
    if len(short) < 4 or not long.endswith(" " + short):
        return False
    return not (set(long[:-len(short)].split()) & _NOT_A_GIVEN_NAME)
