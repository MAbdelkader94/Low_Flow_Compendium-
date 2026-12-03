"""Step 7. Low-flow metrics at every linked gage.

For each gage: the 7-day mean flow, its day-of-year percentile against the reference period, the day-of-year
thresholds (Q2, Q5, Q10, Q20, Q30, Q50 of the 7-day flow) and the low-flow spells (7-day flow below the
day-of-year 20th percentile, pooled). When the NWM v3.0 retrospective has been extracted (idas/ scripts, files in
data/nwm_retro_v3), the same metrics are computed for the model against the model's own climatology.

Outputs:
  data/flows/pct/<site>.parquet       date, q_cfs, pct7 [, nwm_cfs, nwm_pct7]
  data/interim/flow_thresholds.parquet   site_no, doy, q2 ... q50 (cfs)
  data/interim/flow_spells.parquet       site_no, start, end, days, days_below, min_pct
  data/interim/flow_gage_stats.parquet   one row per gage: record used, reference label, zero-flow share, NWM availability
"""
import sys
from multiprocessing import Pool
import numpy as np
import pandas as pd

from common import CFG, INTERIM, FLOWS, path, log
import flowlib as fl
import nwm_ingest

F = CFG["flow"]
PCT = FLOWS / "pct"
PCT.mkdir(parents=True, exist_ok=True)
CFS_PER_CMS = 35.3146667


def one(args):
    site, feature = args
    f = FLOWS / "usgs_dv" / f"{site}.parquet"
    if not f.exists():
        return {"site_no": site, "status": "not downloaded"}, None, None
    d = pd.read_parquet(f)
    d = d.dropna(subset=["q_cfs"])
    if len(d) < 365:
        return {"site_no": site, "status": "no daily record", "n_days": len(d)}, None, None
    q = d.set_index("date")["q_cfs"].astype(float)
    q = q[~q.index.duplicated()].asfreq("D")
    q7 = q.rolling(7, min_periods=5).mean()
    pct, thr, label, years = fl.doy_percentile(q7, F["basis"], F["doy_window"], F["min_basis_years"])
    out = pd.DataFrame({"q_cfs": q.astype("float32"), "pct7": pct.astype("float32")})
    stats = {"site_no": site, "status": "ok" if label != "short" else "short record", "n_days": int(q.notna().sum()),
             "first": q.first_valid_index(), "last": q.last_valid_index(), "reference": label, "reference_years": years,
             "zero_share": float((q == 0).mean()), "median_cfs": float(q.median()),
             "provisional_from": d.loc[d["flag"].astype(str).str.startswith("P"), "date"].min(), "nwm": False}
    # National Water Model retrospective, when extracted
    nf = nwm_ingest.feature_file(feature)
    if nf is not None and nf.exists():
        n = pd.read_parquet(nf).set_index("date")["q_cms"].astype(float) * CFS_PER_CMS
        n = n[~n.index.duplicated()].asfreq("D")
        n7 = n.rolling(7, min_periods=5).mean()
        npct, _, nlabel, _ = fl.doy_percentile(n7, F["basis"], F["doy_window"], F["min_basis_years"])
        out = out.join(pd.DataFrame({"nwm_cfs": n.astype("float32"), "nwm_pct7": npct.astype("float32")}), how="outer")
        both = out.dropna(subset=["q_cfs", "nwm_cfs"])
        stats.update({"nwm": True, "nwm_first": n.first_valid_index(), "nwm_last": n.last_valid_index(),
                      "nwm_kge": fl.kge(both["nwm_cfs"].values, both["q_cfs"].values),
                      "nwm_kge_log": fl.kge(np.log(both["nwm_cfs"].values + 0.01), np.log(both["q_cfs"].values + 0.01)),
                      "nwm_bias_pct": float((both["nwm_cfs"].mean() / both["q_cfs"].mean() - 1) * 100) if both["q_cfs"].mean() > 0 else np.nan})
    out.index.name = "date"
    out.reset_index().to_parquet(PCT / f"{site}.parquet", index=False)
    sp = fl.spells(out["pct7"], F["spell_threshold_pct"], F["spell_pool_days"], F["spell_min_days"])
    sp.insert(0, "site_no", site)
    t = pd.DataFrame(thr, columns=[f"q{p}" for p in fl.QS]).astype("float32")
    t.insert(0, "doy", np.arange(1, 367)); t.insert(0, "site_no", site)
    return stats, sp, t if label != "short" else None


def main():
    nwm_ingest.split_by_feature()
    g = pd.read_parquet(INTERIM / "gages.parquet")
    links = pd.read_parquet(INTERIM / "links.parquet")
    sites = sorted(set(links["site_no"]))
    feat = g.set_index("site_no")["nwm_feature_id"]
    jobs = [(s, feat.get(s)) for s in sites]
    log(len(jobs), "gages")
    stats, sp, th = [], [], []
    with Pool(int(sys.argv[1]) if len(sys.argv) > 1 else 8) as pool:
        for k, (a, b, c) in enumerate(pool.imap_unordered(one, jobs, chunksize=20)):
            stats.append(a)
            if b is not None and len(b):
                sp.append(b)
            if c is not None:
                th.append(c)
            if k % 500 == 0:
                log(f"  {k}/{len(jobs)}")
    stats = pd.DataFrame(stats).sort_values("site_no")
    stats.to_parquet(INTERIM / "flow_gage_stats.parquet", index=False)
    pd.concat(sp, ignore_index=True).to_parquet(INTERIM / "flow_spells.parquet", index=False)
    pd.concat(th, ignore_index=True).to_parquet(INTERIM / "flow_thresholds.parquet", index=False)
    log(stats["status"].value_counts().to_string())
    log("reference:", stats["reference"].value_counts(dropna=False).to_dict())
    log("with NWM retrospective:", int(stats["nwm"].fillna(False).sum()))


if __name__ == "__main__":
    main()
