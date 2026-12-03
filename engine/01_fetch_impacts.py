"""Step 1. Pull the whole NDMC Drought Impact Reporter public layer and keep the river-related reports.

Output (data/interim):
  impacts.parquet   one row per impact that the rule dictionary (lowflow_filter.py) keeps, tiers 1 to 3
  places.parquet    one row per kept impact and place (county or city, with city coordinates)
The raw pull is cached in data/raw/dir_rows.parquet; delete it to refresh the record.
"""
import time
import numpy as np
import pandas as pd
import requests

from common import CFG, RAW, INTERIM, CATEGORIES, SECTOR_LABEL, log
import lowflow_filter as lf

FIELDS = ("impact_id,impact_level,title,description,report_sources,start_date,end_date,end_date_known,post_date,is_positive,"
          "state_abbr,state_fips,county_name,county_fips,city_name,city_fips,city_latitude,city_longitude," + ",".join(CATEGORIES))


def pull(url, page=2000):
    rows, offset = [], 0
    while True:
        data = {"where": "1=1", "outFields": FIELDS, "returnGeometry": "false", "resultOffset": offset,
                "resultRecordCount": page, "orderByFields": "OBJECTID", "f": "json"}
        for attempt in range(5):
            try:
                r = requests.post(url, data=data, timeout=300)
                r.raise_for_status()
                js = r.json()
                if "error" in js:
                    raise RuntimeError(js["error"])
                break
            except Exception as e:                      # the service drops a page now and then
                log("  retry", attempt + 1, str(e)[:120])
                time.sleep(5 * (attempt + 1))
        else:
            raise RuntimeError("Drought Impact Reporter service did not answer")
        rows += [f["attributes"] for f in js["features"]]
        log(f"  {len(rows):,} rows")
        if not js.get("exceededTransferLimit"):
            break
        offset += page
    return pd.DataFrame(rows)


def main():
    raw_file = RAW / "dir_rows.parquet"
    if raw_file.exists():
        rows = pd.read_parquet(raw_file)
        log("cached pull:", len(rows), "rows")
    else:
        rows = pull(CFG["dir_service"])
        for c in ("start_date", "end_date", "post_date"):
            rows[c] = pd.to_datetime(rows[c], unit="ms", errors="coerce")
        rows["impact_id"] = rows["impact_id"].astype(str)
        for c in ("state_fips", "county_fips", "city_fips"):
            rows[c] = rows[c].astype("string")
        rows["pull_date"] = pd.Timestamp.today().normalize()
        rows.to_parquet(raw_file, index=False)
    rows["impact_id"] = rows["impact_id"].astype(str)

    one = rows.sort_values("impact_level").drop_duplicates("impact_id").copy()
    n_all = len(one)
    one = one[one["is_positive"].astype(str) != "1"].copy()
    cls = lf.classify_frame(one)
    one = pd.concat([one, cls], axis=1)
    keep = one[one["tier"] > 0].copy()

    generic = keep["title"].fillna("").str.contains("submitted on", case=False)
    first_sentence = (keep["description"].fillna("").str.replace(r"\s+", " ", regex=True)
                      .str.split(r"(?<=[\.\!\?])\s").str[0].str[:160])
    keep["title_clean"] = np.where(generic, first_sentence, keep["title"].fillna(""))
    keep["year"] = keep["start_date"].dt.year
    keep["month"] = keep["start_date"].dt.month

    places = rows[rows["impact_id"].isin(keep["impact_id"])][
        ["impact_id", "impact_level", "state_abbr", "state_fips", "county_name", "county_fips",
         "city_name", "city_fips", "city_latitude", "city_longitude"]].copy()
    places["county_fips"] = places["county_fips"].astype("string").str.replace(r"\.0$", "", regex=True).str.zfill(5)
    places.loc[places["county_fips"].isin(["00000", "<NA>", "00nan"]) | places["county_fips"].isna(), "county_fips"] = pd.NA
    places["state_fips"] = places["state_fips"].astype("string").str.replace(r"\.0$", "", regex=True).str.zfill(2)
    places = places.sort_values(["impact_id", "impact_level", "state_abbr", "county_fips"]).reset_index(drop=True)

    def uniq(s):
        return ";".join(sorted({str(x) for x in s if isinstance(x, str) and x}))
    agg = places.groupby("impact_id").agg(
        levels=("impact_level", lambda s: " + ".join(sorted(set(s)))),
        states=("state_abbr", uniq),
        n_counties=("county_fips", lambda s: s.dropna().nunique()),
        n_cities=("city_name", lambda s: s.dropna().nunique()),
        city_list=("city_name", uniq))
    keep = keep.drop(columns=["impact_level", "state_abbr", "state_fips", "county_name", "county_fips",
                              "city_name", "city_fips", "city_latitude", "city_longitude"]).merge(agg, on="impact_id", how="left")
    keep["sectors"] = keep[CATEGORIES].apply(lambda r: ";".join(SECTOR_LABEL[c] for c in CATEGORIES if r[c] == 1), axis=1)
    cols = ["impact_id", "tier", "domain", "confidence", "classes", "n_classes", "title_clean", "start_date", "end_date",
            "end_date_known", "post_date", "year", "month", "levels", "states", "n_counties", "n_cities", "city_list",
            "waterbodies", "n_waterbodies", "flow_cfs_text", "percent_of_normal_text", "stage_text", "record_low_text",
            "lowest_since_year", "wet_context", "sectors"] + CATEGORIES + ["matched_text", "title", "description", "report_sources"]
    keep = keep[cols].sort_values(["start_date", "impact_id"]).reset_index(drop=True)
    for c in CATEGORIES:
        keep[c] = keep[c].fillna(0).astype(int)
    keep.to_parquet(INTERIM / "impacts.parquet", index=False)
    places.to_parquet(INTERIM / "places.parquet", index=False)

    log(f"{len(rows):,} rows, {n_all:,} distinct impacts, {len(keep):,} river, lake or groundwater impacts kept")
    log(keep["tier"].value_counts().sort_index().rename({1: "tier 1 river and streamflow", 2: "tier 2 lake, reservoir, estuary", 3: "tier 3 groundwater"}).to_string())
    log("pull date:", str(pd.to_datetime(rows["pull_date"]).max().date()) if "pull_date" in rows else "unknown")


if __name__ == "__main__":
    main()
