"""Step 9. Files the interface reads (assets/data). Static, no server code.

  catalogue.js        var RIFFLE = {meta, sectors, classes, gages, impacts, episodes}: everything the filters need,
                      with the 7Q10 and 7Q2 of each gage and the lowest 7-day flow of each episode
  gage/<site>.json    fetched on click: daily USGS flow inside the episode windows, day-of-year thresholds, weekly
                      Drought Monitor level of the basin and, once extracted, the NWM v3.0 retrospective
  basin/<site>.json   fetched on click: basin outline (GeoJSON geometry)
  text/<n>.json       fetched on click: description, sources and places of 100 reports per file

Flows are stored as unsigned 16 bit integers on a log scale (0 missing, 1 zero flow, otherwise
2 + round((log10(cfs) - LO) / (HI - LO) * 65533)), base64, little endian: 0.03 percent resolution.
"""
import base64
import json
import shutil
import sys
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely

from common import CFG, ROOT, INTERIM, FLOWS, SITE_DATA, CATEGORIES, SECTOR_LABEL, SECTOR_CODE, CLASS_LABEL, CLASS_CODE, log
import flowlib as fl
import nwm_ingest

EPOCH = pd.Timestamp("2000-01-01")
LO, HI = -3.0, 6.5
REG = {"Reference (GAGES-II Ref)": 0, "Not in GAGES-II, minimal regulation evidence": 1,
       "Non-reference, minimal regulation evidence": 1, "Moderately influenced": 2, "Regulated (strong evidence)": 3}
CLASSES = list(CLASS_LABEL)
LINKS = "ABCDEF"               # link classes; a link through the lake and reservoir crosswalk keeps its class A, B or C


def day(t):
    return None if pd.isna(t) else int((pd.Timestamp(t).normalize() - EPOCH).days)


def enc(values):
    v = np.asarray(values, dtype=float)
    out = np.zeros(len(v), dtype="<u2")
    pos = v > 0
    out[pos] = np.clip(2 + np.rint((np.log10(v[pos]) - LO) / (HI - LO) * 65533), 2, 65535).astype("<u2")
    out[v <= 0] = 1
    out[np.isnan(v)] = 0
    return base64.b64encode(out.tobytes()).decode("ascii")


def num(x, nd=1):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) or pd.isna(x) else round(float(x), nd)


def sg(x, n=4):
    """n significant digits, so that the flows of the smallest streams keep their value."""
    return None if x is None or pd.isna(x) else float(f"{float(x):.{n}g}")


def txt(x):
    return x if isinstance(x, str) else ""


def dump(obj, f):
    with open(f, "w", encoding="utf-8") as h:
        json.dump(obj, h, separators=(",", ":"), ensure_ascii=False)


def round_coords(c, nd):
    if isinstance(c[0], (int, float)):
        return [round(c[0], nd), round(c[1], nd)]
    return [round_coords(x, nd) for x in c]


def basins():
    out = SITE_DATA / "basin"
    web = gpd.read_parquet(INTERIM / "basins_web.parquet")
    geom = web.geometry.values
    b = shapely.bounds(geom)
    diag = np.hypot(b[:, 2] - b[:, 0], b[:, 3] - b[:, 1])
    simp = shapely.simplify(geom, np.maximum(diag / 400, 0.0004), preserve_topology=True)
    total = 0
    for site, g, d in zip(web["site_no"], simp, diag):
        parts = list(g.geoms) if g.geom_type in ("MultiPolygon", "GeometryCollection") else [g]
        parts = [p for p in parts if p.geom_type == "Polygon" and not p.is_empty]
        if not parts:
            continue
        amax = max(p.area for p in parts)
        parts = [p for p in parts if p.area >= 0.01 * amax]            # slivers left by the catchment dissolve
        nd = 3 if d > 3 else 4
        coords = [[round_coords(list(r.coords), nd) for r in [p.exterior] + [i for i in p.interiors if shapely.Polygon(i).area >= 0.01 * amax]] for p in parts]
        gj = {"type": "MultiPolygon", "coordinates": coords}
        s = json.dumps(gj, separators=(",", ":"))
        total += len(s)
        (out / f"{site}.json").write_text(s)
    log(f"basin outlines: {len(web):,} files, {total / 1e6:.1f} MB")


