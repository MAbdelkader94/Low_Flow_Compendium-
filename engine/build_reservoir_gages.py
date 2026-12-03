"""The lake and reservoir crosswalk: which gage of the basin set records a named lake or reservoir.

A report about Lake Lanier cannot be linked through the station name: the lake is recorded at "Chattahoochee River
at Buford Dam". This script writes the table that step 4 reads to make that link,

    engine/reference/reservoir_gages.csv      one row per water body and gage

from two open inventories:

  NHD  National Hydrography Dataset, waterbody layer (U.S. Geological Survey, The National Map): name, GNIS
       identifier and outline of every named lake, pond and reservoir of at least reservoir.nhd_min_km2
  NID  National Inventory of Dams (U.S. Army Corps of Engineers): name of the dam, other names (often the
       reservoir), river, position, storage and drainage area

How a gage is chosen (thresholds in config.yaml, section reservoir):

  1. Dam and lake. A dam is attached to the NHD water body whose outline is within dam_snap_km. Where several are
     that close (the dam of one reservoir stands at the head of the next) the names decide, then the surface area.
     The main dam of a lake is the one with the largest storage. Dams on no named water body are kept under their
     own names.
  2. First gage below the dam. The gaged basins that contain the dam are the gages downstream of it, and the
     smallest of them is the nearest. It is kept when it is within max_km of the dam and on the river the dam
     closes, not on a larger river that river runs into: the dam holds at least min_area_ratio of the drainage
     area of the gage (drainage area of the NID over drainage area of the gage), or the river named in the NID
     is the stream of the gage and the dam holds at least min_area_ratio_same_river of it. The storage guards
     both tests against ponds: a drainage area that the river name does not confirm is trusted only when the
     reservoir can hold min_storage_mm of runoff from it (the NID lists some ponds with the drainage area of
     the river their creek joins), and where the NID gives no usable area the reservoir must hold that depth
     of runoff from min_area_ratio_same_river of the gaged basin (a pit beside a river names that river too).
     The pair is dropped when another reservoir on that river, with at least between_storage_frac of the
     storage, lies between the two.
  3. Station names. A gage named "below X Dam" or "at X Dam" within station_name_km of a dam called X is kept
     whatever step 2 found.
  4. Lakes with no dam. The smallest gaged basin that holds the lake, when the gage is within lake_outlet_km of
     the shore and the lake covers at least lake_min_basin_frac of the basin.

Columns of the table
  waterbody_id        "NID <id>" when the link goes through a dam; for a lake with no dam "GNIS <id>", or
                      "NHD <permanent identifier>" where the NHD gives the lake no GNIS identifier
  name                the lake or reservoir (NHD), or the dam where the NHD has no named water body
  other_names         other names it goes by (the dam, the other names of the NID), joined by semicolons
  states              states the water body or its dam lie in, joined by semicolons (not the state of the gage:
                      step 4 asks that the lake itself is in a state the report is tagged to)
  source              NHD+NID, NID or NHD
  gnis_id, nid_id     identifiers in the two inventories
  dam_name, river     as written in the NID
  lat, lon            the dam, or a point inside a lake with no dam (degrees)
  lake_km2            surface area in the NHD
  lake_reach_km       farthest point of the NHD outline from the point given by lat and lon (empty where the NHD has no lake)
                      over the parts of the outline that hang together with the part nearest that point
  storage_acft        NID storage, acre-feet
  dam_drainage_km2    drainage area at the dam in the NID
  site_no, station_name   the gage
  gage_basis          why this gage: station name, drainage area, river name, lake outlet (joined by semicolons)
  dist_km             straight line from the dam, or from the shore of a lake with no dam, to the gage
  gage_drainage_km2   drainage area of the gage (USGS; the basin boundary where USGS gives none)
  area_ratio          dam_drainage_km2 over gage_drainage_km2

Flow below a dam is regulated: the gage records releases, not inflow. Its regulation class says so.

Inputs: gages, basins and counties of step 2. The NID table (70 MB) and the NHD pages (30 MB) are downloaded once
into data/raw. A second, untracked table, data/interim/reservoir_candidates.parquet, lists every water body with
the reason it has or has no gage.

    python build_reservoir_gages.py
"""
import json
import re
import time
import numpy as np
import pandas as pd
import geopandas as gpd
import requests
import shapely
import urllib3.util.connection

