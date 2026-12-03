"""Fetch daily streamflow for the episodes of a RIFFLE data package, straight from the public sources.

    python riffle_get_data.py                       USGS and NWM v3.0 for every row of episodes.csv in this folder
    python riffle_get_data.py --source usgs         USGS only (needs pandas and requests)
    python riffle_get_data.py --source nwm          NWM v3.0 retrospective only (needs xarray, zarr, s3fs, dask)
    python riffle_get_data.py --episodes sel.csv --out flows --pad 30

One csv per gage is written under <out>/usgs and <out>/nwm, covering the data windows of its episodes
(window_start to window_end in episodes.csv, widened by --pad days on each side).

    usgs/<site_no>.csv    date, q_cfs, flag       USGS NWIS daily mean discharge (parameter 00060, statistic 00003)
    nwm/<site_no>.csv     date, q_cms, q_cfs      NWM v3.0 retrospective at the reach of the gage (nwm_feature_id),
                                                  hourly flow averaged to days in local standard time, as USGS does

The retrospective runs from 1979-02-01 to 2023-01-31; later windows come back empty for NWM. Reading it is the
slow part: the archive is chunked 672 hours by 30,000 reaches, so one 18-month window at one gage pulls about
20 chunks. Use the time series already in the package when the selection is small.
"""
import argparse
import io
import sys
import time
from pathlib import Path

import pandas as pd

NWIS = "https://waterservices.usgs.gov/nwis/dv/"
NWM_ZARR = "s3://noaa-nwm-retrospective-3-0-pds/CONUS/zarr/chrtout.zarr"
RETRO = (pd.Timestamp("1979-02-01"), pd.Timestamp("2023-01-31"))
CFS_PER_CMS = 35.3146667


def windows(ep, pad):
    """Merged (start, end) windows per gage."""
    out = {}
    for site, d in ep.groupby("site_no"):
        w = sorted(zip(d["window_start"] - pd.Timedelta(days=pad), d["window_end"] + pd.Timedelta(days=pad)))
        merged = [list(w[0])]
        for a, b in w[1:]:
            if a <= merged[-1][1] + pd.Timedelta(days=1):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        out[site] = merged
    return out


def usgs_daily(site, start, end, tries=4):
    import requests
    params = {"format": "rdb", "sites": site, "parameterCd": "00060", "statCd": "00003",
              "startDT": start.strftime("%Y-%m-%d"), "endDT": end.strftime("%Y-%m-%d")}
    for k in range(tries):
        r = requests.get(NWIS, params=params, timeout=120)
        if r.status_code == 200:
            break
        if r.status_code == 404:                       # no daily discharge at this site in this period
            return pd.DataFrame(columns=["date", "q_cfs", "flag"])
        time.sleep(5 * (k + 1))
    else:
        raise RuntimeError(f"USGS NWIS answered {r.status_code} for {site}")
    lines = [ln for ln in r.text.splitlines() if ln and not ln.startswith("#")]
    if len(lines) < 3:
        return pd.DataFrame(columns=["date", "q_cfs", "flag"])
    d = pd.read_csv(io.StringIO("\n".join([lines[0]] + lines[2:])), sep="\t", dtype=str)
    col = next((c for c in d.columns if c.endswith("_00060_00003")), None)
    if col is None:
        return pd.DataFrame(columns=["date", "q_cfs", "flag"])
    out = pd.DataFrame({"date": pd.to_datetime(d["datetime"]), "q_cfs": pd.to_numeric(d[col], errors="coerce"),
                        "flag": d.get(col + "_cd", "")})
    out.loc[out["q_cfs"] < 0, "q_cfs"] = float("nan")   # NWIS codes missing days as negative numbers
    return out


def nwm_daily(q, feature_id, lon, start, end):
    """Daily mean of the hourly retrospective in local standard time (UTC offset from the longitude)."""
    off = pd.Timedelta(hours=int(round(lon / 15.0)))
    a, b = max(start, RETRO[0]), min(end, RETRO[1])
    if a > b:
        return pd.DataFrame(columns=["date", "q_cms", "q_cfs"])
    s = q.sel(feature_id=feature_id, time=slice(a - off, b + pd.Timedelta(days=1) - off)).load().to_series()
    s.index = s.index + off                              # valid time, local standard
    day = s.groupby(s.index.floor("D")).agg(["mean", "count"])
    day = day[(day["count"] >= 20) & (day.index >= a) & (day.index <= b)]
    return pd.DataFrame({"date": day.index, "q_cms": day["mean"].round(4).values, "q_cfs": (day["mean"] * CFS_PER_CMS).round(3).values})


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--episodes", default=str(here / "episodes.csv"))
    ap.add_argument("--out", default=str(here / "flows"))
    ap.add_argument("--source", choices=["usgs", "nwm", "both"], default="both")
    ap.add_argument("--pad", type=int, default=0, help="days added on each side of every window")
    a = ap.parse_args()

    ep = pd.read_csv(a.episodes, dtype={"site_no": str}, parse_dates=["window_start", "window_end"])
    win = windows(ep, a.pad)
    info = ep.drop_duplicates("site_no").set_index("site_no")
    out = Path(a.out)
    print(f"{len(ep)} episodes at {len(win)} gages")

    if a.source in ("usgs", "both"):
        (out / "usgs").mkdir(parents=True, exist_ok=True)
        for n, (site, ws) in enumerate(win.items(), 1):
            f = out / "usgs" / f"{site}.csv"
            if f.exists():
                continue
            parts = [usgs_daily(site, s, e) for s, e in ws]
            pd.concat(parts).drop_duplicates("date").to_csv(f, index=False, date_format="%Y-%m-%d")
            print(f"  USGS {n}/{len(win)} {site}", flush=True)
            time.sleep(0.3)

    if a.source in ("nwm", "both"):
        try:
            import xarray as xr
        except ImportError:
            sys.exit("The NWM part needs: pip install xarray zarr s3fs dask")
        (out / "nwm").mkdir(parents=True, exist_ok=True)
        ds = xr.open_zarr(NWM_ZARR, storage_options={"anon": True}, consolidated=True)
        q = ds["streamflow"]
        known = set(ds["feature_id"].values.tolist())
        for n, (site, ws) in enumerate(win.items(), 1):
            f = out / "nwm" / f"{site}.csv"
            fid = info.at[site, "nwm_feature_id"]
            if f.exists() or pd.isna(fid) or int(fid) not in known:
                continue
            parts = [nwm_daily(q, int(fid), float(info.at[site, "lon"]), s, e) for s, e in ws]
            pd.concat(parts).drop_duplicates("date").to_csv(f, index=False, date_format="%Y-%m-%d")
            print(f"  NWM {n}/{len(win)} {site} (reach {int(fid)})", flush=True)


if __name__ == "__main__":
    main()
