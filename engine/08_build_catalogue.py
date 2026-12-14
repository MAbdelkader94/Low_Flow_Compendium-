"""Step 8. The catalogue: reports, links and basin episodes, each with its flow and Drought Monitor condition.

Level 1  catalogue/RIFFLE_L1_impacts.csv    what was reported: one row per river-related impact report
Level 2  catalogue/RIFFLE_L2_links.csv      where it can be observed: one row per report and gaged basin, with the link
                                            evidence, the 7-day flow percentile at the gage and the Drought Monitor level
Level 3  catalogue/RIFFLE_L3_episodes.csv   what can be evaluated: one row per basin episode (reports at one gage closer
                                            than episode.gap_days), with the low-flow spell around it, the data window
                                            and, once the retrospective is extracted, the NWM v3.0 result
         catalogue/RIFFLE_gages.csv         the basins
         catalogue/DATA_DICTIONARY.csv

Each episode also carries its lowest 7-day flow in cfs and whether that flow reached the 7Q2 and the 7Q10 of the gage
(step 7): the annual statistics of state low-flow reports, next to the percentile for the time of year.

Condition of an episode (the answer to "was the river low, and was it called a drought"):
  low flow and drought            lowest 7-day percentile <= 20 and Drought Monitor majority level D1 or worse
  low flow, no drought            lowest 7-day percentile <= 20, Drought Monitor not dry or D0
  drought, flow not low           percentile above 20, Drought Monitor D1 or worse
  neither                         percentile above 20, Drought Monitor not dry or D0
  no flow record                  the gage has no usable percentile on those dates
"""
import numpy as np
import pandas as pd

from common import CFG, INTERIM, FLOWS, CATALOGUE, CATEGORIES, SECTOR_LABEL, log
import flowlib as fl
import data_dictionary