from common import CFG, RAW, INTERIM, REFERENCE, name_key, lake_core, same_lake, stream_name, expand_name, log

# The National Map publishes IPv6 addresses that do not answer from every network, and each request then waits
# about three minutes before it falls back to IPv4. Ask for IPv4 from the start.
urllib3.util.connection.HAS_IPV6 = False

R = CFG["reservoir"]
OUT = REFERENCE / "reservoir_gages.csv"
UA = {"User-Agent": "riffle-pipeline/" + str(CFG["version"])}
EQUAL_AREA = 5070
SQMI_KM2, ACRE_KM2 = 2.589988, 0.00404686
PAGE = 2000
UNKNOWN_AREA = 9.0                 # stands for "no surface area in the NID" when lake and dam areas are compared
_TRIBUTARY = re.compile(r"\b(?:TR|TRIB|TRIBUTARY|UT|UNT|UNNAMED|OFFSTREAM|OFF STREAM)\b")
_KIND_END = re.compile(r" (?:RIVER|CREEK|FORK|BRANCH|BROOK|BAYOU|RUN|WASH|SLOUGH|CANAL)$")
_AT_DAM = re.compile(r"\b(?:BELOW|BLW|BLO|BEL|BL|AT|A|DOWNSTREAM OF|DOWNSTREAM FROM|DS|DWS OF) "
                     r"((?:[A-Z0-9]+ ){1,4}?)(?:LOCK AND )?DAM\b")


# ---------------------------------------------------------------- names
def dam_cores(dam_name, other_names):
    """Every name a dam and its reservoir go by, as lake_core keys."""
    out = set()
    for n in [dam_name] + re.split(r"[;,/]", other_names):
        c = re.sub(r"\b(?:LOCK AND|LOCK &|LOCKS AND)\b", " ", lake_core(n))
        c = re.sub(r"\s+", " ", c).strip()
        if len(c) >= 3:
            out.add(c)
    return out


def agree(cores, core):
    return any(same_lake(c, core) for c in cores)


def river_key(river):
    """The river a dam closes, comparable with the stream name of a gage; empty for a tributary or an off-stream dam."""
    s = str(river).upper()
    if not s.strip() or _TRIBUTARY.search(re.sub(r"[\.\-]", " ", s)):
        return ""
    return name_key(re.sub(r"\bOF\b", " ", stream_name(s)))


def same_river(rkey, skey):
    if not rkey or not skey:
        return False
    return rkey == skey or (not _KIND_END.search(rkey) and _KIND_END.sub("", skey) == rkey)


# ---------------------------------------------------------------- the two inventories
def nid(cty):
    d = RAW / "nid"
    f = d / "nation.csv"
    if not f.exists():
        log("downloading the National Inventory of Dams (70 MB)")
        d.mkdir(parents=True, exist_ok=True)
        with requests.get(R["nid_csv"], headers=UA, timeout=900, stream=True) as r:
            r.raise_for_status()
            with open(str(f) + ".tmp", "wb") as h:
                for chunk in r.iter_content(1 << 20):
                    h.write(chunk)
        (d / "nation.csv.tmp").replace(f)
    updated = open(f, encoding="utf-8").readline().strip().split(",")[-1]
    n = pd.read_csv(f, skiprows=1, dtype=str, low_memory=False)          # the first line is the date of the inventory

    def num(c):
        return pd.to_numeric(n[c], errors="coerce")
    t = pd.DataFrame({"nid_id": n["NID ID"], "dam_name": n["Dam Name"].fillna("").str.strip(),
                      "other": n["Other Names"].fillna("").str.strip(), "river": n["River or Stream Name"].fillna("").str.strip(),
                      "lat": num("Latitude"), "lon": num("Longitude"), "storage_acft": num("NID Storage (Acre-Ft)").fillna(0.0),
                      "surface_km2": num("Surface Area (Acres)") * ACRE_KM2, "dam_drainage_km2": num("Drainage Area (Sq Miles)") * SQMI_KM2,
                      "associated": n["Is Associated Structure?"].eq("Yes")})
    t = t.dropna(subset=["nid_id", "lat", "lon"])
    t.loc[~(t["surface_km2"] > 0), "surface_km2"] = np.nan
    t.loc[~(t["dam_drainage_km2"] > 0), "dam_drainage_km2"] = np.nan
    # one row per dam: the main structure, not its dikes
    t = t.sort_values(["associated", "storage_acft", "dam_drainage_km2", "dam_name"], ascending=[True, False, False, True]).drop_duplicates("nid_id")
    g = gpd.GeoDataFrame(t, geometry=gpd.points_from_xy(t["lon"], t["lat"]), crs=4326).to_crs(EQUAL_AREA).reset_index(drop=True)
    c, k = shapely.STRtree(g.geometry.values).query(cty.geometry.values, predicate="contains")
    g["state"] = pd.Series(cty["state"].values[c], index=k).groupby(level=0).first()
    off = g["state"].isna()                                                # a dam on a border river can sit just off the county outline
    j = gpd.sjoin_nearest(g.loc[off, ["geometry"]], cty, max_distance=2000, how="left")
    g.loc[off, "state"] = j[~j.index.duplicated()]["state"]
    g = g[g["state"].notna()].reset_index(drop=True)                       # contiguous United States
    g["x"], g["y"] = g.geometry.x, g.geometry.y
    g["cores"] = [dam_cores(a, b) for a, b in zip(g["dam_name"], g["other"])]
    g["river_key"] = g["river"].map(river_key)
    log(f"NID of {updated}: {len(g):,} dams in the contiguous United States, {int(g['dam_drainage_km2'].notna().sum()):,} with a drainage area")
    return g, updated


