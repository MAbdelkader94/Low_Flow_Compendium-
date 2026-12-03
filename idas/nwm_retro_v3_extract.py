"""Extract the NWM v3.0 retrospective streamflow at the RIFFLE gages. Meant for IDAS (or Argon): it reads the
streamflow archive nearly whole, about 290 GB over the network, so a machine on a fast link is the place for it.

    python nwm_retro_v3_extract.py --test             a few minutes: one month, 40 reaches; checks access, prints an estimate
    python nwm_retro_v3_extract.py                    the full run: one parquet per year, safe to stop and start again
    python nwm_retro_v3_extract.py --years 1991 2023  only what the catalogue strictly needs (percentile reference + episodes)
    python nwm_retro_v3_extract.py --workers 64       more download threads (default 32)

Input    nwm_reaches.csv, next to this script (site_no, feature_id, lon): the reach of every NWM assimilation gage.
Output   <out>/nwm_retro_v3_daily_<year>.parquet with columns feature_id, date, q_cms.
         Default <out> is ../data/nwm_retro_v3, the folder engine/nwm_ingest.py reads.

What it does
  Source   s3://noaa-nwm-retrospective-3-0-pds/CONUS/zarr/chrtout.zarr, variable streamflow (m3/s), hourly,
           1979-02-01 01:00 to 2023-02-01 00:00 UTC, 2,776,734 reaches, chunks of 672 hours by 30,000 reaches.
           Public bucket, no account needed.
  Daily    mean of the hourly values over each day in the local standard time of the gage (UTC offset =
           round(longitude / 15) hours), the same day USGS uses for its daily means. Days with fewer than 20
           hourly values are dropped (only the first and last day of the run).
  Memory   the integers are read undecoded and scaled after the reaches are picked: about 4 GB at 32 workers.

Needs    pip install xarray zarr s3fs dask pandas pyarrow
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ZARR = "s3://noaa-nwm-retrospective-3-0-pds/CONUS/zarr/chrtout.zarr"
FIRST, LAST = pd.Timestamp("1979-02-01 01:00"), pd.Timestamp("2023-02-01 00:00")      # UTC, valid times in the store
MIN_HOURS = 20
HERE = Path(__file__).resolve().parent


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def open_store():
    import xarray as xr
    kw = dict(consolidated=True, mask_and_scale=False, chunks={})
    try:
        return xr.open_zarr(ZARR, storage_options={"anon": True}, **kw)
    except TypeError:                                   # older xarray: no storage_options
        import s3fs
        return xr.open_zarr(s3fs.S3FileSystem(anon=True).get_mapper(ZARR), **kw)


def read_reaches(path):
    r = pd.read_csv(path, dtype={"site_no": str})
    r = r.dropna(subset=["feature_id", "lon"]).copy()
    r["feature_id"] = r["feature_id"].astype("int64")
    r = r.drop_duplicates("feature_id")
    r["offset_h"] = np.rint(r["lon"] / 15.0).astype(int)
    return r[["feature_id", "lon", "offset_h"]].reset_index(drop=True)


def locate(ds, reaches):
    """Positions of the reaches along feature_id, sorted so that each chunk is read once."""
    ids = pd.Index(ds["feature_id"].values)
    pos = ids.get_indexer(reaches["feature_id"].values)
    miss = reaches[pos < 0]
    if len(miss):
        log(f"{len(miss)} reaches are not in the retrospective and are skipped (first: {miss['feature_id'].head(5).tolist()})")
    out = reaches[pos >= 0].copy()
    out["pos"] = pos[pos >= 0]
    return out.sort_values("pos").reset_index(drop=True)


def daily_means(q, reaches, t0, t1, d0, d1):
    """Hourly flow between UTC times t0 and t1 -> long table of daily means for local days d0..d1."""
    block = q.sel(time=slice(t0, t1)).isel(feature_id=reaches["pos"].values)
    raw = block.values                                   # hours x reaches, int32, dask does the downloads
    times = pd.DatetimeIndex(block["time"].values)
    scale = float(q.attrs.get("scale_factor", q.encoding.get("scale_factor", 0.01)))
    fill = q.attrs.get("missing_value", q.attrs.get("_FillValue", q.encoding.get("_FillValue", -999900)))
    val = raw.astype("float32") * np.float32(scale)
    val[raw == fill] = np.nan
    val[val < 0] = np.nan
    parts = []
    for off, grp in reaches.groupby("offset_h"):
        cols = grp.index.values
        local = times + pd.Timedelta(hours=int(off))
        df = pd.DataFrame(val[:, cols], index=local.floor("D"))
        g = df.groupby(level=0)
        mean, count = g.mean(), g.count()
        mean = mean.where(count >= MIN_HOURS)
        mean = mean.loc[(mean.index >= d0) & (mean.index <= d1)]
        fid = grp["feature_id"].values
        parts.append(pd.DataFrame({"feature_id": np.repeat(fid, len(mean)),
                                   "date": np.tile(mean.index.values, len(fid)),
                                   "q_cms": mean.values.T.ravel().astype("float32")}))
    out = pd.concat(parts, ignore_index=True).dropna(subset=["q_cms"])
    return out.sort_values(["feature_id", "date"]).reset_index(drop=True)


def n_chunks(reaches, t0, t1):
    hours0 = int((max(t0, FIRST) - FIRST) / pd.Timedelta(hours=1))
    hours1 = int((min(t1, LAST) - FIRST) / pd.Timedelta(hours=1))
    return (hours1 // 672 - hours0 // 672 + 1) * reaches["pos"].floordiv(30000).nunique()


def main():
    ap = argparse.ArgumentParser(description="NWM v3.0 retrospective daily streamflow at the RIFFLE gages")
    ap.add_argument("--reaches", default=str(HERE / "nwm_reaches.csv"))
    ap.add_argument("--out", default=str(HERE.parent / "data" / "nwm_retro_v3"))
    ap.add_argument("--years", nargs=2, type=int, default=[1979, 2023], metavar=("FIRST", "LAST"))
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--test", action="store_true", help="one month and 40 reaches, to check access and speed")
    a = ap.parse_args()

    try:
        import dask
        import xarray  # noqa: F401
    except ImportError:
        sys.exit("Missing packages. Run: pip install xarray zarr s3fs dask pandas pyarrow")
    dask.config.set(scheduler="threads", num_workers=a.workers)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log("opening", ZARR)
    ds = open_store()
    q = ds["streamflow"]
    log("streamflow", dict(q.sizes), "chunks", q.encoding.get("chunks") or q.encoding.get("preferred_chunks"))
    reaches = locate(ds, read_reaches(a.reaches))
    log(f"{len(reaches):,} reaches in {reaches['pos'].floordiv(30000).nunique()} of {int(np.ceil(q.sizes['feature_id'] / 30000))} reach chunks")

    if a.test:
        sub = reaches.iloc[np.linspace(0, len(reaches) - 1, 40).astype(int)].reset_index(drop=True)
        t0, t1 = pd.Timestamp("2012-08-01"), pd.Timestamp("2012-09-01 12:00")
        tic = time.time()
        d = daily_means(q, sub, t0, t1, pd.Timestamp("2012-08-01"), pd.Timestamp("2012-08-31"))
        sec = time.time() - tic
        nc = n_chunks(sub, t0, t1)
        d.to_parquet(out / "test_nwm_retro_v3_daily.parquet", index=False)
        log(f"test: {len(d):,} rows, {d['feature_id'].nunique()} reaches, {d['date'].min().date()} to {d['date'].max().date()}, "
            f"flow {d['q_cms'].min():.3f} to {d['q_cms'].max():.1f} m3/s")
        y0, y1 = a.years
        total = n_chunks(reaches, max(FIRST, pd.Timestamp(y0, 1, 1)), min(LAST, pd.Timestamp(y1 + 1, 1, 1)))
        log(f"test: {nc} chunks in {sec:.0f} s with {a.workers} workers. The full run reads about {total:,} chunks: "
            f"roughly {total * sec / nc / 3600:.1f} hours at this rate.")
        log("wrote", out / "test_nwm_retro_v3_daily.parquet", "(delete it before copying the folder back)")
        return

    for year in range(a.years[0], a.years[1] + 1):
        f = out / f"nwm_retro_v3_daily_{year}.parquet"
        if f.exists():
            log(year, "already there")
            continue
        d0, d1 = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
        t0, t1 = max(FIRST, d0), min(LAST, pd.Timestamp(year + 1, 1, 1, 12))      # 12 extra hours cover every UTC offset
        if t0 > t1:
            continue
        tic = time.time()
        d = daily_means(q, reaches, t0, t1, d0, d1)
        tmp = f.with_suffix(".tmp")
        d.to_parquet(tmp, index=False, compression="zstd")
        os.replace(tmp, f)
        log(f"{year}: {len(d):,} rows, {d['feature_id'].nunique():,} reaches, {d['date'].min().date()} to {d['date'].max().date()}, "
            f"{f.stat().st_size / 1e6:.1f} MB, {time.time() - tic:.0f} s")
    log("done. Copy", out, "to data/nwm_retro_v3 of the repository on the machine that builds the site, then run engine steps 07 to 09.")


if __name__ == "__main__":
    main()