def main():
    ep = pd.read_parquet(INTERIM / "episodes.parquet")
    links = pd.read_parquet(INTERIM / "links_flow.parquet")
    imp = pd.read_parquet(INTERIM / "impacts_final.parquet")
    g = pd.read_parquet(INTERIM / "gages_final.parquet")
    places = pd.read_parquet(INTERIM / "places.parquet")
    thr = pd.read_parquet(INTERIM / "flow_thresholds.parquet")
    u = np.load(INTERIM / "usdm_basin.npz", allow_pickle=False)
    weeks = pd.to_datetime(u["weeks"])
    assert (np.diff(weeks.values).astype("timedelta64[D]").astype(int) == 7).all(), "Drought Monitor maps are not 7 days apart"
    usites = {s: i for i, s in enumerate(u["sites"])}
    have_nwm = nwm_ingest.available()

    # ---------------- gages (all 8,175: the basins the method can be applied to)
    g = g.sort_values("site_no").reset_index(drop=True)
    gi = {s: i for i, s in enumerate(g["site_no"])}
    status = {"ok": 1, "short record": 2}
    grow = [[r.site_no, r.station_name, r.state, round(r.lat, 4), round(r.lon, 4), num(r.basin_km2, 1), REG.get(r.regulation_class_final, 1),
             num(r.record_years, 0), None if pd.isna(r.nwm_feature_id) else int(r.nwm_feature_id), status.get(r.flow_status, 0),
             int(bool(r.nwm_retro_extracted)), r.huc8 if isinstance(r.huc8, str) else "",
             sg(r.q7q10_cfs), sg(r.q7q2_cfs), None if pd.isna(r.nq_years) else int(r.nq_years)]      # 7Q10, 7Q2 (cfs), climatic years behind them
            for r in g.itertuples(index=False)]

    # ---------------- impacts (the linked ones; the full inventory is the Level 1 csv)
    imp = imp[imp["n_links"] > 0].sort_values(["start_date", "impact_id"]).reset_index(drop=True)
    ii = {s: i for i, s in enumerate(imp["impact_id"])}
    conf = {"high": 0, "medium": 1, "low": 2}

    def mask(flags):
        return int(sum(1 << k for k, f in enumerate(flags) if f))
    irow = []
    for r in imp.itertuples(index=False):
        cl = set(str(r.classes).split(";"))
        irow.append([r.impact_id, day(r.start_date), int(r.tier), conf[r.confidence],
                     mask([getattr(r, c) == 1 for c in CATEGORIES]), mask([c in cl for c in CLASSES]),
                     int(r.usdm_dom) if pd.notna(r.usdm_dom) else -1, int(r.n_counties), txt(r.states),
                     txt(r.title_clean)[:200], txt(r.waterbodies)])

    # ---------------- episodes
    ep = ep.sort_values(["first_report", "site_no"]).reset_index(drop=True)
    erow = []
    # links that go through the lake and reservoir crosswalk: the gage is the first one below the named lake
    below_lake = set(map(tuple, links.loc[links["waterbody_id"].fillna("") != "", ["impact_id", "site_no"]].values))
    for r in ep.itertuples(index=False):
        L, K = [], []
        for n, (a, c) in enumerate(zip(r.impact_ids.split(";"), r.link_of_impact.split(";"))):
            L += [ii[a], LINKS.index(c)]
            if (a, r.site_no) in below_lake:
                K.append(n)
        nwm = None
        if have_nwm and r.nwm_days > 0:
            nwm = [num(r.nwm_pct7_min), int(r.nwm_flow_level), num(r.nwm_kge_inv_window, 2), num(r.nwm_bias_pct_window, 0), int(r.nwm_days),
                   num(r.nwm_kge_window, 2)]      # [2] KGE on inverse flow (low flows), [5] KGE on flow
        erow.append([gi[r.site_no], day(r.first_report), day(r.last_report), day(r.window_start), day(r.window_end),
                     day(r.spell_start), day(r.spell_end), int(r.spell_days_below), num(r.pct7_first_report), num(r.pct7_min),
                     int(r.flow_level), int(r.usdm_first_report), int(r.usdm_peak), int(r.dsci_peak), int(r.condition),
                     int(round(r.usgs_coverage * 100)), int(round(r.nwm_retro_coverage * 100)), L, nwm, K,
                     sg(r.q7_min_cfs), int(r.reached_7q2), int(r.reached_7q10)])      # lowest 7-day flow (cfs); 1 reached, 0 not, -1 not testable

    meta = {"name": CFG["name"], "long_name": CFG["long_name"], "version": CFG["version"],
            "built": pd.Timestamp.today().strftime("%Y-%m-%d"), "epoch": "2000-01-01", "enc": {"lo": LO, "hi": HI},
            "week0": day(weeks[0]), "n_weeks": len(weeks), "last_map": weeks[-1].strftime("%Y-%m-%d"),
            "qs": list(fl.QS), "n_reports_all": int(len(pd.read_parquet(INTERIM / "impacts_final.parquet"))),
            "n_reports": len(imp), "n_links": int(len(links)), "n_episodes": len(ep), "n_basins": int(ep["site_no"].nunique()),
            "n_gages_all": len(g), "years": [int(ep["first_report"].dt.year.min()), int(ep["last_report"].dt.year.max())],
            "nwm": {"available": bool(have_nwm), "n_gages": int(g["nwm_retro_extracted"].sum()),
                    "retro_start": CFG["nwm"]["retro_start"], "retro_end": CFG["nwm"]["retro_end"], "zarr": CFG["nwm"]["retro_zarr"]},
            "cfg": {"link": CFG["link"], "flow": CFG["flow"], "episode": CFG["episode"],
                    "reservoir": {k: v for k, v in CFG["reservoir"].items() if not isinstance(v, str)}}}
    cat = {"meta": meta,
           "sectors": [[SECTOR_CODE[c], SECTOR_LABEL[c]] for c in CATEGORIES],
           "classes": [[CLASS_CODE[c], CLASS_LABEL[c]] for c in CLASSES],
           "gages": {"fields": ["site", "name", "state", "lat", "lon", "km2", "reg", "years", "reach", "flow", "nwm", "huc8", "q10", "q2", "nqy"], "rows": grow},
           "impacts": {"fields": ["id", "day", "tier", "conf", "sectors", "classes", "usdm", "ncounty", "states", "title", "waters"], "rows": irow},
           "episodes": {"fields": ["g", "d0", "d1", "w0", "w1", "s0", "s1", "sdays", "p0", "pmin", "flow", "u0", "upeak", "dsci", "cond",
                                   "cov", "retro", "links", "nwm", "lake", "q7", "r2", "r10"], "rows": erow}}
    with open(SITE_DATA / "catalogue.js", "w", encoding="utf-8") as h:
        h.write("var RIFFLE=")
        json.dump(cat, h, separators=(",", ":"), ensure_ascii=False)
        h.write(";\n")
    log(f"catalogue.js: {(SITE_DATA / 'catalogue.js').stat().st_size / 1e6:.1f} MB, {len(erow):,} episodes, {len(irow):,} reports, {len(grow):,} gages")

    # headline numbers for the landing and method pages (small, so those pages do not load the whole catalogue)
    cat_g = g[g["n_episodes"] > 0]
    lk = links[links["waterbody_id"].fillna("") != ""]
    low = ep["flow_level"] >= 2                     # F1 to F4: 7-day flow at or below the 20th percentile
    nq = {"gages": int(cat_g["q7q10_cfs"].notna().sum()), "zero10": int((cat_g["q7q10_cfs"] == 0).sum()), "zero2": int((cat_g["q7q2_cfs"] == 0).sum())}
    for k, c in (("10", "reached_7q10"), ("2", "reached_7q2")):
        nq.update({"tested" + k: int((ep[c] >= 0).sum()), "reached" + k: int((ep[c] == 1).sum()),
                   "low_tested" + k: int(((ep[c] >= 0) & low).sum()), "low_reached" + k: int(((ep[c] == 1) & low).sum())})
    summary = {"condition": {str(int(k)): int(v) for k, v in ep["condition"].value_counts().items()},
               "link_class": {str(k): int(v) for k, v in links["link_class"].value_counts().items()},
               "episode_best_link": {str(k): int(v) for k, v in ep["best_link"].value_counts().items()},
               "lake_links": {"links": int(len(lk)), "reports": int(lk["impact_id"].nunique()), "gages": int(lk["site_no"].nunique()),
                              "water_bodies": int(lk["waterbody_id"].nunique())},
               "report_usdm": {str(int(k)): int(v) for k, v in imp["usdm_dom"].fillna(-1).value_counts().items()},
               "report_tier": {str(int(k)): int(v) for k, v in imp["tier"].value_counts().items()},
               "gages_with_flow": int(cat_g["flow_status"].isin(["ok", "short record"]).sum()),
               "gages_with_percentiles": int((cat_g["flow_status"] == "ok").sum()),
               "episodes_in_retro": int((ep["nwm_retro_coverage"] >= 0.999).sum()), "nq": nq}
    with open(SITE_DATA / "meta.js", "w", encoding="utf-8") as h:
        h.write("var RIFFLE_META=")
        json.dump({**meta, "summary": summary}, h, separators=(",", ":"))
        h.write(";\n")

    # ---------------- report text and places, 100 per file
    tdir = SITE_DATA / "text"
    if tdir.exists():
        shutil.rmtree(tdir)
    tdir.mkdir()
    pl = places[places["impact_id"].isin(ii)]
    cty = pl[(pl["impact_level"] == "County") & pl["county_fips"].notna()].groupby("impact_id")["county_fips"].apply(lambda s: sorted(set(s)))
    cit = pl[(pl["impact_level"] == "City") & pl["city_latitude"].notna()]
    cit = {k: [[round(float(a), 3), round(float(b), 3), n] for a, b, n in zip(d["city_latitude"], d["city_longitude"], d["city_name"])]
           for k, d in cit.groupby("impact_id")}
    for k in range(0, len(imp), 100):
        chunk = []
        for r in imp.iloc[k:k + 100].itertuples(index=False):
            chunk.append({"d": txt(r.description), "s": txt(r.report_sources)[:1200], "e": day(r.end_date),
                          "k": txt(r.end_date_known), "c": cty.get(r.impact_id, []), "p": cit.get(r.impact_id, []),
                          "q": "; ".join(x for x in (r.flow_cfs_text, r.percent_of_normal_text, r.stage_text, r.record_low_text) if isinstance(x, str) and x)})
        dump(chunk, tdir / f"{k // 100}.json")
    log("report text:", len(list(tdir.glob('*.json'))), "files")

    # ---------------- one file per catalogue gage
    gdir = SITE_DATA / "gage"
    for f in gdir.glob("*.json"):
        f.unlink()
    tgroups = {s: d for s, d in thr.groupby("site_no")}
    stats = g.set_index("site_no")
    total = 0
    for n, (site, E) in enumerate(ep.groupby("site_no")):
        f = FLOWS / "pct" / f"{site}.parquet"
        obj = {"site": site, "ref": stats.at[site, "percentile_reference"] if isinstance(stats.at[site, "percentile_reference"], str) else "",
               "refYears": num(stats.at[site, "reference_years"]), "u": [], "n": None, "thr": None, "usdm": None}
        # merge the episode windows of this gage
        wins = sorted(zip(E["window_start"], E["window_end"]))
        merged = [list(wins[0])]
        for a, b in wins[1:]:
            if a <= merged[-1][1] + pd.Timedelta(days=30):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        if f.exists():
            d = pd.read_parquet(f).set_index("date")
            for a, b in merged:
                idx = pd.date_range(a, b, freq="D")
                obj["u"].append([day(a), enc(d["q_cfs"].reindex(idx).values)])
            if "nwm_cfs" in d:
                obj["n"] = [[day(a), enc(d["nwm_cfs"].reindex(pd.date_range(a, b, freq="D")).values)] for a, b in merged]
        if site in tgroups:
            t = tgroups[site].sort_values("doy")[[f"q{p}" for p in fl.QS]].values
            obj["thr"] = enc(t.ravel())
        if site in usites:
            obj["usdm"] = "".join(map(str, u["dom"][usites[site]]))
        s = json.dumps(obj, separators=(",", ":"))
        total += len(s)
        (gdir / f"{site}.json").write_text(s)
        if n % 1000 == 0:
            log(f"  {n} gage files")
    log(f"gage files: {ep['site_no'].nunique():,}, {total / 1e6:.1f} MB")

    if "--no-basins" not in sys.argv:
        basins()


if __name__ == "__main__":
    main()