def nhd(cty):
    d = RAW / "nhd_waterbody" / f"named_{R['nhd_min_km2']}km2"
    d.mkdir(parents=True, exist_ok=True)
    where = f"gnis_name IS NOT NULL AND areasqkm >= {R['nhd_min_km2']} AND ftype IN (390, 436)"      # 390 lake or pond, 436 reservoir

    web = requests.Session()

    def ask(what, **params):
        for attempt in range(5):
            try:
                r = web.post(R["nhd_waterbody_service"], data=params, headers=UA, timeout=300)
                r.raise_for_status()
                js = r.json()
                if "error" in js:
                    raise RuntimeError(str(js["error"])[:200])
                return js
            except Exception as e:
                log(f"  retry {attempt + 1} for {what} ({str(e)[:90]})")
                time.sleep(10 * (attempt + 1))
        raise SystemExit("the NHD waterbody service did not answer; run again to resume")

    # the identifiers first, then the outlines by identifier (paging by offset slows down with every page)
    f = d / "ids.json"
    if not f.exists():
        f.write_text(json.dumps(sorted(ask("the NHD identifiers", where=where, returnIdsOnly="true", f="json")["objectIds"])))
    ids = json.loads(f.read_text())
    parts = []
    for k in range(0, len(ids), PAGE):
        f = d / f"part_{k // PAGE:03d}.geojson"
        if not f.exists():
            js = ask(f"NHD part {k // PAGE}", objectIds=",".join(map(str, ids[k:k + PAGE])), outFields="permanent_identifier,gnis_id,gnis_name,areasqkm",
                     returnGeometry="true", outSR=4326, maxAllowableOffset=0.002, geometryPrecision=4, f="geojson")
            if len(js.get("features", [])) != len(ids[k:k + PAGE]):
                raise SystemExit(f"NHD part {k // PAGE}: {len(js.get('features', []))} of {len(ids[k:k + PAGE])} water bodies came back")
            tmp = d / f"part_{k // PAGE:03d}.tmp"
            tmp.write_text(json.dumps(js), encoding="utf-8")
            tmp.replace(f)
        feats = [x for x in json.loads(f.read_text(encoding="utf-8"))["features"] if x.get("geometry")]
        if feats:
            parts.append(gpd.GeoDataFrame.from_features(feats, crs=4326))
    log(f"NHD: {len(ids):,} outlines read")
    w = pd.concat(parts, ignore_index=True).to_crs(EQUAL_AREA)
    w["geometry"] = shapely.buffer(w.geometry.values, 0)                    # outlines are generalised by the service: close them
    w = w[~w.geometry.is_empty]
    # the parts of one lake share a GNIS identifier. Lakes on the Canadian border carry none (-1): each stays on its
    # own, under its NHD permanent identifier
    gnis = w["GNIS_ID"].where(w["GNIS_ID"].notna() & (w["GNIS_ID"] != "-1"))
    w["lake_id"] = ("GNIS " + gnis).fillna("NHD " + w["PERMANENT_IDENTIFIER"].astype(str))
    w["gnis_id"] = gnis.fillna("")
    w = w.dissolve(by="lake_id", aggfunc={"gnis_id": "first", "GNIS_NAME": "first", "AREASQKM": "sum"}).reset_index()
    w = w.rename(columns={"GNIS_NAME": "name", "AREASQKM": "lake_km2"})
    j = gpd.sjoin(w[["geometry"]], cty, predicate="intersects", how="inner")
    w["states"] = j.groupby(level=0)["state"].agg(lambda s: ";".join(sorted(set(s))))
    w = w[w["states"].notna()].reset_index(drop=True)                      # contiguous United States
    w["core"] = w["name"].map(lake_core)
    log(f"NHD: {len(w):,} named lakes and reservoirs of {R['nhd_min_km2']} km2 or more")
    return w


