"""Step 6. U.S. Drought Monitor level of every basin (weekly) and of every impact report (on its start date).

County statistics are averaged over the basin with the county by basin overlap areas as weights, which assumes the
drought classes are spread evenly inside a county. Three numbers are kept for each basin and week:
  dom   majority level: the highest class that, together with all worse classes, covers at least half of the basin
        (0 none, 1 D0, 2 D1, 3 D2, 4 D3, 5 D4)
  mx    highest class covering at least 10 percent of the basin
  dsci  Drought Severity and Coverage Index, 0 to 500 (sum of the cumulative percent area in D0 to D4)

Outputs (data/interim): usdm_basin.npz (sites, weeks, dom, mx, dsci) and impacts_usdm.parquet.
"""
import numpy as np
import pandas as pd
from scipy import sparse

from common import RAW, INTERIM, STATE_FIPS, log

CATS = ["none", "d0", "d1", "d2", "d3", "d4"]


def levels(p):
    """p: (..., 6) categorical percent area -> dom, mx, dsci."""
    cum = np.cumsum(p[..., ::-1], axis=-1)[..., ::-1]          # cum[..., k] = percent in class k or worse
    dom = np.zeros(p.shape[:-1], dtype=np.uint8)
    mx = np.zeros(p.shape[:-1], dtype=np.uint8)
    for k in range(1, 6):
        dom[cum[..., k] >= 50] = k
        mx[cum[..., k] >= 10] = k
    dsci = np.rint(cum[..., 1:].sum(axis=-1)).astype(np.int16)
    return dom, mx, dsci


def main():
    u = pd.read_parquet(RAW / "usdm_county_weekly.parquet")
    weeks = np.sort(u["date"].unique())
    fips = np.sort(u["fips"].unique())
    wi = pd.Series(np.arange(len(weeks)), index=weeks)
    fi = pd.Series(np.arange(len(fips)), index=fips)
    P = np.zeros((len(fips), len(weeks), 6), dtype=np.float32)
    P[..., 0] = 100.0                                           # a county missing from a map is not in drought
    r = fi.loc[u["fips"]].values
    c = wi.loc[u["date"]].values
    P[r, c, :] = u[CATS].values
    log(len(fips), "counties,", len(weeks), "weekly maps,", str(weeks[0])[:10], "to", str(weeks[-1])[:10])

    # ---------------- basins
    ov = pd.read_parquet(INTERIM / "county_basin.parquet")
    ov = ov[ov["county_fips"].isin(fi.index)]
    sites = np.sort(ov["site_no"].unique())
    si = pd.Series(np.arange(len(sites)), index=sites)
    W = sparse.csr_matrix((ov["overlap_km2"].values, (si.loc[ov["site_no"]].values, fi.loc[ov["county_fips"]].values)),
                          shape=(len(sites), len(fips)))
    W = sparse.diags(1.0 / np.asarray(W.sum(axis=1)).ravel()) @ W
    B = np.stack([W @ P[..., k] for k in range(6)], axis=-1)    # basins x weeks x 6
    dom, mx, dsci = levels(B)
    np.savez_compressed(INTERIM / "usdm_basin.npz", sites=np.asarray(sites).astype(str), weeks=weeks.astype("datetime64[D]"), dom=dom, mx=mx, dsci=dsci)
    log(len(sites), "basins; share of basin-weeks with a majority of D1 or worse:", round(float((dom >= 2).mean()) * 100, 1), "percent")

    # ---------------- impacts: level over the counties the report is tagged to, on its start date
    imp = pd.read_parquet(INTERIM / "impacts_linked.parquet")
    ic = pd.read_parquet(INTERIM / "impact_counties.parquet")
    cty = pd.read_parquet(INTERIM / "counties.parquet", columns=["county_fips", "county_km2", "state"])
    carea = cty.set_index("county_fips")["county_km2"]
    by_state = cty.groupby("state")["county_fips"].apply(list)
    groups = ic.groupby("impact_id")["county_fips"].apply(list)
    wk = weeks.astype("datetime64[D]")
    rows = []
    for iid, t, states in zip(imp["impact_id"], imp["start_date"], imp["states"].fillna("")):
        cs = groups.get(iid)
        basis = "counties"
        if cs is None:                                           # statewide report: all counties of the tagged states
            cs = [f for s in states.split(";") if s in by_state.index for f in by_state[s]]
            basis = "states"
        cs = [f for f in cs if f in fi.index]
        j = np.searchsorted(wk, np.datetime64(t, "D"), side="right") - 1
        if not cs or j < 0:
            rows.append((iid, -1, -1, -1, basis))
            continue
        w = carea.loc[cs].values
        p = (P[fi.loc[cs].values, j, :] * w[:, None]).sum(axis=0) / w.sum()
        d, m, s = levels(p[None, :])
        rows.append((iid, int(d[0]), int(m[0]), int(s[0]), basis))
    out = pd.DataFrame(rows, columns=["impact_id", "usdm_dom", "usdm_max", "usdm_dsci", "usdm_basis"])
    out.to_parquet(INTERIM / "impacts_usdm.parquet", index=False)
    lab = {-1: "no map", 0: "not dry", 1: "D0", 2: "D1", 3: "D2", 4: "D3", 5: "D4"}
    log("Drought Monitor majority level at the report location on the start date:")
    log(out["usdm_dom"].map(lab).value_counts().reindex(list(lab.values())).fillna(0).astype(int).to_string())


if __name__ == "__main__":
    main()
