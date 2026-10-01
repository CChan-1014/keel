"""Seasonality: what the same calendar window did in earlier years.

Descriptive and deliberately humble. A stock with ten years of history has about nine or ten
observations per calendar slice, so almost nothing can be distinguished from chance. Six slices are
examined (four quarters and two forward windows), so a result must clear a Bonferroni-adjusted
bar (0.05 / 6) before it is called more than noise. Everything is causal: only completed periods
are used, and the "forward window" for today uses only years that have already happened.
"""
import math
from datetime import date, timedelta

from .stats import student_t_p

SLICES_EXAMINED = 6
ALPHA = 0.05 / SLICES_EXAMINED


def _stats(rets, baseline=0.0):
    """Raw summary plus a test of whether the mean differs from ``baseline`` (the average window)."""
    n = len(rets)
    if n < 3:
        return {'n': n}
    mean = sum(rets) / n
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (n - 1))
    t = (mean - baseline) / (sd / math.sqrt(n)) if sd else None
    p = student_t_p(t, n - 1) if t is not None else None
    srt = sorted(rets)
    return {'n': n, 'mean': mean, 'edge': mean - baseline, 'baseline': baseline, 'median': srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2,
            'hit': sum(r > 0 for r in rets) / n, 'sd': sd, 't': t, 'p': p, 'min': srt[0], 'max': srt[-1],
            'distinguishable': bool(p is not None and p < ALPHA)}


def _close_on_or_before(bars, day):
    lo, hi, best = 0, len(bars) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if bars[mid]['date'] <= day:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


def _quarter_end(year, q):
    m = q * 3
    return date(year, m, 31 if m in (3, 12) else 30).isoformat()


def build_seasonality(bars, benchmark_pairs=()):
    if len(bars) < 400:
        return None
    first, last = bars[0]['date'], bars[-1]['date']
    last_d = date.fromisoformat(last)
    bench = [{'date': d, 'close': c} for d, c in sorted(dict(benchmark_pairs).items())]
    out = {'as_of': last, 'quarters': {}, 'forward': {}}

    def period_return(series, d0, d1):
        a, b = _close_on_or_before(series, d0), _close_on_or_before(series, d1)
        if a is None or b is None or series[b]['date'] <= series[a]['date'] or series[b]['date'] > d1:
            return None
        return series[b]['close'] / series[a]['close'] - 1

    qrows = {}
    for q in (1, 2, 3, 4):
        rows = []
        for y in range(date.fromisoformat(first).year, last_d.year + 1):
            start = _quarter_end(y - 1, 4) if q == 1 else _quarter_end(y, q - 1)
            end = _quarter_end(y, q)
            if end > last or start < first[:0] + (date.fromisoformat(first) - timedelta(days=4)).isoformat():
                continue
            r = period_return(bars, start, end)
            if r is None:
                continue
            rows.append({'year': y, 'return': r, 'bench': period_return(bench, start, end) if bench else None})
        qrows[q] = rows
    all_q = [x['return'] for rows in qrows.values() for x in rows]
    base_q = sum(all_q) / len(all_q) if all_q else 0.0
    for q, rows in qrows.items():
        s = _stats([x['return'] for x in rows], base_q)
        both = [x['return'] - x['bench'] for x in rows if x['bench'] is not None]
        s['vs_bench_mean'] = sum(both) / len(both) if len(both) >= 3 else None
        s['years'] = rows
        out['quarters'][f'Q{q}'] = s
    out['average_quarter'] = base_q

    # Same-calendar-date forward windows: from this date in each earlier year, 21 and 42 sessions ahead.
    for label, h in (('1m', 21), ('2m', 42)):
        rows = []
        allfwd = [bars[i + h]['close'] / bars[i]['close'] - 1 for i in range(len(bars) - h)]
        baseline = sum(allfwd) / len(allfwd)
        for y in range(date.fromisoformat(first).year, last_d.year):
            try:
                day = date(y, last_d.month, last_d.day).isoformat()
            except ValueError:
                day = date(y, last_d.month, 28).isoformat()
            i = _close_on_or_before(bars, day)
            if i is None or bars[i]['date'] < (date.fromisoformat(day) - timedelta(days=5)).isoformat() or i + h >= len(bars):
                continue
            r = bars[i + h]['close'] / bars[i]['close'] - 1
            j = _close_on_or_before(bench, bars[i]['date']) if bench else None
            k = _close_on_or_before(bench, bars[i + h]['date']) if bench else None
            b = bench[k]['close'] / bench[j]['close'] - 1 if j is not None and k is not None and k > j else None
            rows.append({'year': y, 'start': bars[i]['date'], 'return': r, 'bench': b})
        s = _stats([x['return'] for x in rows], baseline)
        both = [x['return'] - x['bench'] for x in rows if x['bench'] is not None]
        s['vs_bench_mean'] = sum(both) / len(both) if len(both) >= 3 else None
        s['years'] = rows
        out['forward'][label] = s
    out['slices_examined'] = SLICES_EXAMINED
    out['alpha'] = ALPHA
    out['note'] = (f"Compared with the average window over the whole history (so a stock that simply rose is not credited). Only completed years, about {max(s.get('n', 0) for s in out['quarters'].values())} observations per slice. "
                   f"Six slices are examined, so a pattern must reach p < {ALPHA:.4f} to be called distinguishable from chance. "
                   "A seasonal average is context for the next weeks, not a forecast.")
    return out
