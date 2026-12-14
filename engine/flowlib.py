"""Low-flow metrics shared by the pipeline and by the generated user scripts.

Everything is built on the 7-day mean flow and its percentile against the same time of year (variable threshold
method): a value of 8 means that in the reference years only 8 percent of the 7-day flows within plus or minus
doy_window days of this calendar day were this low or lower.

Next to it, the annual low-flow statistics used in state low-flow reports and permits: the 7Q10 and the 7Q2, the lowest
7-day mean flow expected once in 10 and once in 2 years. They are one value per gage and do not follow the time of year.
"""
import numpy as np
import pandas as pd

QS = (2, 5, 10, 20, 30, 50)          # percentiles stored as day-of-year thresholds
# flow level, same percentile classes the U.S. Drought Monitor uses for streamflow
LEVEL_EDGES = (30, 20, 10, 5, 2)     # F0 <=30, F1 <=20, F2 <=10, F3 <=5, F4 <=2


def flow_level(pct):
    """0 not low, 1 F0, 2 F1, 3 F2, 4 F3, 5 F4; -1 unknown. Scalar or array."""
    p = np.asarray(pct, dtype=float)
    out = np.zeros(p.shape, dtype=np.int8)
    for k, e in enumerate(LEVEL_EDGES, start=1):
        out[p <= e] = k
    out[np.isnan(p)] = -1
    return out if out.ndim else int(out)


def doy_percentile(q7, basis, window=15, min_years=10):
    """Day-of-year percentile of a daily series (pandas Series, DatetimeIndex, daily frequency).

    Returns (pct Series, thresholds array of shape (366, len(QS)), basis label, years in the basis).
    The reference is `basis` (start, end) when it holds at least min_years of data, else the whole record,
    else there is no percentile ('short')."""
    b = q7.loc[basis[0]:basis[1]].dropna()
    label = "basis"
    if len(b) < min_years * 365:
        b = q7.dropna()
        label = "record"
        if len(b) < min_years * 365:
            return pd.Series(np.nan, index=q7.index), np.full((366, len(QS)), np.nan), "short", round(len(b) / 365.25, 1)
    doy_b = b.index.dayofyear.values
    vals = b.values
    doy = q7.index.dayofyear.values
    v = q7.values
    out = np.full(len(v), np.nan)
    thr = np.full((366, len(QS)), np.nan)
    order = np.argsort(doy_b, kind="stable")
    doy_s, vals_s = doy_b[order], vals[order]
    starts = np.searchsorted(doy_s, np.arange(1, 368))            # starts[k-1]:starts[k] holds day k
    for k in range(1, 367):
        lo, hi = k - window, k + window
        parts = [vals_s[starts[max(lo, 1) - 1]:starts[min(hi, 366)]]]
        if lo < 1:
            parts.append(vals_s[starts[lo + 366 - 1]:starts[366]])
        if hi > 366:
            parts.append(vals_s[starts[0]:starts[hi - 366]])
        ref = np.sort(np.concatenate(parts))
        if len(ref) < 30:
            continue
        thr[k - 1] = np.percentile(ref, QS)
        m = (doy == k) & ~np.isnan(v)
        if m.any():
            out[m] = np.searchsorted(ref, v[m], side="right") / len(ref) * 100
    return pd.Series(out, index=q7.index), thr, label, round(len(b) / 365.25, 1)


def spells(pct, threshold=20, pool_days=14, min_days=14):
    """Low-flow spells: runs of pct below threshold, pooled when the gap is pool_days or shorter, kept when
    min_days or longer. Returns a DataFrame with start, end, days (span), days_below, min_pct."""
    below = (pct.values < threshold) & ~np.isnan(pct.values)
    if not below.any():
        return pd.DataFrame(columns=["start", "end", "days", "days_below", "min_pct"])
    d = np.diff(np.concatenate([[0], below.astype(np.int8), [0]]))
    s, e = np.where(d == 1)[0], np.where(d == -1)[0] - 1          # inclusive ends
    keep_s, keep_e = [s[0]], [e[0]]
    for a, b in zip(s[1:], e[1:]):
        if a - keep_e[-1] - 1 <= pool_days:
            keep_e[-1] = b
        else:
            keep_s.append(a); keep_e.append(b)
    rows = []
    idx = pct.index
    pv = pct.values
    for a, b in zip(keep_s, keep_e):
        if b - a + 1 >= min_days:
            seg = pv[a:b + 1]
            rows.append((idx[a], idx[b], b - a + 1, int(below[a:b + 1].sum()), float(np.nanmin(seg))))
    return pd.DataFrame(rows, columns=["start", "end", "days", "days_below", "min_pct"])


