# NWM v3.0 retrospective at the RIFFLE gages

The catalogue needs the modelled daily flow at the reach of every gage for the whole retrospective run
(February 1979 to January 2023): the model's own percentiles are computed against the model's own climatology,
so the windows of the episodes alone are not enough.

The archive is chunked 672 hours by 30,000 reaches, and the 8,171 gage reaches are spread over 92 of its 93
reach chunks. Extracting them therefore reads nearly all of the streamflow variable once: about **290 GB**
over the network (52,800 chunks of 5.5 MB on average), **under 1 GB** written.

## What to run

```bash
git clone https://github.com/MAbdelkader94/Low_Flow_Compendium-.git
cd Low_Flow_Compendium-/idas
pip install xarray zarr s3fs dask pandas pyarrow

python nwm_retro_v3_extract.py --test          # one month, 40 reaches: checks access, prints a time estimate
python nwm_retro_v3_extract.py --workers 48    # full run; stop and restart at will, finished years are skipped
```

Only this folder is needed on IDAS (`nwm_retro_v3_extract.py` and `nwm_reaches.csv`); cloning the whole
repository just puts the output where the pipeline expects it. `nwm_retro_v3_extract.ipynb` runs the same
commands from a notebook and adds a check of the result. For a run that survives a closed session, use
`tmux` or `nohup python nwm_retro_v3_extract.py --workers 48 > extract.log &`.

| Option | Default | Meaning |
|---|---|---|
| `--test` | off | August 2012 at 40 reaches, written to `test_nwm_retro_v3_daily.parquet` |
| `--years FIRST LAST` | 1979 2023 | Years to extract. `--years 1991 2023` is the least the catalogue needs (reference period and episodes) |
| `--workers N` | 32 | Download threads |
| `--out DIR` | `../data/nwm_retro_v3` | Where the yearly files go |
| `--reaches FILE` | `nwm_reaches.csv` | Reach list, written by `engine/10_idas_inputs.py` |

## How long

Measured on a workstation with a fast link, 24 threads: one year at all 8,171 reaches took 110 seconds and
gave a 7.4 MB file. The full run is 45 such years, so about an hour and a half there. `--test` prints an
estimate for the machine it runs on. Memory stays under about 4 GB at 32 workers.

The catalogue's own extraction (3 December 2026) took 76 minutes on that workstation, as two processes of 24
threads started side by side (`--years 1979 2000` and `--years 2001 2023`). The link was the limit, so the
split gained little: about 190 seconds per year in each process.

## What comes out

`nwm_retro_v3_daily_<year>.parquet`, one per year, long format:

| Column | Type | Meaning |
|---|---|---|
| `feature_id` | int64 | NWM reach |
| `date` | date | Day in the local standard time of the gage (UTC offset = round(longitude / 15) hours) |
| `q_cms` | float32 | Mean of the hourly streamflow of that day, m3/s |

Days with fewer than 20 hourly values are dropped; that only touches the first and the last day of the run.
A few reaches carry missing values in the archive and come out shorter or empty.

## Handing it back

Copy the 45 files to `data/nwm_retro_v3/` of the repository on the machine that builds the site (the folder is
not tracked by git), then:

```bash
cd engine
python 07_flow_metrics.py      # ingests the files, model percentiles and skill per gage
python 08_build_catalogue.py   # model fields of every link and episode
python 09_build_site.py        # modelled flow in the explorer and in the download packages
```

Nothing else changes: until the files are there every modelled field is empty and the explorer says
"awaiting extraction"; once they are, the same pages show the model next to the observations.
