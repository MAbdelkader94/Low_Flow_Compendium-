"""Step 4. Link every river-related impact report to the gaged basins where it can be observed.

Three kinds of evidence are combined:
  name      the report names a river, creek or lake and the gage sits on a stream of that name
  place     the gage is inside a county the report is tagged to, or within near_km of a city it names
  area      share of the basin that lies inside the reported counties (basin_frac) and share of the reported
            area that drains to the gage (impact_frac), from the county by basin overlap table

Link classes (config.yaml, section link), strongest first:
  A  named water body, gage inside the reported area                 relation within
  B  named water body, gage outside the area but close               relation downstream (the area drains to the gage,
     up to downstream_km) or upstream (up to upstream_km)
  C  named water body, statewide report with no county or city       relation statewide
  D  no water body named, local report (few counties or a city), gage inside the area,
     at least half of the basin inside the reported counties         relation within
  E  no water body named, regional report, basin almost entirely inside the reported area
                                                                     relation basin inside area
  F  the report names a water body and no gage could be found on it; local or regional as in D and E.
     The gage is on another stream of the same area: a proxy, not the reported river or lake.

A named water body is a river or creek whose name is the stream of the gage, or a lake or reservoir that the station
name gives as the place of the gage: the name begins with the lake ("Lake Tahoe at Tahoe City") or the lake or its dam
follows "at" or "below" ("Trinity River below Lake Livingston Dam"). A station name that uses the lake only to say where
a gage on another stream is does not count: "Virgin River above Lake Mead near Overton" records what one tributary
brings to the lake and "Cove Creek near Lake Lure" a creek beside it, and neither says anything about the level of the
lake or the water released from it. So a lake that follows "above" or "near", stands in the middle of the name, or is
followed by "inlet", "inflow" or "tributary" is not a name match; those gages are left to the rules of geography, and a
report that reaches the lake through the crosswalk below does not get them at all. A report that names a water body
with a gage on it keeps only its A, B and C links: it is about that river, not about the neighbouring creeks. Reports
tagged to more than regional_max_counties counties are statewide stories and are linked by name only.

Lakes and reservoirs. A station name seldom carries the name of the lake behind the dam: Lake Lanier is recorded at
"Chattahoochee River at Buford Dam". engine/reference/reservoir_gages.csv (built by build_reservoir_gages.py from the
NHD waterbody layer and the National Inventory of Dams) gives, for a named lake or reservoir, the first gage below its
dam on the river the dam closes. A report that names such a lake is linked to that gage:
  relation      below the named lake or reservoir
  class         A when the gage is inside the reported area, B when it is within reservoir_km of it in either direction
                (a reservoir is usually upstream of the town that reports it, so the upstream limit of a river name
                would cut the link to the very place the report comes from), C for a statewide report
  waterbody_id  the dam (NID) or lake (GNIS) the link goes through; the crosswalk holds the distance from dam to gage
These links keep the classes A, B and C and do not get a class of their own, for three reasons. The classes rank the
evidence, and the evidence here is the same as for a named river: the report names the water body, and the gage is on
the water that leaves it, as close to it as the basin set allows. What differs is where the name comes from (an
inventory of dams and not the station name), which is what relation and waterbody_id say. And the letters are an
ordered scale (the strongest link of a report is the smallest letter): a seventh class would have to stand between C
and D and rename D, E and F. A report linked this way loses its class F links, like any report with a name match.
Lake names repeat (Lake San Antonio of Monterey County, San Antonio Reservoir of Alameda County), and the lake a report
means often has no gage, so that a namesake would take its place. A lake of the crosswalk therefore counts for a report
only when the lake or its dam lies in a state the report is tagged to (the state of the gage does not count) and,
unless the report is statewide (no county and no city), inside the reported counties or within lake_km of them or of a
reported city. The distance is taken from the dam (a point inside a lake with no dam) less the reach of the lake
outline from that point (lake_reach_km in the crosswalk), so that a county on a far arm of a long reservoir counts.
Where several lakes of one name qualify for a report, the one with the best class is kept, then the nearest, then the
largest. The flow below a dam is regulated: the gage records releases, and the regulation class of the gage says so.

Output: data/interim/links.parquet (one row per impact and gage), data/interim/impacts_linked.parquet, and
data/interim/lake_matches_too_far.parquet (the lakes of the crosswalk set aside because they are too far from the report).
"""
import re
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