def annual_min_nday(q, n=7, year_start_month=4, min_year_days=360):
    """Annual minimum n-day mean flow, one value per climatic year (pandas Series, DatetimeIndex, daily frequency).

    The climatic year starts on the first day of year_start_month (4: 1 April to 31 March, the year used for low-flow
    frequency so that the low-flow season is not cut in two) and carries the calendar year it starts in. A year counts
    when it has at least min_year_days daily values; an n-day mean needs all n days."""
    q = q.where(q >= 0)
    qn = q.rolling(n, min_periods=n).mean()
    cy = np.where(q.index.month >= year_start_month, q.index.year, q.index.year - 1)
    days = q.groupby(cy).count()
    return qn.groupby(cy).min().reindex(days.index[days >= min_year_days]).dropna()


def lp3_low_flow(mins, years):
    """n-day, T-year low flow (7Q10: 7-day minima, years=10) from annual minima.

    The value the annual minimum falls to or below once in `years` years on average. Log-Pearson Type III fitted by
    moments to the base-10 logarithms of the non-zero minima, with the conditional probability adjustment for years of
    zero flow, as in USGS low-flow frequency reports. Returns 0.0 when zero-flow years are at least that frequent and
    NaN when fewer than three minima are above zero. The sample skew is kept within plus and minus 4."""
    from scipy import stats
    mins = np.asarray(mins, dtype=float)
    mins = mins[np.isfinite(mins)]
    if not len(mins):
        return np.nan
    p = 1.0 / years
    nz = mins[mins > 0]
    p0 = 1 - len(nz) / len(mins)                  # share of years with a zero minimum
    if p <= p0:
        return 0.0
    if len(nz) < 3:
        return np.nan
    x = np.log10(nz)
    m, s = x.mean(), x.std(ddof=1)
    if not s > 0:
        return float(10 ** m)
    g = float(np.clip(stats.skew(x, bias=False), -4, 4))
    pa = (p - p0) / (1 - p0)
    k = stats.pearson3.ppf(pa, g) if abs(g) > 1e-6 else stats.norm.ppf(pa)
    return float(10 ** (m + k * s))


def reached(q7_min, stat):
    """1 when the lowest 7-day flow is at or below the statistic, 0 when above, -1 when it cannot be tested: no flow,
    no statistic, or a statistic of zero (a stream that goes dry that often reaches it every time it is dry)."""
    if q7_min is None or stat is None or np.isnan(q7_min) or np.isnan(stat) or not stat > 0:
        return -1
    return int(q7_min <= stat)


def kge(sim, obs):
    """Kling-Gupta efficiency (Gupta et al., 2009) on paired arrays. NaN with fewer than 30 pairs, when either
    series is constant, or when the observed mean is zero."""
    sim, obs = np.asarray(sim, dtype=float), np.asarray(obs, dtype=float)
    m = np.isfinite(sim) & np.isfinite(obs)
    if m.sum() < 30:
        return np.nan
    s, o = sim[m], obs[m]
    ss, so, mo = s.std(), o.std(), o.mean()
    if not (ss > 0 and so > 0) or mo == 0:
        return np.nan
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.corrcoef(s, o)[0, 1]
    if not np.isfinite(r):
        return np.nan
    return float(1 - np.sqrt((r - 1) ** 2 + (ss / so - 1) ** 2 + (s.mean() / mo - 1) ** 2))


def kge_inverse(sim, obs):
    """Kling-Gupta efficiency on inverse flows, 1 / (q + eps), with eps one hundredth of the mean observed flow
    (Pushpalatha et al., 2012; Garcia et al., 2017): the low-flow counterpart of kge().

    It replaces the KGE on log flows used at first. On log flows the bias term divides by the mean of the logs, which
    depends on the unit of flow and blows up when that mean is near zero (Santos et al., 2018); streams of about 1 cfs
    gave values of minus several thousand. The inverse transform has neither problem: it does not depend on the unit
    and stays defined for intermittent streams, where eps keeps the zeros finite."""
    sim, obs = np.asarray(sim, dtype=float), np.asarray(obs, dtype=float)
    m = np.isfinite(sim) & np.isfinite(obs) & (sim >= 0) & (obs >= 0)
    if m.sum() < 30:
        return np.nan
    eps = obs[m].mean() / 100.0
    if not eps > 0:
        return np.nan
    return kge(1.0 / (sim[m] + eps), 1.0 / (obs[m] + eps))
