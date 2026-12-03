"""Step 5. USGS daily mean discharge at every linked gage, from flow.start (config.yaml) to today.

Source: USGS National Water Information System daily values service (parameter 00060, statistic 00003).
Output: data/flows/usgs_dv/<site>.parquet with columns date, q_cfs, flag. Resumable: a gage that already has a file is
skipped, so rerun after an interruption. Pass --all to pull all 8,175 gages instead of the linked ones, and
--reverse to start a second run from the other end of the list (about 65 gages a minute per run).
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests

from common import CFG, INTERIM, FLOWS, log

URL = "https://waterservices.usgs.gov/nwis/dv/"
OUT = FLOWS / "usgs_dv"
OUT.mkdir(parents=True, exist_ok=True)
BATCH = 10


def parse_rdb(text):
    """site -> (dates, values, flags) from a multi-site RDB answer."""
    out, header, skip = {}, None, False
    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        parts = line.split("\t")
        if parts[0] == "agency_cd":
            header = parts
            vcols = [i for i, c in enumerate(header) if c.endswith("_00060_00003")]
            skip = True
            continue
        if skip:                                    # the column format line under each header
            skip = False
            continue
        if header is None or len(parts) < 3:
            continue
        val, flag = "", ""
        for i in vcols:
            if i < len(parts) and parts[i] != "":
                val = parts[i]
                flag = parts[i + 1] if i + 1 < len(parts) else ""
                break
        d = out.setdefault(parts[1], ([], [], []))
        d[0].append(parts[2]); d[1].append(val); d[2].append(flag)
    return out


def fetch(sites):
    sites = [s for s in sites if not (OUT / f"{s}.parquet").exists()]      # another run may have got there first
    if not sites:
        return 0
    params ={"format": "rdb", "sites": ",".join(sites), "startDT": CFG["flow"]["start"],
              "endDT": pd.Timestamp.today().strftime("%Y-%m-%d"), "parameterCd": "00060", "statCd": "00003"}
    for attempt in range(6):
        try:
            r = requests.get(URL, params=params, timeout=600, headers={"Accept-Encoding": "gzip"})
            if r.status_code == 404:                # none of the sites has daily discharge
                data = {}
            else:
                r.raise_for_status()
                data = parse_rdb(r.text)
            break
        except Exception as e:
            log(f"  retry {attempt + 1} for {sites[0]}.. ({str(e)[:90]})")
            time.sleep(15 * (attempt + 1))
    else:
        log("  gave up on", sites)
        return 0
    n = 0
    for s in sites:
        if s in data:
            d, v, f = data[s]
            df = pd.DataFrame({"date": pd.to_datetime(d, errors="coerce"),
                               "q_cfs": pd.to_numeric(pd.Series(v), errors="coerce").astype("float32"), "flag": f})
            df = df.dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
            df.loc[df["q_cfs"] < 0, "q_cfs"] = np.nan      # tidal reversals and -999999 fill values
            n += len(df)
        else:
            df = pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]"), "q_cfs": pd.Series(dtype="float32"), "flag": pd.Series(dtype=str)})
        df.to_parquet(OUT / f"{s}.parquet", index=False)
    return n


def main():
    if "--all" in sys.argv:
        sites = sorted(pd.read_parquet(INTERIM / "gages.parquet")["site_no"])
    else:
        links = pd.read_parquet(INTERIM / "links.parquet")
        best = links.groupby("site_no")["link_class"].min().sort_values()      # strongest links first
        sites = list(best.index)
    todo = [s for s in sites if not (OUT / f"{s}.parquet").exists()]
    if "--reverse" in sys.argv:                     # a second run working from the other end halves the wait
        todo = todo[::-1]
    log(len(sites), "gages,", len(todo), "to fetch")
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(5) as ex:
        for k, n in enumerate(ex.map(fetch, batches)):
            done += n
            if k % 20 == 0:
                log(f"  batch {k + 1}/{len(batches)}  {done / 1e6:.1f} M daily values  {time.time() - t0:.0f} s")
    log("done:", len(list(OUT.glob('*.parquet'))), "files")


if __name__ == "__main__":
    main()
