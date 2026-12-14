"""The data dictionary of the four catalogue tables: catalogue/DATA_DICTIONARY.csv.

Called at the end of step 8; can also be run alone. A column of a table that has no entry here is reported, so the
dictionary cannot fall behind the tables without somebody noticing.
"""
import csv

import pandas as pd

from common import CATALOGUE, CATEGORIES, SECTOR_LABEL, log

USDM = "not dry (the Drought Monitor class None), D0, D1, D2, D3, D4; empty before the first map (4 January 2000)"
FLOW = "not low, F0 (30th percentile or lower), F1 (20th), F2 (10th), F3 (5th), F4 (2nd); empty when the gage has no percentile"
PCT = "percentile of the 7-day mean flow against the same days of the year (plus and minus 15 days) in the reference years"
NQ = ("from the annual minimum 7-day mean flows of the climatic years (1 April to 31 March) in the daily record since 1980: "
      "log-Pearson Type III fitted to the logarithms of the non-zero minima, with the conditional probability adjustment "
      "for years of zero flow. Empty with fewer than 10 complete climatic years. Computed by RIFFLE from that record: "
      "not the published USGS value, which uses the whole record of the gage")

L1 = [
    ("impact_id", "", "Identifier of the report in the NDMC Drought Impact Reporter."),
    ("start_date", "date", "Start date of the impact as filed."),
    ("end_date", "date", "End date of the impact."),
    ("end_date_known", "", "reported: the end date was filed with the report; estimated: it was not, and end_date is a placeholder."),
    ("post_date", "date", "Date the report was posted."),
    ("year", "", "Year of start_date."),
    ("month", "", "Month of start_date."),
    ("tier", "", "1 river and streamflow; 2 lake, reservoir or estuary only. Tier 3 (groundwater only) is not in the catalogue."),
    ("domain", "", "Water bodies the text is about: river, lake_reservoir, estuary, groundwater, joined by semicolons."),
    ("report_confidence", "", "Confidence that the report is about a water body: high (two or more impact types and a water body), medium (two impact types or a named water body), low."),
    ("classes", "", "Impact types matched in the text (engine/lowflow_filter.py), joined by semicolons: streamflow_terms, river_low, dry_streams, navigation, hydropower, instream_ecology, river_recreation, water_rights_diversions, water_supply_surface, lake_reservoir_levels, groundwater_springs."),
    ("sectors", "", "Impact categories of the Drought Impact Reporter, joined by semicolons."),
] + [(c, "0/1", f"Report filed under the category {SECTOR_LABEL[c]}.") for c in CATEGORIES] + [
    ("title", "", "Title of the report, markup removed."),
    ("states", "", "States of the reported places, postal codes joined by semicolons."),
    ("levels", "", "Kinds of place filed with the report: City, County, State."),
    ("n_counties", "", "Number of counties filed with the report."),
    ("n_cities", "", "Number of cities filed with the report."),
    ("county_fips_list", "", "FIPS codes of the counties, joined by semicolons."),
    ("city_list", "", "Names of the cities, joined by semicolons."),
    ("waterbodies", "", "Rivers, creeks, lakes and reservoirs named in the text, joined by semicolons."),
    ("flow_cfs_text", "", "Flow values quoted in the text, as written."),
    ("percent_of_normal_text", "", "Percent-of-normal statements quoted in the text."),
    ("stage_text", "", "River stage or lake level statements quoted in the text."),
    ("record_low_text", "", "Record-low statements quoted in the text."),
    ("lowest_since_year", "", "Year named in a 'lowest since' statement."),
    ("usdm_level", "", f"U.S. Drought Monitor level of the reported area in the week of start_date: the highest class that, with all worse classes, covers at least half of the area. {USDM}."),
    ("usdm_max_level", "", "Highest class covering at least 10 percent of the reported area in that week."),
    ("usdm_dsci", "0-500", "Drought Severity and Coverage Index of the reported area in that week."),
    ("usdm_basis", "", "Area the level was computed over: counties (the counties of the report) or states (statewide reports)."),
    ("best_link", "", "Strongest link class of the report to any gage, A to F; empty when the report is linked to no gage."),
    ("n_gages", "", "Number of gages the report is linked to."),
    ("n_episodes", "", "Number of basin episodes the report belongs to."),
    ("description", "", "Text of the report."),
    ("report_sources", "", "Sources cited by the report."),
]

