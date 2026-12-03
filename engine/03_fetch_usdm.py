"""Step 3. U.S. Drought Monitor weekly county statistics, 2000 to today.

Categorical percent of county area in None, D0, D1, D2, D3, D4 for every weekly map, from the NDMC data service.
Output: data/raw/usdm_county_weekly.parquet (fips, date, none, d0, d1, d2, d3, d4). About 4.4 million rows.
Delete the file to refresh.
"""
import io
import time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import requests

from common import RAW, STATE_FIPS, CONUS_FIPS, log

URL = "https://usdmdataservices.unl.edu/api/CountyStatistics/GetDroughtSeverityStatisticsByAreaPercent"


def one_state(abbr):
    end = pd.Timestamp.today()
    params = {"aoi": abbr, "startdate": "1/1/2000", "enddate": f"{end.month}/{end.day}/{end.year}", "statisticsType": 2}
    for attempt in range(5):
        try:
            r = requests.get(URL, params=params, headers={"Accept": "text/csv"}, timeout=600)
            r.raise_for_status()
            if len(r.content) < 200:
                raise RuntimeError("empty answer")
            df = pd.read_csv(io.BytesIO(r.content), dtype={"FIPS": str},
                             usecols=["MapDate", "FIPS", "None", "D0", "D1", "D2", "D3", "D4"])
            df["date"] = pd.to_datetime(df["MapDate"].astype(str), format="%Y%m%d")
            df = df.rename(columns={"FIPS": "fips", "None": "none", "D0": "d0", "D1": "d1", "D2": "d2", "D3": "d3", "D4": "d4"})
            for c in ("none", "d0", "d1", "d2", "d3", "d4"):
                df[c] = df[c].astype("float32")
            log(f"  {abbr}: {len(df):,} rows")
            return df[["fips", "date", "none", "d0", "d1", "d2", "d3", "d4"]]
        except Exception as e:
            log(f"  {abbr}: retry {attempt + 1} ({str(e)[:80]})")
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"Drought Monitor service failed for {abbr}")


def main():
    out = RAW / "usdm_county_weekly.parquet"
    if out.exists():
        log("already there:", out)
        return
    states = [STATE_FIPS[f] for f in CONUS_FIPS]
    with ThreadPoolExecutor(4) as ex:
        parts = list(ex.map(one_state, states))
    df = pd.concat(parts, ignore_index=True).sort_values(["fips", "date"]).reset_index(drop=True)
    df.to_parquet(out, index=False)
    log(f"{len(df):,} rows, {df['fips'].nunique():,} counties, {df['date'].min().date()} to {df['date'].max().date()}")


if __name__ == "__main__":
    main()
