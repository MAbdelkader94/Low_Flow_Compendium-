"""Step 2. Basins, gages and the county by basin overlap table.

Inputs : the basin GeoPackage (8,175 NWM v3.0 assimilation gages) and the gage inventory, both set in config.yaml;
         Census cartographic county boundaries (downloaded once).
Outputs (data/interim):
  gages.parquet           one row per gage: name, stream name, state, county, coordinates, drainage area, NWM reach,
                          regulation class, record length
  basins.parquet          simplified basin polygons (EPSG:5070) used for the overlaps
  basins_web.parquet      strongly simplified polygons (EPSG:4326) drawn by the interface
  counties.parquet        county polygons (EPSG:5070) with area
  county_basin.parquet    one row per county and basin that intersect, with the shared area in km2
"""
import io
import zipfile
import numpy as np
import pandas as pd
import geopandas as gpd
import requests
import shapely
from shapely import STRtree

from common import path, RAW, INTERIM, STATE_FIPS, CONUS_FIPS, stream_name, log

COUNTY_URL = "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_5m.zip"
EQUAL_AREA = 5070


def counties():
    d = RAW / "cb_county"
    if not (d / "cb_2023_us_county_5m.shp").exists():
        log("downloading county boundaries")
        z = requests.get(COUNTY_URL, timeout=180)
        z.raise_for_status()
        d.mkdir(parents=True, exist_ok=True)
        zipfile.ZipFile(io.BytesIO(z.content)).extractall(d)
    c = gpd.read_file(d / "cb_2023_us_county_5m.shp")[["GEOID", "NAME", "STATEFP", "geometry"]]
    c = c[c["STATEFP"].isin(CONUS_FIPS)].rename(columns={"GEOID": "county_fips", "NAME": "county_name", "STATEFP": "state_fips"})
    c = c.to_crs(EQUAL_AREA)
    c["geometry"] = shapely.make_valid(c.geometry.values)
    c["county_km2"] = c.geometry.area / 1e6
    c["state"] = c["state_fips"].map(STATE_FIPS)
    return c.reset_index(drop=True)


def main():
    cty = counties()
    log(len(cty), "counties")

    log("reading basins (300 MB, about a minute)")
    b = gpd.read_file(path("basin_gpkg"), engine="pyogrio").rename(columns={"provider_id": "site_no"})
    b["site_no"] = b["site_no"].astype(str).str.zfill(8)
    b = b.to_crs(EQUAL_AREA)
    geom = shapely.make_valid(b.geometry.values)
    area = shapely.area(geom) / 1e6
    # 100 m tolerance, tighter for very small basins so they keep their shape
    tol = np.minimum(100.0, np.sqrt(np.maximum(area, 1e-4) * 1e6) / 40)
    simp = shapely.make_valid(shapely.simplify(geom, tol, preserve_topology=True))
    simp = np.where(shapely.is_empty(simp), geom, simp)
    basins = gpd.GeoDataFrame({"site_no": b["site_no"].values, "basin_km2": area}, geometry=simp, crs=EQUAL_AREA)
    basins.to_parquet(INTERIM / "basins.parquet", index=False)
    log(len(basins), "basins;", int(shapely.get_num_coordinates(geom).sum() / 1e6), "million vertices ->",
        round(shapely.get_num_coordinates(simp).sum() / 1e6, 1), "million")

    # outlines for the map: tolerance grows with basin size, coordinates in degrees
    wtol = np.clip(np.sqrt(area * 1e6) / 120, 60, 6000)
    web = shapely.make_valid(shapely.simplify(geom, wtol, preserve_topology=True))
    web = np.where(shapely.is_empty(web), simp, web)
    webg = gpd.GeoDataFrame({"site_no": b["site_no"].values}, geometry=web, crs=EQUAL_AREA).to_crs(4326)
    webg.to_parquet(INTERIM / "basins_web.parquet", index=False)
    del b, geom

    # ---------------- gages
    inv = pd.read_csv(path("gage_inventory_source"), dtype={"usgs_site_no": str, "huc8": str}, low_memory=False)
    inv["usgs_site_no"] = inv["usgs_site_no"].str.zfill(8)
    g = inv.rename(columns={"usgs_site_no": "site_no"})[[
        "site_no", "station_name", "state", "huc8", "lat", "lon", "drain_area_sqkm", "basin_area_sqkm_gpkg", "size_class",
        "nwm_feature_id", "stream_order", "nwps_lid", "rfc", "regulation_class_final", "in_gagesii", "gagesii_class",
        "nid_storage_mm", "nwm_managed_reservoir_upstream", "dv_begin", "dv_end", "record_years", "active_2026"]].copy()
    g["stream"] = g["station_name"].map(stream_name)
    pts = gpd.GeoDataFrame(g[["site_no"]], geometry=gpd.points_from_xy(g["lon"], g["lat"]), crs=4326).to_crs(EQUAL_AREA)
    j = gpd.sjoin(pts, cty[["county_fips", "geometry"]], predicate="within", how="left").drop_duplicates("site_no")
    g["county_fips"] = g["site_no"].map(j.set_index("site_no")["county_fips"])
    miss = g["county_fips"].isna()
    if miss.any():                                   # gages on a coastline or border: nearest county
        near = gpd.sjoin_nearest(pts[miss.values], cty[["county_fips", "geometry"]], how="left").drop_duplicates("site_no")
        g.loc[miss, "county_fips"] = g.loc[miss, "site_no"].map(near.set_index("site_no")["county_fips"])
    g["x"] = pts.geometry.x.values
    g["y"] = pts.geometry.y.values
    g = g.merge(basins[["site_no", "basin_km2"]], on="site_no", how="left")
    g.to_parquet(INTERIM / "gages.parquet", index=False)
    log(len(g), "gages;", g["stream"].nunique(), "distinct stream names")

    # ---------------- county by basin overlap
    cgeom = cty.geometry.values
    tree = STRtree(cgeom)
    bi, ci = tree.query(simp, predicate="intersects")
    inside = set(zip(*tree.query(simp, predicate="contains")))
    log(len(bi), "county and basin pairs,", len(inside), "counties wholly inside a basin")
    cb = shapely.bounds(cgeom)
    out = np.empty(len(bi))
    carea = cty["county_km2"].values
    for k, (i, c) in enumerate(zip(bi, ci)):
        if (i, c) in inside:
            out[k] = carea[c]
        else:
            piece = shapely.clip_by_rect(simp[i], *cb[c])
            out[k] = shapely.area(shapely.intersection(piece, cgeom[c])) / 1e6 if not shapely.is_empty(piece) else 0.0
        if k % 20000 == 0:
            log(f"  {k:,} / {len(bi):,}")
    ov = pd.DataFrame({"site_no": basins["site_no"].values[bi], "county_fips": cty["county_fips"].values[ci], "overlap_km2": out})
    ov = ov[ov["overlap_km2"] > 0.01].reset_index(drop=True)
    ov.to_parquet(INTERIM / "county_basin.parquet", index=False)
    cty.to_parquet(INTERIM / "counties.parquet", index=False)
    log(len(ov), "overlap rows written")


if __name__ == "__main__":
    main()