# ---------------------------------------------------------------- the crosswalk
def points_in_basins(points, basins):
    """Every (point, basin) pair where the basin holds the point: columns point (index label of the point) and site_no.
    The basins are the prepared side of the test: they have up to a million vertices each, the points are many."""
    tree = shapely.STRtree(points.values)
    b, k = tree.query(basins.geometry.values, predicate="contains")
    return pd.DataFrame({"point": points.index.values[k], "site_no": basins["site_no"].values[b]})


def reach_km(geom, pt):
    """Farthest point of a lake outline from a point of it (the dam), in km. Only the parts that hang together with the
    part nearest the point count: the NHD now and then gives one GNIS identifier to two lakes of one name (Lake
    Springfield of Illinois and of Missouri)."""
    parts = shapely.get_parts(geom)
    if len(parts) > 1:
        blobs = shapely.get_parts(shapely.union_all(shapely.buffer(parts, 1000)))
        parts = parts[shapely.intersects(parts, blobs[np.argmin(shapely.distance(blobs, pt))])]
    return round(float(shapely.hausdorff_distance(parts, pt).max()) / 1000, 1)


def main():
    cty = gpd.read_parquet(INTERIM / "counties.parquet")[["state", "geometry"]]
    gages = pd.read_parquet(INTERIM / "gages.parquet")
    basins = gpd.read_parquet(INTERIM / "basins.parquet")[["site_no", "geometry"]]
    dams, nid_date = nid(cty)
    lakes = nhd(cty)

    gages["drain_km2"] = gages["drain_area_sqkm"].where(gages["drain_area_sqkm"] > 0, gages["basin_km2"])
    gages["stream_key"] = gages["stream"].map(name_key)
    G = gages.set_index("site_no")
    bgeom = basins.set_index("site_no").geometry

    # ---------------- 1. dam and lake
    li, di = shapely.STRtree(dams.geometry.values).query(lakes.geometry.values, predicate="dwithin", distance=R["dam_snap_km"] * 1000)
    j = pd.DataFrame({"dam": di, "lake": li})
    j["snap_m"] = shapely.distance(dams.geometry.values[j["dam"].values], lakes.geometry.values[j["lake"].values])
    j["agree"] = [agree(c, k) for c, k in zip(dams["cores"].values[j["dam"].values], lakes["core"].values[j["lake"].values])]
    j["lake_km2"] = lakes["lake_km2"].values[j["lake"].values]
    j["area_dev"] = np.abs(np.log(j["lake_km2"] / dams["surface_km2"].values[j["dam"].values]))
    j["area_dev"] = j["area_dev"].fillna(UNKNOWN_AREA)
    j = j.sort_values(["dam", "agree", "area_dev", "snap_m", "lake_km2"], ascending=[True, False, True, True, False]).drop_duplicates("dam")
    j["storage"] = dams["storage_acft"].values[j["dam"].values]
    j["da"] = dams["dam_drainage_km2"].values[j["dam"].values]
    # a pond dam next to a large lake is not the dam of that lake: the names agree, or the sizes do
    depth = j["storage"] / (810.7 * j["lake_km2"])                                 # mean depth in metres, if the dam held this lake
    j["plausible"] = j["agree"] | (j["area_dev"] <= np.log(5)) | ((j["area_dev"] == UNKNOWN_AREA) & depth.between(0.5, 150))
    pl = j[j["plausible"]].sort_values(["lake", "storage", "da"], ascending=[True, False, False])
    main_dam = pl.drop_duplicates("lake").set_index("lake")["dam"]                 # lake -> its main dam
    lake_of = pd.Series(main_dam.index.values, index=main_dam.values)              # main dam -> lake
    head_of = pl.set_index("dam")["lake"]                                          # any structure of a lake -> lake
    auxiliary = set(pl["dam"]) - set(main_dam.values)
    log(f"{len(main_dam):,} lakes have a dam in the NID; {len(lakes) - len(main_dam):,} have none; "
        f"{len(dams) - len(main_dam) - len(auxiliary):,} dams stand on no named water body")

    # ---------------- 2. first gage below the dam
    p = points_in_basins(dams.geometry, basins).rename(columns={"point": "dam"})
    in_a_basin = set(p["dam"])
    p = p.join(G[["x", "y", "basin_km2", "drain_km2", "stream_key"]], on="site_no")
    p["dist_km"] = np.hypot(dams["x"].values[p["dam"].values] - p["x"], dams["y"].values[p["dam"].values] - p["y"]) / 1000
    p["da"] = dams["dam_drainage_km2"].values[p["dam"].values]
    p["storage"] = dams["storage_acft"].values[p["dam"].values]
    p["ratio"] = p["da"] / p["drain_km2"]
    known = p["ratio"].notna() & (p["ratio"] <= R["max_area_ratio"])
    rk, sk = dams["river_key"].values[p["dam"].values], p["stream_key"].fillna("").values
    river = pd.Series([same_river(a, b) for a, b in zip(rk, sk)], index=p.index)
    # a drainage area that fits is trusted when the river name confirms it, or when the reservoir can hold at least
    # min_storage_mm of runoff from that area: a pond on a creek is sometimes listed with the drainage area of the river
    # the creek joins (1 acre-foot over 1 km2 is 1.233 mm)
    deep = (p["storage"] * 1.23348 / p["da"]) >= R["min_storage_mm"]
    p["by_area"] = known & (p["ratio"] >= R["min_area_ratio"]) & (river | deep)
    # the NID names the river of the gage: a smaller share of the drainage area is enough (its drainage areas are often
    # wrong: Folsom Dam is listed with half of its basin). Where it gives no usable area the storage stands in for it:
    # the reservoir can hold min_storage_mm of runoff from that share of the gaged basin (a gravel pit or a pond beside
    # a river is listed with the name of that river too)
    big = (p["storage"] * 1.23348 / (R["min_area_ratio_same_river"] * p["drain_km2"])) >= R["min_storage_mm"]
    p["by_river"] = ~p["by_area"] & river & np.where(known, p["ratio"] >= R["min_area_ratio_same_river"], big)
    p["small_share"] = known & ~p["by_area"] & ~p["by_river"]
    p["near"] = p["dist_km"] <= R["max_km"]
    # another reservoir between the dam and the gage: on the same river (it passes the same test at that gage), nearer
    # to the gage, and with storage that hides the releases of the one above
    ms = p.loc[p["by_area"] | p["by_river"], ["dam", "site_no", "dist_km", "storage"]]
    m = ms.merge(ms, on="site_no", suffixes=("", "_2"))
    m = m[(m["dist_km_2"] < m["dist_km"] - 1.0) & (m["storage_2"] >= R["between_storage_frac"] * m["storage"]) & (m["storage_2"] > 0)]
    m = m[m["dam"].map(head_of).fillna(-1).values != m["dam_2"].map(head_of).fillna(-2).values]       # not a second dam of the same lake
    hidden = set(zip(m["dam"], m["site_no"]))
    p["hidden"] = [(a, b) in hidden for a, b in zip(p["dam"], p["site_no"])]
    p["ok"] = p["near"] & (p["by_area"] | p["by_river"]) & ~p["hidden"]
    p = p.sort_values(["dam", "basin_km2"])
    first = p[p["ok"]].drop_duplicates("dam").set_index("dam")
    nearest = p[p["near"]].drop_duplicates("dam").set_index("dam")

    def why_not(d):
        if d not in in_a_basin:
            return "no gaged basin holds the dam"
        if d not in nearest.index:
            return f"the first gage below the dam is more than {R['max_km']} km away"
        r = nearest.loc[d]
        if r["hidden"]:
            return "a larger reservoir lies between the dam and the gage"
        if r["small_share"]:
            return "the dam holds too small a share of the drainage area of the first gage below it"
        return "no usable drainage area in the NID and its river name is not the stream of the gage"

    # ---------------- 3. gages named after a dam
    named = {}                                                                     # dam -> {site: km}
    dx, dy = dams["x"].values, dams["y"].values
    for site, station, x, y in zip(gages["site_no"], gages["station_name"], gages["x"], gages["y"]):
        hit = _AT_DAM.search(expand_name(station))
        if not hit:
            continue
        core = lake_core(hit.group(1))
        km = np.hypot(dx - x, dy - y) / 1000
        close = [i for i in np.where(km <= R["station_name_km"])[0] if agree(dams["cores"].iat[i], core)]
        if close:
            i = min(close, key=lambda i: km[i])
            if i in auxiliary:                                                     # a dike of a lake stands for the lake
                i = main_dam[head_of[i]]
            named.setdefault(i, {})[site] = float(np.hypot(dx[i] - x, dy[i] - y) / 1000)
    log(f"{len(first):,} dams have a first gage below them; {sum(len(v) for v in named.values())} gages are named after a dam")

    # ---------------- 4. lakes with no dam, or whose dam could not be judged
    judged = {l for l, d in main_dam.items() if d in first.index or d in named
              or (d in nearest.index and (nearest.at[d, "hidden"] or nearest.at[d, "small_share"]))}
    todo = lakes.index.difference(pd.Index(sorted(judged)))
    q = points_in_basins(lakes.geometry.loc[todo].representative_point(), basins).rename(columns={"point": "lake"})
    q = q.join(G[["x", "y", "basin_km2", "drain_km2"]], on="site_no")
    q["lake_km2"] = lakes["lake_km2"].values[q["lake"].values]
    q = q[q["lake_km2"] / q["basin_km2"] >= R["lake_min_basin_frac"]]
    q["dist_km"] = shapely.distance(lakes.geometry.values[q["lake"].values], shapely.points(q["x"].values, q["y"].values)) / 1000
    q = q[q["dist_km"] <= R["lake_outlet_km"]].copy()
    lg = lakes.geometry.values[q["lake"].values]
    q["held"] = shapely.area(shapely.intersection(lg, bgeom.loc[q["site_no"]].values)) / shapely.area(lg)
    outlet = q[q["held"] >= 0.9].sort_values(["lake", "basin_km2"]).drop_duplicates("lake").set_index("lake")
    log(f"{len(outlet):,} lakes with no dam (or a dam that could not be judged) have a gage at their outlet")

    # ---------------- 5. the table
    rep = gpd.GeoSeries(lakes.geometry.representative_point(), crs=EQUAL_AREA).to_crs(4326)
    rows, cand = [], []

    def gage_cols(site):
        return {"site_no": site, "station_name": G.at[site, "station_name"], "gage_drainage_km2": round(float(G.at[site, "drain_km2"]), 1)}

    def states(*parts):
        s = set()
        for x in parts:
            if isinstance(x, str):
                s.update(v for v in x.split(";") if v)
        return ";".join(sorted(s))

    for d in dams.index:
        if d in auxiliary:
            continue
        D = dams.loc[d]
        lk = lake_of.get(d)
        others = [n.strip() for n in [D["dam_name"]] + re.split(r"[;/]", D["other"]) if n.strip()]
        # the name: the lake of the NHD; the reservoir as the NID calls it where the NHD has no lake there or calls it
        # something else (Falls Lake is Brinkley Lake in the NHD); failing both, the dam
        in_nid = next((n for n in others[1:] if re.search(r"\b(?:LAKE|RESERVOIR|POND)\b", n.upper())), None)
        if lk is not None and (in_nid is None or agree(D["cores"], lakes.at[lk, "core"])):
            name = lakes.at[lk, "name"]
        else:
            name = in_nid or D["dam_name"]
            if lk is not None:
                others.append(lakes.at[lk, "name"])
        others = list(dict.fromkeys(n for n in others if name_key(n) != name_key(name)))
        base = {"waterbody_id": "NID " + D["nid_id"], "name": name, "other_names": "; ".join(others),
                "source": "NHD+NID" if lk is not None else "NID", "gnis_id": lakes.at[lk, "gnis_id"] if lk is not None else "",
                "nid_id": D["nid_id"], "dam_name": D["dam_name"], "river": D["river"], "lat": round(D["lat"], 5), "lon": round(D["lon"], 5),
                "lake_km2": round(float(lakes.at[lk, "lake_km2"]), 2) if lk is not None else np.nan,
                "lake_reach_km": reach_km(lakes.geometry.at[lk], dams.geometry.at[d]) if lk is not None else np.nan,
                "storage_acft": round(float(D["storage_acft"])) if D["storage_acft"] > 0 else np.nan,
                "dam_drainage_km2": round(float(D["dam_drainage_km2"]), 1) if pd.notna(D["dam_drainage_km2"]) else np.nan}
        st = states(D["state"], lakes.at[lk, "states"] if lk is not None else "")
        found = {}                                                                 # site -> [basis, km]
        if d in first.index:
            f = first.loc[d]
            found[f["site_no"]] = ["drainage area" if f["by_area"] else "river name", float(f["dist_km"])]
        for site, km in named.get(d, {}).items():
            found[site] = ["station name; " + found[site][0], km] if site in found else ["station name", km]
        if not found and lk is not None and lk in outlet.index:
            o = outlet.loc[lk]
            found[o["site_no"]] = ["lake outlet", float(o["dist_km"])]
        for site, (basis, km) in found.items():
            gd = float(G.at[site, "drain_km2"])
            ratio = D["dam_drainage_km2"] / gd if pd.notna(D["dam_drainage_km2"]) else np.nan
            rows.append({**base, "states": st, **gage_cols(site), "gage_basis": basis,
                         "dist_km": round(km, 1), "area_ratio": round(float(ratio), 3) if pd.notna(ratio) else np.nan})
        cand.append({"waterbody_id": base["waterbody_id"], "name": name, "other_names": base["other_names"], "states": st,
                     "source": base["source"], "lake_km2": base["lake_km2"], "storage_acft": base["storage_acft"],
                     "n_gages": len(found), "verdict": "gage" if found else why_not(d)})
    for lk in lakes.index.difference(main_dam.index):
        K = lakes.loc[lk]
        base = {"waterbody_id": K["lake_id"], "name": K["name"], "other_names": "", "source": "NHD", "gnis_id": K["gnis_id"],
                "nid_id": "", "dam_name": "", "river": "", "lat": round(rep.at[lk].y, 5), "lon": round(rep.at[lk].x, 5),
                "lake_km2": round(float(K["lake_km2"]), 2), "storage_acft": np.nan, "dam_drainage_km2": np.nan,
                "lake_reach_km": reach_km(K["geometry"], K["geometry"].representative_point())}
        if lk in outlet.index:
            o = outlet.loc[lk]
            rows.append({**base, "states": K["states"], **gage_cols(o["site_no"]),
                         "gage_basis": "lake outlet", "dist_km": round(float(o["dist_km"]), 1), "area_ratio": np.nan})
        cand.append({"waterbody_id": base["waterbody_id"], "name": K["name"], "other_names": "", "states": K["states"], "source": "NHD",
                     "lake_km2": base["lake_km2"], "storage_acft": np.nan, "n_gages": int(lk in outlet.index),
                     "verdict": "gage" if lk in outlet.index else "no dam in the NID and no gage at the outlet"})

    cols = ["waterbody_id", "name", "other_names", "states", "source", "gnis_id", "nid_id", "dam_name", "river", "lat", "lon", "lake_km2",
            "lake_reach_km", "storage_acft", "dam_drainage_km2", "site_no", "station_name", "gage_basis", "dist_km", "gage_drainage_km2", "area_ratio"]
    out = pd.DataFrame(rows)[cols].sort_values(["states", "name", "waterbody_id", "site_no"]).reset_index(drop=True)
    out["storage_acft"] = out["storage_acft"].astype("Int64")
    REFERENCE.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, encoding="utf-8")
    pd.DataFrame(cand).to_parquet(INTERIM / "reservoir_candidates.parquet", index=False)

    log()
    log(f"{OUT.name}: {len(out):,} rows, {out['waterbody_id'].nunique():,} water bodies, {out['site_no'].nunique():,} gages (NID of {nid_date})")
    log("source:", out.drop_duplicates("waterbody_id")["source"].value_counts().to_dict())
    log("basis:", out["gage_basis"].value_counts().to_dict())
    log("water bodies with no gage:", pd.DataFrame(cand).query("n_gages == 0")["verdict"].value_counts().to_dict())


if __name__ == "__main__":
    main()