L2 = [
    ("impact_id", "", "Report (Level 1)."),
    ("site_no", "", "USGS site number of the gage."),
    ("episode_id", "", "Episode the link belongs to (Level 3)."),
    ("start_date", "date", "Start date of the report."),
    ("link_class", "", "A named water body, gage on it or below its dam, inside the reported area; B named, gage near the area; C named water body, statewide report; D no water body named, local report, gage inside the area; E no water body named, regional report, basin inside the area; F the report names a water body no gage could be found on, the gage is a proxy on another stream of the same area."),
    ("relation", "", "Position of the gage: within (inside the reported counties or next to the reported city), downstream or upstream of the reported area, statewide, basin inside area; below the named lake or reservoir when the report names a lake and the gage is the first one below its dam or outlet (engine/reference/reservoir_gages.csv), in which case link_class gives the position: A inside the reported area, B within 150 km of it, C statewide report."),
    ("matched_name", "", "Water body named in the report that the link rests on: a river whose name is the stream of the gage, a lake that the station name places the gage on or at the outlet of, a lake or reservoir of the crosswalk, or both, separated by a semicolon, when the report names the river and the lake; empty for classes D, E and F."),
    ("waterbody_id", "", "For a link through the lake and reservoir crosswalk, the dam (NID and its identifier in the National Inventory of Dams) or the lake with no dam (GNIS and its identifier in the Geographic Names Information System, or NHD and the permanent identifier of the NHD waterbody where it has none) the link goes through: the key of engine/reference/reservoir_gages.csv, which holds the source and the distance from the dam to the gage. Empty for every other link. Flow at these gages is regulated."),
    ("dist_km", "km", "Distance from the gage to the reported counties or city; 0 when inside."),
    ("basin_frac", "0-1", "Share of the basin area inside the reported counties."),
    ("impact_frac", "0-1", "Share of the reported counties' area inside the basin."),
    ("n_counties", "", "Number of counties filed with the report."),
    ("n_cities_in_basin", "", "Number of reported cities that lie inside the basin."),
    ("flow_cfs_report", "cfs", "USGS daily mean flow on start_date (nearest day with data, at most 3 days away)."),
    ("pct7_report", "0-100", f"On start_date (same rule): {PCT}."),
    ("pct7_min30", "0-100", "Lowest such percentile in the 30 days up to start_date."),
    ("flow_level_report", "", f"Flow level of pct7_min30: {FLOW}."),
    ("days_below_p20_prior90", "days", "Days with the 7-day flow below the 20th percentile in the 90 days up to start_date."),
    ("usdm_basin_label", "", f"U.S. Drought Monitor level of the basin in the week of start_date. {USDM}."),
    ("dsci_basin_peak30", "0-500", "Highest Drought Severity and Coverage Index of the basin in the 30 days up to start_date."),
    ("nwm_pct7_report", "0-100", "As pct7_report, for the NWM v3.0 retrospective against the model's own climatology. Empty until the extraction is ingested."),
    ("nwm_pct7_min30", "0-100", "As pct7_min30, for the NWM v3.0 retrospective."),
]