from common import CFG, INTERIM, REFERENCE, name_key, expand_name, is_stream_name, is_lake_name, lake_core, same_lake, log

L = CFG["link"]
# a lake name that is one of these words alone names a kind of feature, not a lake: it is matched in full or not at all
FEATURE_WORDS = {"RIVER", "CREEK", "FORK", "BRANCH", "BROOK", "RUN", "SLOUGH", "BAYOU", "CANAL", "DITCH", "WEIR", "DIVERSION",
                 "SPRING", "SPRINGS", "FALLS", "RAPIDS", "CANYON", "VALLEY", "MOUNTAIN", "HILL", "RIDGE", "ISLAND", "BAY",
                 "POND", "POOL", "CITY", "COUNTY"}
# words in front of a lake name that say where it is, not who it is named after: "Monterey County's San Antonio Lake" is not
# the San Antonio Reservoir of another county
PLACE_WORDS = {"COUNTY", "COUNTYS", "CITY", "CITYS"}
# station names: the words that put a gage on a lake or at its outlet (expand_name leaves BL, DS, A and @ as written), and
# what may not follow the lake name (Green Lake SW Inlet is a stream that enters the lake)
AT_OR_BELOW = r"(?:BELOW|BL|BLW|BLO|DS|AT|A|@|OUTLET OF|OUTLET FROM|OUTFLOW OF|OUTFLOW FROM)"
NOT_AN_INLET = r"(?!(?:\s\w+){0,2}\s(?:INLET|INFLOW|TRIBUTARY|TRIB)\b)"