E = CFG["episode"]
# "not dry" is the Drought Monitor class None. The text None is avoided on purpose: pandas reads it as a missing value.
USDM_LAB = {-1: "", 0: "not dry", 1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4"}
FLOW_LAB = {-1: "", 0: "not low", 1: "F0", 2: "F1", 3: "F2", 4: "F3", 5: "F4"}
COND = {0: "no flow record", 1: "low flow and drought", 2: "low flow, no drought", 3: "drought, flow not low", 4: "neither"}
REACHED = {-1: "", 0: "no", 1: "yes"}
NQ = ["q7q10_cfs", "q7q2_cfs", "nq_years", "nq_first_year", "nq_last_year", "nq_zero_years"]
TODAY = pd.Timestamp.today().normalize()
RETRO0, RETRO1 = pd.Timestamp(CFG["nwm"]["retro_start"]), pd.Timestamp(CFG["nwm"]["retro_end"])


def condition(pct_min, usdm_peak):
    if np.isnan(pct_min):
        return 0
    low, dr = pct_min <= 20, usdm_peak >= 2
    return 1 if (low and dr) else 2 if low else 3 if dr else 4


def sig(s, n=4):
    """A Series rounded to n significant digits: keeps the flows of the smallest streams."""
    return s.map(lambda x: x if pd.isna(x) else float(f"{x:.{n}g}"))


def main():
    imp = pd.read_parquet(INTERIM / "impacts_linked.parquet").merge(pd.read_parquet(INTERIM / "impacts_usdm.parquet"), on="impact_id", how="left")
    links = pd.read_parquet(INTERIM / "links.parquet")
    gages = pd.read_parquet(INTERIM / "gages.parquet")
    stats = pd.read_parquet(INTERIM / "flow_gage_stats.parquet").set_index("site_no")
    # a data window cannot run past the last day of the downloaded flow record (the day step 5 was run), so that
    # building again later from the same downloads gives the same windows
    last_flow = pd.to_datetime(stats["last"]).max()
    asof = min(TODAY, last_flow) if pd.notna(last_flow) else TODAY
    spells = pd.read_parquet(INTERIM / "flow_spells.parquet")
    u = np.load(INTERIM / "usdm_basin.npz", allow_pickle=False)
    usites = {s: i for i, s in enumerate(u["sites"])}
    weeks = u["weeks"].astype("datetime64[D]")
    dom, dsci = u["dom"], u["dsci"]

    imp["start"] = imp["start_date"].dt.normalize()
    links = links.merge(imp[["impact_id", "start"]], on="impact_id")
    sp_groups = {s: d for s, d in spells.groupby("site_no")}
    feat = gages.set_index("site_no")["nwm_feature_id"]

    link_rows, ep_rows = [], []
    for n, (site, L) in enumerate(links.groupby("site_no", sort=True)):
        L = L.sort_values("start")
        f = FLOWS / "pct" / f"{site}.parquet"
        have = f.exists() and stats.at[site, "status"] == "ok" if site in stats.index else False
        if f.exists():
            d = pd.read_parquet(f).set_index("date")
            pct = d["pct7"] if have else pd.Series(np.nan, index=d.index)
            q = d["q_cfs"]
            q7 = q.rolling(7, min_periods=5).mean()          # the 7-day flow of step 7
            npct = d["nwm_pct7"] if "nwm_pct7" in d else None
            nq = d["nwm_cfs"] if "nwm_cfs" in d else None
        else:
            pct = q = q7 = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
            npct = nq = None
        s10, s2 = (stats.at[site, "q7q10_cfs"], stats.at[site, "q7q2_cfs"]) if site in stats.index else (np.nan, np.nan)
        ui = usites.get(site)

        def usdm_at(t0, t1):
            """Majority level on t1, peak level and peak DSCI between t0 and t1."""
            if ui is None:
                return -1, -1, -1
            j1 = np.searchsorted(weeks, np.datetime64(t1, "D"), side="right") - 1
            j0 = max(np.searchsorted(weeks, np.datetime64(t0, "D"), side="right") - 1, 0)
            if j1 < 0:
                return -1, -1, -1
            return int(dom[ui, j1]), int(dom[ui, j0:j1 + 1].max()), int(dsci[ui, j0:j1 + 1].max())

        def window_min(series, t0, t1):
            if series is None or not len(series):
                return np.nan
            w = series.loc[t0:t1]
            return float(w.min()) if w.notna().any() else np.nan

        def at(series, t):
            if series is None or not len(series):
                return np.nan
            w = series.loc[t - pd.Timedelta(days=3):t + pd.Timedelta(days=3)].dropna()
            if not len(w):
                return np.nan
            return float(w.iloc[np.argmin(np.abs((w.index - t).days))])

        # ---- level 2: every report at this gage
        for r in L.itertuples(index=False):
            t = r.start
            t30, t90 = t - pd.Timedelta(days=30), t - pd.Timedelta(days=90)
            w90 = pct.loc[t90:t] if len(pct) else pct
            ud, up, us = usdm_at(t30, t)
            link_rows.append({
                "impact_id": r.impact_id, "site_no": site, "flow_cfs_report": at(q, t), "pct7_report": at(pct, t),
                "pct7_min30": window_min(pct, t30, t), "days_below_p20_prior90": int((w90 < 20).sum()) if len(w90) else np.nan,
                "usdm_basin": ud, "usdm_basin_peak30": up, "dsci_basin_peak30": us,
                "nwm_pct7_report": at(npct, t), "nwm_pct7_min30": window_min(npct, t30, t)})

        # ---- level 3: episodes (reports closer than gap_days)
        starts = L["start"].values
        brk = np.concatenate([[True], np.diff(starts) > np.timedelta64(E["gap_days"], "D")])
        ep_no = np.cumsum(brk)
        S = sp_groups.get(site)
        for k in np.unique(ep_no):
            Lk = L[ep_no == k]
            first, last = Lk["start"].min(), Lk["start"].max()
            t30 = first - pd.Timedelta(days=30)
            sp_start = sp_end = pd.NaT
            sp_below, sp_min = 0, np.nan
            if S is not None:
                hit = S[(S["end"] >= first - pd.Timedelta(days=90)) & (S["start"] <= last + pd.Timedelta(days=30))]
                if len(hit):
                    sp_start, sp_end = hit["start"].min(), hit["end"].max()
                    sp_below, sp_min = int(hit["days_below"].sum()), float(hit["min_pct"].min())
            w0 = min(first - pd.Timedelta(days=E["lead_days"]), (sp_start - pd.Timedelta(days=30)) if pd.notna(sp_start) else first)
            w1 = max(last + pd.Timedelta(days=E["tail_days"]), (sp_end + pd.Timedelta(days=30)) if pd.notna(sp_end) else last)
            w0 = max(w0, pd.Timestamp(CFG["flow"]["start"]))
            w1 = min(w1, asof)
            ndays = (w1 - w0).days + 1
            pmin = window_min(pct, t30, last)
            q7m = window_min(q7, t30, last)
            ud, up, us = usdm_at(t30, last)
            ufirst = usdm_at(first, first)[0]
            cov = float(q.loc[w0:w1].notna().sum() / ndays) if len(q) else 0.0
            has_reach = pd.notna(feat.get(site))
            r0, r1 = max(w0, RETRO0), min(w1, RETRO1)
            retro = max((r1 - r0).days + 1, 0) / ndays if has_reach else 0.0
            row = {"episode_id": f"{site}-{first:%Y%m%d}", "site_no": site, "first_report": first, "last_report": last,
                   "n_reports": Lk["impact_id"].nunique(), "best_link": Lk["link_class"].min(),
                   "link_classes": "".join(sorted(set(Lk["link_class"]))),
                   "spell_start": sp_start, "spell_end": sp_end, "spell_days_below": sp_below, "spell_min_pct7": sp_min,
                   "pct7_first_report": at(pct, first), "pct7_min": pmin, "flow_level": int(fl.flow_level(pmin)),
                   "q7_min_cfs": q7m, "reached_7q2": fl.reached(q7m, s2), "reached_7q10": fl.reached(q7m, s10),
                   "usdm_first_report": ufirst, "usdm_peak": up, "dsci_peak": us, "condition": condition(pmin, up),
                   "window_start": w0, "window_end": w1, "window_days": ndays, "usgs_coverage": round(cov, 3),
                   "nwm_retro_coverage": round(retro, 3), "impact_ids": ";".join(Lk["impact_id"].astype(str)),
                   "link_of_impact": ";".join(Lk["link_class"]),
                   "nwm_pct7_min": np.nan, "nwm_flow_level": -1, "nwm_kge_window": np.nan, "nwm_kge_inv_window": np.nan,
                   "nwm_bias_pct_window": np.nan, "nwm_days": 0}
            if nq is not None:
                both = pd.DataFrame({"o": q.loc[w0:w1], "s": nq.loc[w0:w1]}).dropna()
                row["nwm_pct7_min"] = window_min(npct, t30, last)
                row["nwm_flow_level"] = int(fl.flow_level(row["nwm_pct7_min"]))
                row["nwm_days"] = len(both)
                if len(both) >= 30:
                    row["nwm_kge_window"] = fl.kge(both["s"].values, both["o"].values)
                    row["nwm_kge_inv_window"] = fl.kge_inverse(both["s"].values, both["o"].values)
                    row["nwm_bias_pct_window"] = float((both["s"].mean() / both["o"].mean() - 1) * 100) if both["o"].mean() > 0 else np.nan
            ep_rows.append(row)
        if n % 1000 == 0:
            log(f"  {n} gages")

    lm = pd.DataFrame(link_rows)
    links = links.merge(lm, on=["impact_id", "site_no"])
    ep = pd.DataFrame(ep_rows)

    # ---------------- sectors, classes and tiers of an episode come from its reports
    sec = imp.set_index("impact_id")[CATEGORIES]
    icls = imp.set_index("impact_id")["classes"]
    itier = imp.set_index("impact_id")["tier"]
    iconf = imp.set_index("impact_id")["confidence"].map({"high": 0, "medium": 1, "low": 2})
    ids = ep["impact_ids"].str.split(";")
    ep["sectors"] = [";".join(SECTOR_LABEL[c] for c in CATEGORIES if sec.loc[i, c].any()) for i in ids]
    ep["impact_classes"] = [";".join(sorted({x for v in icls.loc[i] for x in str(v).split(";") if x})) for i in ids]
    ep["tier"] = [int(itier.loc[i].min()) for i in ids]
    ep["report_confidence"] = [["high", "medium", "low"][int(iconf.loc[i].min())] for i in ids]
    # episode of each link
    key = ep.assign(impact_id=ids).explode("impact_id")[["impact_id", "site_no", "episode_id"]]
    links = links.merge(key, on=["impact_id", "site_no"], how="left")

    # ---------------- write
    g = gages.merge(stats.reset_index()[["site_no", "status", "reference", "reference_years", "zero_share"] + NQ + ["nwm"]], on="site_no", how="left")
    cnt = ep.groupby("site_no").agg(n_episodes=("episode_id", "size"), n_reports=("n_reports", "sum"), best_link=("best_link", "min"),
                                    first_report=("first_report", "min"), last_report=("last_report", "max"))
    g = g.merge(cnt, on="site_no", how="left")
    g["n_episodes"] = g["n_episodes"].fillna(0).astype(int)
    g["n_reports"] = g["n_reports"].fillna(0).astype(int)
    g["best_link"] = g["best_link"].fillna("")
    g = g.rename(columns={"status": "flow_status", "reference": "percentile_reference", "nwm": "nwm_retro_extracted"})
    g["nwm_retro_extracted"] = g["nwm_retro_extracted"].fillna(False).astype(bool)
    g = g.drop(columns=["x", "y"])

    ep = ep.merge(gages[["site_no", "station_name", "state", "lat", "lon", "basin_km2", "nwm_feature_id", "regulation_class_final"]], on="site_no", how="left")
    ep = ep.merge(stats.reset_index()[["site_no", "q7q2_cfs", "q7q10_cfs"]], on="site_no", how="left")
    for c in ("reached_7q2", "reached_7q10"):
        ep[c + "_label"] = ep[c].map(REACHED)
    for c in ("usdm_first_report", "usdm_peak"):
        ep[c + "_label"] = ep[c].map(USDM_LAB)
    ep["flow_level_label"] = ep["flow_level"].map(FLOW_LAB)
    ep["nwm_flow_level_label"] = ep["nwm_flow_level"].map(FLOW_LAB)
    ep["condition_label"] = ep["condition"].map(COND)
    ep = ep.sort_values(["first_report", "site_no"]).reset_index(drop=True)

    links["usdm_basin_label"] = links["usdm_basin"].map(USDM_LAB)
    links["flow_level_report"] = pd.Series(fl.flow_level(links["pct7_min30"].values), index=links.index).map(FLOW_LAB)
    links = links.rename(columns={"start": "start_date"})

    imp["usdm_level"] = imp["usdm_dom"].fillna(-1).astype(int).map(USDM_LAB)
    imp["usdm_max_level"] = imp["usdm_max"].fillna(-1).astype(int).map(USDM_LAB)
    imp["n_gages"] = imp["n_links"]
    counties = pd.read_parquet(INTERIM / "impact_counties.parquet").groupby("impact_id")["county_fips"].apply(lambda s: ";".join(sorted(s)))
    imp["county_fips_list"] = imp["impact_id"].map(counties).fillna("")
    n_ep = links.groupby("impact_id")["episode_id"].nunique()
    imp["n_episodes"] = imp["impact_id"].map(n_ep).fillna(0).astype(int)

    ep.to_parquet(INTERIM / "episodes.parquet", index=False)
    links.to_parquet(INTERIM / "links_flow.parquet", index=False)
    imp.to_parquet(INTERIM / "impacts_final.parquet", index=False)
    g.to_parquet(INTERIM / "gages_final.parquet", index=False)

    L1 = ["impact_id", "start_date", "end_date", "end_date_known", "post_date", "year", "month", "tier", "domain", "confidence",
          "classes", "sectors"] + CATEGORIES + ["title_clean", "states", "levels", "n_counties", "n_cities", "county_fips_list",
          "city_list", "waterbodies", "flow_cfs_text", "percent_of_normal_text", "stage_text", "record_low_text",
          "lowest_since_year", "usdm_level", "usdm_max_level", "usdm_dsci", "usdm_basis", "best_link", "n_gages", "n_episodes",
          "description", "report_sources"]
    out = imp[L1].rename(columns={"title_clean": "title", "confidence": "report_confidence"}).copy()
    for c in ("start_date", "end_date", "post_date"):
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
    out.to_csv(CATALOGUE / "RIFFLE_L1_impacts.csv", index=False, encoding="utf-8-sig")

    L2 = ["impact_id", "site_no", "episode_id", "start_date", "link_class", "relation", "matched_name", "waterbody_id", "dist_km", "basin_frac",
          "impact_frac", "n_counties", "n_cities_in_basin", "flow_cfs_report", "pct7_report", "pct7_min30", "flow_level_report",
          "days_below_p20_prior90", "usdm_basin_label", "dsci_basin_peak30", "nwm_pct7_report", "nwm_pct7_min30"]
    out = links[L2].copy()
    out["start_date"] = out["start_date"].dt.strftime("%Y-%m-%d")
    for c in ("basin_frac", "impact_frac"):
        out[c] = out[c].round(3)
    for c in ("flow_cfs_report", "pct7_report", "pct7_min30", "nwm_pct7_report", "nwm_pct7_min30"):
        out[c] = out[c].round(2)
    out.sort_values(["site_no", "start_date"]).to_csv(CATALOGUE / "RIFFLE_L2_links.csv", index=False)

    L3 = ["episode_id", "site_no", "station_name", "state", "lat", "lon", "basin_km2", "nwm_feature_id", "regulation_class_final",
          "first_report", "last_report", "n_reports", "tier", "report_confidence", "best_link", "link_classes", "sectors",
          "impact_classes", "spell_start", "spell_end", "spell_days_below", "spell_min_pct7", "pct7_first_report", "pct7_min",
          "flow_level_label", "q7_min_cfs", "q7q2_cfs", "q7q10_cfs", "reached_7q2_label", "reached_7q10_label", "usdm_first_report_label", "usdm_peak_label", "dsci_peak", "condition_label", "window_start",
          "window_end", "window_days", "usgs_coverage", "nwm_retro_coverage", "nwm_days", "nwm_pct7_min", "nwm_flow_level_label",
          "nwm_kge_window", "nwm_kge_inv_window", "nwm_bias_pct_window", "impact_ids"]
    out = ep[L3].copy()
    for c in ("first_report", "last_report", "spell_start", "spell_end", "window_start", "window_end"):
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
    for c in ("basin_km2", "spell_min_pct7", "pct7_first_report", "pct7_min", "nwm_pct7_min", "nwm_kge_window", "nwm_kge_inv_window", "nwm_bias_pct_window"):
        out[c] = out[c].round(2)
    for c in ("q7_min_cfs", "q7q2_cfs", "q7q10_cfs"):
        out[c] = sig(out[c])
    out = out.rename(columns={"flow_level_label": "flow_level", "usdm_first_report_label": "usdm_first_report",
                              "usdm_peak_label": "usdm_peak", "condition_label": "condition", "nwm_flow_level_label": "nwm_flow_level",
                              "reached_7q2_label": "reached_7q2", "reached_7q10_label": "reached_7q10"})
    out["nwm_feature_id"] = out["nwm_feature_id"].astype("Int64")
    out.to_csv(CATALOGUE / "RIFFLE_L3_episodes.csv", index=False)

    gout = g.copy()
    gout["nwm_feature_id"] = gout["nwm_feature_id"].astype("Int64")
    for c in ("q7q10_cfs", "q7q2_cfs"):
        gout[c] = sig(gout[c])
    for c in ("nq_years", "nq_first_year", "nq_last_year", "nq_zero_years"):
        gout[c] = gout[c].astype("Int64")
    for c in ("first_report", "last_report"):
        gout[c] = pd.to_datetime(gout[c]).dt.strftime("%Y-%m-%d")
    gout.to_csv(CATALOGUE / "RIFFLE_gages.csv", index=False)
    data_dictionary.write()

    log()
    log(f"Level 1: {len(imp):,} reports ({int((imp['n_links'] > 0).sum()):,} linked)")
    log(f"Level 2: {len(links):,} links")
    log(f"Level 3: {len(ep):,} episodes at {ep['site_no'].nunique():,} basins")
    log("condition:", ep["condition_label"].value_counts().to_dict())
    log("flow level:", ep["flow_level_label"].replace("", "unknown").value_counts().to_dict())
    low = ep["flow_level"] >= 2
    for c, name in (("reached_7q10", "7Q10"), ("reached_7q2", "7Q2")):
        log(f"{name}: reached in {int((ep[c] == 1).sum()):,} of {int((ep[c] >= 0).sum()):,} episodes that can be tested;",
            f"among low-flow episodes (F1 to F4) {int(((ep[c] == 1) & low).sum()):,} of {int(((ep[c] >= 0) & low).sum()):,}")
    log("Drought Monitor peak:", ep["usdm_peak_label"].value_counts().to_dict())
    log("best link:", ep["best_link"].value_counts().sort_index().to_dict())
    log("episodes fully inside the NWM retrospective:", int((ep["nwm_retro_coverage"] >= 0.999).sum()), "partly:", int(((ep["nwm_retro_coverage"] > 0) & (ep["nwm_retro_coverage"] < 0.999)).sum()))


if __name__ == "__main__":
    main()