L3 = [
    ("episode_id", "", "<USGS site number>-<date of the first report, YYYYMMDD>."),
    ("site_no", "", "USGS site number of the gage."),
    ("station_name", "", "USGS station name."),
    ("state", "", "State of the gage."),
    ("lat", "degrees", "Latitude of the gage (NAD83)."),
    ("lon", "degrees", "Longitude of the gage (NAD83)."),
    ("basin_km2", "km2", "Area of the basin boundary."),
    ("nwm_feature_id", "", "Reach of the National Water Model v3.0 the gage is assimilated at."),
    ("regulation_class_final", "", "Flow regulation: Reference (GAGES-II Ref); minimal regulation evidence; Moderately influenced; Regulated (strong evidence)."),
    ("first_report", "date", "Start date of the first report of the episode."),
    ("last_report", "date", "Start date of the last report of the episode."),
    ("n_reports", "", "Number of reports in the episode. Reports at one gage belong together when they are 120 days apart or less."),
    ("tier", "", "1 when at least one report is about a river or stream; 2 when all are about lakes and reservoirs."),
    ("report_confidence", "", "Best confidence among the reports: high, medium, low."),
    ("best_link", "", "Strongest link class among the reports, A to F."),
    ("link_classes", "", "Link classes present in the episode."),
    ("sectors", "", "Impact categories of the reports, joined by semicolons."),
    ("impact_classes", "", "Impact types of the reports, joined by semicolons."),
    ("spell_start", "date", "Start of the low-flow spell around the reports. A spell is a run of days with the 7-day flow below the 20th percentile (gaps of 14 days or less pooled, at least 14 days long); spells that end no earlier than 90 days before first_report and start no later than 30 days after last_report are taken together. Empty when there is none."),
    ("spell_end", "date", "End of that spell (of the last one when several are taken together)."),
    ("spell_days_below", "days", "Days below the 20th percentile within the spell or spells."),
    ("spell_min_pct7", "0-100", "Lowest 7-day flow percentile within the spell."),
    ("pct7_first_report", "0-100", f"On first_report: {PCT}."),
    ("pct7_min", "0-100", "Lowest such percentile between 30 days before first_report and last_report."),
    ("flow_level", "", f"Flow level of pct7_min: {FLOW}."),
    ("q7_min_cfs", "cfs", "Lowest 7-day mean flow between 30 days before first_report and last_report: the flow behind pct7_min, in cubic feet per second."),
    ("q7q2_cfs", "cfs", "7Q2 of the gage, repeated from the gages table: the lowest 7-day mean flow expected once in 2 years on average."),
    ("q7q10_cfs", "cfs", "7Q10 of the gage, repeated from the gages table: the lowest 7-day mean flow expected once in 10 years on average."),
    ("reached_7q2", "", "yes when q7_min_cfs is at or below q7q2_cfs, no when above. Empty when it cannot be tested: no flow, no statistic, or a statistic of zero."),
    ("reached_7q10", "", "yes when q7_min_cfs is at or below q7q10_cfs, no when above. Empty when it cannot be tested: no flow, no statistic, or a statistic of zero (a stream that goes dry at least one year in ten)."),
    ("usdm_first_report", "", f"U.S. Drought Monitor level of the basin in the week of first_report. {USDM}."),
    ("usdm_peak", "", "Worst level of the basin between 30 days before first_report and last_report."),
    ("dsci_peak", "0-500", "Highest Drought Severity and Coverage Index of the basin over the same period; -1 before the first map."),
    ("condition", "", "low flow and drought (pct7_min at or below 20 and usdm_peak D1 or worse); low flow, no drought; drought, flow not low; neither; no flow record."),
    ("window_start", "date", "Start of the data window: 180 days before first_report, or 30 days before spell_start when that is earlier."),
    ("window_end", "date", "End of the data window: 90 days after last_report, or 30 days after spell_end when that is later; never later than the last day of the downloaded flow record."),
    ("window_days", "days", "Length of the data window."),
    ("usgs_coverage", "0-1", "Share of the days of the window with a USGS daily flow."),
    ("nwm_retro_coverage", "0-1", "Share of the days of the window inside the NWM v3.0 retrospective (1 February 1979 to 31 January 2023)."),
    ("nwm_days", "days", "Days of the window with both USGS and NWM flow. 0 until the extraction is ingested."),
    ("nwm_pct7_min", "0-100", "As pct7_min, for the NWM v3.0 retrospective against the model's own climatology."),
    ("nwm_flow_level", "", "Flow level of nwm_pct7_min."),
    ("nwm_kge_window", "", "Kling-Gupta efficiency (Gupta et al., 2009) of the NWM daily flow against USGS over the window. Empty with fewer than 30 days of both, or when either series is constant."),
    ("nwm_kge_inv_window", "", "Kling-Gupta efficiency on inverse flow, 1 / (flow + one hundredth of the mean observed flow of the window): the low-flow counterpart of nwm_kge_window (Pushpalatha et al., 2012; Garcia et al., 2017)."),
    ("nwm_bias_pct_window", "percent", "Bias of the NWM mean flow against USGS over the window."),
    ("impact_ids", "", "Reports of the episode, joined by semicolons."),
]

