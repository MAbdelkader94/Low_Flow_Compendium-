"""Step 10 (run once). The list of reaches for the NWM v3.0 extraction on IDAS: idas/nwm_reaches.csv.

Every NWM assimilation gage with a reach is listed, not only the gages that carry reports today: reading the archive
costs the same for 5,500 reaches as for 8,200 (the chunks hold 30,000 reaches each), and the catalogue grows.
"""
import pandas as pd

from common import ROOT, INTERIM, log


def main():
    g = pd.read_parquet(INTERIM / "gages.parquet")
    final = INTERIM / "gages_final.parquet"
    n_ep = pd.read_parquet(final).set_index("site_no")["n_episodes"] if final.exists() else pd.Series(dtype=int)
    out = pd.DataFrame({"site_no": g["site_no"], "feature_id": g["nwm_feature_id"].astype("Int64"),
                        "lon": g["lon"].round(5), "lat": g["lat"].round(5),
                        "n_episodes": g["site_no"].map(n_ep).fillna(0).astype(int)})
    out = out.dropna(subset=["feature_id"]).sort_values("site_no")
    f = ROOT / "idas" / "nwm_reaches.csv"
    out.to_csv(f, index=False)
    log(f"{f}: {len(out):,} gages, {out['feature_id'].nunique():,} distinct reaches, {(out['n_episodes'] > 0).sum():,} with episodes")


if __name__ == "__main__":
    main()
