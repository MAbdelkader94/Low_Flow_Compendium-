"""Bring the NWM v3.0 retrospective extracted on IDAS (idas/nwm_retro_v3_extract.py) into the pipeline.

The extraction writes one parquet per year, nwm_retro_v3_daily_<year>.parquet, with columns feature_id, date, q_cms
(daily mean of the hourly streamflow, days in the local standard time of the gage). Drop those files in
data/nwm_retro_v3 (config.yaml, nwm.extracted_dir). split_by_feature() rewrites them as one file per reach in
data/flows/nwm_dv, which is what steps 7 to 9 read. Nothing happens when the folder is empty: every NWM field stays
a placeholder.
"""
import os
from pathlib import Path

import pandas as pd

from common import CFG, ROOT, FLOWS, log

SRC = Path(os.environ.get("RIFFLE_NWM_DIR", ROOT / CFG["nwm"]["extracted_dir"])).resolve()
DST = FLOWS / "nwm_dv"


def year_files():
    return sorted(SRC.glob("nwm_retro_v3_daily_*.parquet")) if SRC.exists() else []


def available():
    return DST.exists() and any(DST.glob("*.parquet"))


def feature_file(feature_id):
    try:
        return DST / f"{int(feature_id)}.parquet"
    except (TypeError, ValueError):
        return None


def split_by_feature(force=False):
    files = year_files()
    if not files:
        log("NWM retrospective: nothing in", SRC, "- placeholders kept")
        return False
    DST.mkdir(parents=True, exist_ok=True)
    stamp = DST / "_ingested.txt"
    newest = max(f.stat().st_mtime for f in files)
    if stamp.exists() and stamp.stat().st_mtime >= newest and not force:
        log("NWM retrospective: already ingested (", len(list(DST.glob('*.parquet'))), "reaches )")
        return True
    log("NWM retrospective: ingesting", len(files), "yearly files")
    df = pd.concat([pd.read_parquet(f, columns=["feature_id", "date", "q_cms"]) for f in files], ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["feature_id", "date"])
    n = 0
    for fid, part in df.groupby("feature_id", sort=False):
        part[["date", "q_cms"]].to_parquet(DST / f"{int(fid)}.parquet", index=False)
        n += 1
    stamp.write_text(f"{n} reaches from {len(files)} files, {df['date'].min().date()} to {df['date'].max().date()}\n")
    log("NWM retrospective:", n, "reaches,", str(df["date"].min().date()), "to", str(df["date"].max().date()))
    return True