GAGES = [
    ("site_no", "", "USGS site number."),
    ("station_name", "", "USGS station name."),
    ("state", "", "State of the gage."),
    ("huc8", "", "Eight-digit hydrologic unit of the gage."),
    ("lat", "degrees", "Latitude of the gage (NAD83)."),
    ("lon", "degrees", "Longitude of the gage (NAD83)."),
    ("drain_area_sqkm", "km2", "Drainage area reported by USGS."),
    ("basin_area_sqkm_gpkg", "km2", "Area of the basin boundary in the source file."),
    ("size_class", "", "Very small (<50), Small (50-500), Medium (500-5,000), Large (>5,000) km2."),
    ("nwm_feature_id", "", "Reach of the National Water Model v3.0 the gage is assimilated at."),
    ("stream_order", "", "Stream order of that reach."),
    ("nwps_lid", "", "National Water Prediction Service location identifier, when the gage is a forecast point."),
    ("rfc", "", "River Forecast Center."),
    ("regulation_class_final", "", "Flow regulation class, from GAGES-II, the National Inventory of Dams, USGS peak-flow codes and NWM reservoirs."),
    ("in_gagesii", "", "The gage is in GAGES-II."),
    ("gagesii_class", "", "Ref or Non-ref in GAGES-II."),
    ("nid_storage_mm", "mm", "Dam storage upstream as depth over the basin."),
    ("nwm_managed_reservoir_upstream", "", "A reservoir of the National Water Model lies upstream."),
    ("dv_begin", "date", "First day of the USGS daily record."),
    ("dv_end", "date", "Last day of the USGS daily record when the inventory was made."),
    ("record_years", "years", "Length of the daily record."),
    ("active_2026", "", "The gage reported daily flow in 2026."),
    ("stream", "", "Stream name read from the station name, used for name matching."),
    ("county_fips", "", "County the gage is in."),
    ("basin_km2", "km2", "Area of the basin boundary as used in the overlap with counties."),
    ("flow_status", "", "ok: daily flow and percentiles; short record: daily flow, fewer than 10 years, no percentile; no daily record; empty: no report is linked to the gage, flow not fetched."),
    ("percentile_reference", "", "basis: 1991 to 2020; record: whole record (the basis holds fewer than 10 years); short: no percentile."),
    ("reference_years", "years", "Years of data in the reference."),
    ("zero_share", "0-1", "Share of days with zero flow since 1980."),
    ("q7q10_cfs", "cfs", f"7Q10: the lowest 7-day mean flow expected once in 10 years on average, {NQ}. 0 when at least one year in ten has a zero minimum."),
    ("q7q2_cfs", "cfs", "7Q2: the lowest 7-day mean flow expected once in 2 years on average, same method. 0 when at least every other year has a zero minimum."),
    ("nq_years", "years", "Complete climatic years behind q7q10_cfs and q7q2_cfs (at least 360 daily values each)."),
    ("nq_first_year", "", "First of those climatic years, named by the calendar year it starts in."),
    ("nq_last_year", "", "Last of those climatic years."),
    ("nq_zero_years", "years", "Climatic years whose minimum 7-day flow is zero."),
    ("nwm_retro_extracted", "", "The NWM v3.0 retrospective has been ingested for the reach of this gage."),
    ("n_episodes", "", "Episodes at the gage."),
    ("n_reports", "", "Reports in those episodes."),
    ("best_link", "", "Strongest link class at the gage."),
    ("first_report", "date", "Earliest report linked to the gage."),
    ("last_report", "date", "Latest report linked to the gage."),
]

TABLES = {"RIFFLE_L1_impacts.csv": L1, "RIFFLE_L2_links.csv": L2, "RIFFLE_L3_episodes.csv": L3, "RIFFLE_gages.csv": GAGES}


def write():
    rows, missing = [], []
    for name, spec in TABLES.items():
        f = CATALOGUE / name
        cols = list(pd.read_csv(f, nrows=0, encoding="utf-8-sig").columns) if f.exists() else [c for c, _, _ in spec]
        known = {c: (u, d) for c, u, d in spec}
        for c in cols:
            if c in known:
                rows.append((name, c, known[c][0], known[c][1]))
            else:
                missing.append(f"{name}:{c}")
                rows.append((name, c, "", ""))
    with open(CATALOGUE / "DATA_DICTIONARY.csv", "w", newline="", encoding="utf-8-sig") as h:
        w = csv.writer(h)
        w.writerow(["table", "column", "unit", "definition"])
        w.writerows(rows)
    log(f"data dictionary: {len(rows)} columns in {len(TABLES)} tables" + (f"; NOT DOCUMENTED: {', '.join(missing)}" if missing else ""))
    return missing


if __name__ == "__main__":
    write()