def main():
    imp = pd.read_parquet(INTERIM / "impacts.parquet")
    places = pd.read_parquet(INTERIM / "places.parquet")
    gages = pd.read_parquet(INTERIM / "gages.parquet")
    basins = gpd.read_parquet(INTERIM / "basins.parquet")
    cty = gpd.read_parquet(INTERIM / "counties.parquet")
    ov = pd.read_parquet(INTERIM / "county_basin.parquet")

    imp = imp[imp["tier"].isin(CFG["tiers"]) & (imp["start_date"] >= CFG["record_start"])].copy()
    places = places[places["impact_id"].isin(imp["impact_id"])].copy()
    log(len(imp), "impacts since", CFG["record_start"], "in tiers", CFG["tiers"])

    # ---------------- places: counties and cities of each impact
    pc = places[(places["impact_level"] == "County") & places["county_fips"].notna()][["impact_id", "county_fips"]].drop_duplicates()
    pc = pc[pc["county_fips"].isin(cty["county_fips"])]
    city = places[(places["impact_level"] == "City") & places["city_latitude"].notna()].copy()
    city["city_latitude"] = pd.to_numeric(city["city_latitude"], errors="coerce")
    city["city_longitude"] = pd.to_numeric(city["city_longitude"], errors="coerce")
    city = city.dropna(subset=["city_latitude", "city_longitude"])
    city = city[(city["city_latitude"].between(24, 50)) & (city["city_longitude"].between(-125, -66))]
    cpts = gpd.GeoDataFrame(city[["impact_id", "city_name", "state_abbr"]],
                            geometry=gpd.points_from_xy(city["city_longitude"], city["city_latitude"]), crs=4326).to_crs(5070)
    cpts = cpts.drop_duplicates(["impact_id", "city_name"]).reset_index(drop=True)
    # county of each city (the DIR city rows do not always carry one)
    cj = gpd.sjoin(cpts, cty[["county_fips", "geometry"]], predicate="within", how="left").drop_duplicates(["impact_id", "city_name"])
    cpts["county_fips"] = cj["county_fips"].values
    n_cty = pc.groupby("impact_id").size()
    n_city = cpts.groupby("impact_id").size()
    imp["n_counties"] = imp["impact_id"].map(n_cty).fillna(0).astype(int)
    imp["n_cities"] = imp["impact_id"].map(n_city).fillna(0).astype(int)
    # every county an impact touches (tagged counties plus the counties of its cities): used for the Drought Monitor level
    allc = pd.concat([pc, cpts[["impact_id", "county_fips"]].dropna()]).drop_duplicates()
    allc.to_parquet(INTERIM / "impact_counties.parquet", index=False)

    carea = cty.set_index("county_fips")["county_km2"]
    imp_area = pc.assign(a=pc["county_fips"].map(carea)).groupby("impact_id")["a"].sum()
    # the reported area of an impact: its counties and its cities (nothing for a statewide report)
    cgeom = cty.set_index("county_fips").geometry
    pc_groups = pc.groupby("impact_id")["county_fips"].apply(list)
    city_groups = cpts.groupby("impact_id")
    area_cache = {}

    def impact_area_geom(iid):
        if iid not in area_cache:
            parts = []
            if iid in pc_groups.index:
                parts += list(cgeom.loc[pc_groups[iid]].values)
            if iid in city_groups.groups:
                parts += list(city_groups.get_group(iid).geometry.values)
            area_cache[iid] = shapely.union_all(parts) if parts else None
        return area_cache[iid]

    # ---------------- (a) area: counties of the impact against basins
    a = pc.merge(ov, on="county_fips")
    a = a.groupby(["impact_id", "site_no"], as_index=False)["overlap_km2"].sum()
    a = a[a["overlap_km2"] >= L["min_overlap_km2"]]
    log(len(a), "impact and basin pairs share area")

    # ---------------- (b) place: cities inside basins, with the distance to the gage
    gx = gages.set_index("site_no")[["x", "y"]]
    bj = gpd.sjoin(cpts[["impact_id", "city_name", "geometry"]], basins[["site_no", "geometry"]], predicate="within", how="inner")
    bj["dist_km"] = np.hypot(bj.geometry.x.values - gx.loc[bj["site_no"], "x"].values,
                             bj.geometry.y.values - gx.loc[bj["site_no"], "y"].values) / 1000
    b = bj.groupby(["impact_id", "site_no"], as_index=False).agg(n_cities_in_basin=("city_name", "nunique"), city_dist_km=("dist_km", "min"))
    log(len(b), "impact and basin pairs through a city inside the basin")

    # ---------------- names
    gages["stream_key"] = gages["stream"].map(name_key)
    gages["full_key"] = gages["station_name"].map(expand_name)
    wb = imp[["impact_id", "waterbodies", "states"]].copy()
    wb["wb"] = wb["waterbodies"].fillna("").str.split("; ")
    wb = wb.explode("wb")
    wb = wb[wb["wb"].str.len() > 0]
    wb["key"] = wb["wb"].map(name_key)
    by_key = gages.groupby("stream_key")["site_no"].apply(list).to_dict()
    gstate = gages.set_index("site_no")["state"]
    full = gages.set_index("site_no")["full_key"]
    lake_hits = {}

    def lake_gages(key):
        """Gages on the named lake or at its outlet, by their station name (Lake Lavon and Lavon Lake are the same lake):
        the name begins with the lake, or the lake or its dam follows "at" or "below". Not the gages that are only
        placed by the lake: on a stream above or near it, or at one of its inlets."""
        if key not in lake_hits:
            words = key.split()
            core = " ".join(w for w in words if w not in ("LAKE", "RESERVOIR"))
            if len(core) < 4:
                lake_hits[key] = []
            else:
                lake = r"(?:LAKE " + re.escape(core) + r"|" + re.escape(core) + r" (?:LAKE|RESERVOIR|DAM))\b"
                rx = re.compile(r"(?:^|(?:^|\s)" + AT_OR_BELOW + r"\s)(?:THE\s)?" + lake + NOT_AN_INLET)
                lake_hits[key] = list(full.index[full.str.contains(rx)])
        return lake_hits[key]

    # (c) candidates by name alone: gage on the named water body, in a state the impact is tagged to
    rows = []
    for iid, key, nm, st in zip(wb["impact_id"], wb["key"], wb["wb"], wb["states"].fillna("")):
        sts = set(st.split(";"))
        sites = by_key.get(key)
        if sites is None:                              # Lower Colorado River -> Colorado River
            short = re.sub(r"^(?:LOWER|UPPER|MIDDLE) ", "", key)
            sites = by_key.get(short, []) if short != key else []
        if not sites and re.search(r"\b(?:LAKE|RESERVOIR)\b", key):
            sites = lake_gages(key)
        for s in sites:
            if gstate[s] in sts:
                rows.append((iid, s, nm))
    nm = pd.DataFrame(rows, columns=["impact_id", "site_no", "matched_name"]).drop_duplicates(["impact_id", "site_no"])
    log(len(nm), "impact and gage pairs share a water body name within a tagged state")

    # (d) lakes and reservoirs of the crosswalk: the first gage below the dam, whatever its station name
    xw = pd.read_csv(REFERENCE / "reservoir_gages.csv", dtype={"site_no": str, "gnis_id": str, "nid_id": str})
    xw = xw[xw["site_no"].isin(gstate.index)].reset_index(drop=True)
    xw_states = [set(str(s).split(";")) for s in xw["states"].fillna("")]
    xw_size = (xw["lake_km2"].fillna(0) * 1e6 + xw["storage_acft"].fillna(0)).values       # lake area first, storage breaks ties
    xw_xy = gpd.GeoSeries(gpd.points_from_xy(xw["lon"], xw["lat"]), crs=4326).to_crs(cty.crs).values
    xw_reach = xw["lake_reach_km"].fillna(0).values

    def lake_km(iid, n):
        """Distance from the lake of row n to the reported area of an impact, 0 inside it, None for a statewide report."""
        geom = impact_area_geom(iid)
        return None if geom is None else max(0.0, shapely.distance(xw_xy[n], geom) / 1000 - xw_reach[n])
    # the names of each water body: its lake names (True) and the names of its dam (False)
    by_core, by_word, by_last = {}, {}, {}
    for n, (name, other) in enumerate(zip(xw["name"].fillna(""), xw["other_names"].fillna(""))):
        for x in [name] + other.split("; "):
            c, lake = lake_core(x), is_lake_name(x)
            if c:
                by_core.setdefault(c, {})[n] = by_core.get(c, {}).get(n, False) or lake
                by_word.setdefault(c.replace(" ", ""), {}).update(by_core[c])
                if lake:
                    by_last.setdefault(c.split()[-1], set()).add((c, n))
    xw_hits = {}

    def crosswalk_rows(key, sts):
        """Rows of the crosswalk for a lake named in a report, among the water bodies of the states it is tagged to.
        Three ways to carry the name, and the first that finds a water body is the only one used: a lake of that name
        (in one word or two: Big Horn Lake is Bighorn Lake); a dam of that name (Saluda Lake is the lake of that name, not Lake Murray behind Saluda Dam); a lake of that
        name with given names in front of it (Lake Lanier is Lake Sidney Lanier, Thurmond Lake is J. Strom Thurmond
        Reservoir), which is not tried when the name is a kind of feature (Canyon Lake is not Choke Canyon
        Reservoir, Lake Fork is not Williams Fork Reservoir)."""
        if key not in xw_hits:
            core = lake_core(key)
            ways = [[], [], []]
            if len(core) >= 4:
                same = by_core.get(core) or by_word.get(core.replace(" ", ""), {})
                ways[0] = sorted(n for n, lake in same.items() if lake)
                ways[1] = sorted(n for n, lake in same.items() if not lake)
                ways[2] = sorted({n for c, n in by_last.get(core.split()[-1], ()) if c != core and same_lake(c, core)
                                  and min(c, core, key=len) not in FEATURE_WORDS and not PLACE_WORDS & set(max(c, core, key=len).split())})
            xw_hits[key] = ways
        for rows_ in xw_hits[key]:
            hit = [n for n in rows_ if sts & xw_states[n]]
            if hit:
                return hit
        return []

    rows, far = [], []
    for iid, key, nm_, st in zip(wb["impact_id"], wb["key"], wb["wb"], wb["states"].fillna("")):
        if is_lake_name(key):
            for n in crosswalk_rows(key, set(st.split(";"))):
                km = lake_km(iid, n)
                # namesake guard: the lake is at the reported place, or the report is statewide
                if km is None or km <= L["lake_km"]:
                    rows.append((iid, xw["site_no"].iat[n], nm_, xw["waterbody_id"].iat[n], xw_size[n]))
                else:
                    far.append((iid, nm_, xw["name"].iat[n], xw["waterbody_id"].iat[n], xw["site_no"].iat[n], round(km, 1)))
    far = pd.DataFrame(far, columns=["impact_id", "lake_name", "crosswalk_name", "waterbody_id", "site_no", "lake_km"])
    far.to_parquet(INTERIM / "lake_matches_too_far.parquet", index=False)
    log(len(far), "impact and gage pairs set aside: the lake of that name is more than", L["lake_km"], "km from the reported place,",
        far["impact_id"].nunique(), "reports")
    res = pd.DataFrame(rows, columns=["impact_id", "site_no", "lake_name", "waterbody_id", "lake_size"])
    res = res.sort_values("lake_size", ascending=False).drop_duplicates(["impact_id", "site_no"])
    log(len(res), "impact and gage pairs through a named lake or reservoir of the crosswalk,", res["impact_id"].nunique(), "reports")

    # ---------------- assemble the candidates
    k = ["impact_id", "site_no"]
    cand = a.merge(b, on=k, how="outer").merge(nm, on=k, how="outer").merge(res, on=k, how="outer")
    cand["overlap_km2"] = cand["overlap_km2"].fillna(0.0)
    cand["n_cities_in_basin"] = cand["n_cities_in_basin"].fillna(0).astype(int)
    cand["station_match"] = cand["matched_name"].notna()                  # the name is in the station name
    cand["reservoir"] = cand["waterbody_id"].notna()                      # the name is a lake of the crosswalk
    cand["name_match"] = cand["station_match"] | cand["reservoir"]
    g = gages.set_index("site_no")
    cand["basin_km2"] = g.loc[cand["site_no"], "basin_km2"].values
    cand["basin_frac"] = (cand["overlap_km2"] / cand["basin_km2"]).clip(upper=1.0)
    cand["impact_frac"] = (cand["overlap_km2"] / cand["impact_id"].map(imp_area)).clip(upper=1.0).fillna(0.0)
    cand["n_counties"] = cand["impact_id"].map(n_cty).fillna(0).astype(int).values
    cand["n_cities"] = cand["impact_id"].map(n_city).fillna(0).astype(int).values
    # gage inside a tagged county
    pcs = set(zip(pc["impact_id"], pc["county_fips"]))
    gcounty = g.loc[cand["site_no"], "county_fips"].values
    cand["gage_in_county"] = [(i, c) in pcs for i, c in zip(cand["impact_id"], gcounty)]

    # distance from the gage to the reported area, only where a name matches and the gage is outside the counties
    need = cand["name_match"] & ~cand["gage_in_county"]
    dist = np.full(len(cand), np.nan)
    idx = np.where(need.values)[0]
    for n, i in enumerate(idx):
        geom = impact_area_geom(cand["impact_id"].iat[i])
        if geom is not None:
            s = cand["site_no"].iat[i]
            dist[i] = shapely.distance(shapely.Point(gx.at[s, "x"], gx.at[s, "y"]), geom) / 1000
    cand["area_dist_km"] = dist
    cand.loc[cand["gage_in_county"], "area_dist_km"] = 0.0
    cand["city_dist_km"] = cand["city_dist_km"].astype(float)
    near_city = cand["city_dist_km"] <= L["near_km"]

    # ---------------- classes
    in_area = cand["gage_in_county"] | near_city | (cand["area_dist_km"] <= 0.5)
    d_area = cand["area_dist_km"].fillna(np.inf).clip(upper=cand["city_dist_km"].fillna(np.inf))
    drains = (cand["overlap_km2"] > 0) | (cand["n_cities_in_basin"] > 0)       # the reported area drains to the gage
    no_place = (cand["n_counties"] == 0) & (cand["n_cities"] == 0)

    def abc(named_here, near):
        c = pd.Series("", index=cand.index)
        c[named_here & in_area] = "A"
        c[named_here & ~in_area & near] = "B"
        c[named_here & no_place] = "C"
        return c
    # through the station name: the reported area drains to the gage, or the gage is a short way upstream
    cls = abc(cand["station_match"], (drains & (d_area <= L["downstream_km"])) | (~drains & (d_area <= L["upstream_km"])))
    # through the crosswalk: the gage below the named lake, in either direction
    cls_lake = abc(cand["reservoir"], d_area <= L["reservoir_km"])
    # several lakes of one name can qualify for a report (Clear Lake, Bear Creek Reservoir): keep one, the best class
    # first, then the nearest, then the largest
    r = cand.loc[cls_lake != "", ["impact_id", "lake_name", "waterbody_id", "lake_size"]].assign(cls=cls_lake, d=d_area)
    r = r.sort_values(["cls", "d", "lake_size"], ascending=[True, True, False])
    one = r.drop_duplicates(["impact_id", "lake_name"])[["impact_id", "lake_name", "waterbody_id"]].assign(kept=True)
    kept = cand[["impact_id", "lake_name", "waterbody_id"]].merge(one, on=["impact_id", "lake_name", "waterbody_id"], how="left")["kept"]
    cand["reservoir"] = (cls_lake != "") & kept.notna().values
    cls = cls.where(~cand["reservoir"], cls_lake)                         # never weaker than the station name gives: the limits are wider
    cand.loc[~cand["reservoir"], "waterbody_id"] = None
    # the names the link rests on: the river of the station name, the lake of the crosswalk, or both
    both = cand["station_match"] & cand["reservoir"] & (cand["matched_name"] != cand["lake_name"])
    cand.loc[both, "matched_name"] = cand.loc[both, "matched_name"] + "; " + cand.loc[both, "lake_name"]
    cand["matched_name"] = cand["matched_name"].fillna(cand["lake_name"].where(cand["reservoir"]))
    cand["name_match"] = cand["station_match"] | cand["reservoir"]
    isA, isB, isC = cls == "A", cls == "B", cls == "C"
    named = set(cand.loc[isA | isB | isC, "impact_id"])
    free = ~cand["impact_id"].isin(named) & ~cand["name_match"]
    # the report names a water body, and no gage could be found on it: its links rest on geography and point to
    # other streams than the one reported (a lake level report read at the creeks of the same county)
    names_one = imp.set_index("impact_id")["waterbodies"].fillna("").str.strip().ne("")
    elsewhere = cand["impact_id"].map(names_one).fillna(False).astype(bool)
    local_county = (cand["n_counties"].between(1, L["local_max_counties"])) & cand["gage_in_county"] & (cand["basin_frac"] >= L["local_min_basin_frac"])
    local_city = (cand["n_counties"] == 0) & (cand["n_cities_in_basin"] > 0) & near_city
    # a city report with counties as well: the city sits in the basin and the gage is close
    local_mixed = (cand["n_counties"].between(1, L["local_max_counties"])) & (cand["n_cities_in_basin"] > 0) & near_city
    local = local_county | local_city | local_mixed
    regional = ~local & cand["n_counties"].between(1, L["regional_max_counties"]) & (cand["basin_frac"] >= L["regional_min_basin_frac"])
    cls[free & ~elsewhere & local] = "D"
    cls[free & ~elsewhere & regional] = "E"
    cls[free & elsewhere & (local | regional)] = "F"
    cand["link_class"] = cls
    cand["local"] = local
    links = cand[cand["link_class"] != ""].copy()
    geo = links["link_class"].isin(["D", "E", "F"])
    links["relation"] = np.where((links["link_class"] == "A") | (geo & links["local"]), "within",
                         np.where(links["link_class"] == "C", "statewide",
                         np.where(geo, "basin inside area",
                         np.where((links["overlap_km2"] > 0) | (links["n_cities_in_basin"] > 0), "downstream", "upstream"))))
    links.loc[links["reservoir"], "relation"] = "below the named lake or reservoir"
    links["matched_name"] = links["matched_name"].fillna("")
    links["waterbody_id"] = links["waterbody_id"].fillna("")
    links["dist_km"] = links[["area_dist_km", "city_dist_km"]].min(axis=1).round(1)
    links = links[["impact_id", "site_no", "link_class", "relation", "name_match", "matched_name", "waterbody_id", "gage_in_county",
                   "n_cities_in_basin", "dist_km", "overlap_km2", "basin_frac", "impact_frac", "n_counties", "n_cities"]]
    links = links.sort_values(["site_no", "impact_id"]).reset_index(drop=True)
    links.to_parquet(INTERIM / "links.parquet", index=False)

    # which impacts name a stream, and whether a gage carries that name
    imp["names_stream"] = imp["waterbodies"].fillna("").map(lambda s: any(is_stream_name(x) for x in s.split("; ") if x))
    imp["n_links"] = imp["impact_id"].map(links.groupby("impact_id").size()).fillna(0).astype(int)
    best = links.groupby("impact_id")["link_class"].min()
    imp["best_link"] = imp["impact_id"].map(best).fillna("")
    imp.to_parquet(INTERIM / "impacts_linked.parquet", index=False)

    log()
    log(f"{len(links):,} links, {links['impact_id'].nunique():,} of {len(imp):,} impacts linked, {links['site_no'].nunique():,} gages")
    log(links["link_class"].value_counts().sort_index().to_string())
    log("relation:", links["relation"].value_counts().to_dict())
    lake = links[links["waterbody_id"] != ""]
    log(f"through the lake and reservoir crosswalk: {len(lake):,} links, {lake['impact_id'].nunique():,} reports, "
        f"{lake['site_no'].nunique():,} gages, {lake['waterbody_id'].nunique():,} water bodies; class", lake["link_class"].value_counts().sort_index().to_dict())
    log("gages by best link:", links.groupby("site_no")["link_class"].min().value_counts().sort_index().to_dict())
    log("impacts by best link:", imp["best_link"].replace("", "none").value_counts().sort_index().to_dict())
    log("unlinked by level:", imp.loc[imp["n_links"] == 0, "levels"].value_counts().head(6).to_dict())
    log("links per impact (median, p90, max):", links.groupby("impact_id").size().describe()[["50%", "max"]].to_dict(),
        links.groupby("impact_id").size().quantile(0.9))


if __name__ == "__main__":
    main()
