"""Statistics used to judge signals: deflated Sharpe, rolling factor betas, the trial ledger.

Deflated Sharpe Ratio: Bailey and Lopez de Prado (2014). It asks whether the best of N
tried strategies still looks skilled once the selection among N, the sample length and the
skew/kurtosis of returns are accounted for. A value above 0.95 is the usual bar.
"""
import json
import math
from pathlib import Path
from statistics import NormalDist

_N = NormalDist()
EULER = 0.5772156649015329


def moments(xs):
    n = len(xs)
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    if sd == 0:
        return m, 0.0, 0.0, 3.0
    z = [(x - m) / sd for x in xs]
    skew = sum(v ** 3 for v in z) / n
    kurt = sum(v ** 4 for v in z) / n          # non-excess kurtosis
    return m, sd, skew, kurt


def sharpe(xs):
    """Per-period (not annualized) Sharpe of a series treated as excess returns."""
    if len(xs) < 3:
        return None
    m, sd, *_ = moments(xs)
    return m / sd if sd else None


def expected_max_sharpe(n_trials, var_sr):
    """Expected maximum per-period Sharpe among ``n_trials`` independent zero-skill trials."""
    if n_trials < 2 or var_sr <= 0:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER) * _N.inv_cdf(1 - 1 / n_trials) +
                                EULER * _N.inv_cdf(1 - 1 / (n_trials * math.e)))


def deflated_sharpe(xs, n_trials, var_sr):
    """Probability that the series' true Sharpe exceeds what the best of ``n_trials`` luck-only
    trials would show. ``xs`` is the per-period series; ``var_sr`` the variance of the per-period
    Sharpe ratios across all trials."""
    if len(xs) < 12:
        return None
    m, sd, skew, kurt = moments(xs)
    if sd == 0:
        return None
    sr = m / sd
    star = expected_max_sharpe(n_trials, var_sr)
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if denom <= 0:
        return None
    return _N.cdf((sr - star) * math.sqrt(len(xs) - 1) / math.sqrt(denom))


def _betacf(a, b, x, itmax=200, eps=3e-14):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, itmax + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a, b, x):
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    ln_front = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    front = math.exp(ln_front)
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def student_t_p(t, df):
    """Two-sided p-value of a t statistic with ``df`` degrees of freedom."""
    if df < 1:
        return None
    return betainc(df / 2, 0.5, df / (df + t * t))


def solve3(a, b):
    """Solve the 3x3 system a x = b by Cramer's rule; None if singular."""
    def det(m):
        return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    d = det(a)
    if abs(d) < 1e-18:
        return None
    out = []
    for k in range(3):
        m = [row[:] for row in a]
        for r in range(3):
            m[r][k] = b[r]
        out.append(det(m) / d)
    return out


def rolling_betas(y, factors, window=252, min_obs=180):
    """Causal rolling OLS (with intercept) of ``y`` on three ``factors``.

    ``y`` and each factor are lists aligned by index with None for missing. The betas at index i
    use observations strictly BEFORE i, so nothing at or after i can influence them. Returns a list
    of 3-tuples (or None)."""
    n = len(y)
    out = [None] * n
    S = {'n': 0, 'x': [0.0] * 3, 'y': 0.0, 'xx': [[0.0] * 3 for _ in range(3)], 'xy': [0.0] * 3}

    def valid(j):
        return y[j] is not None and all(f[j] is not None for f in factors)

    def add(j, sign):
        S['n'] += sign
        S['y'] += sign * y[j]
        for a in range(3):
            xa = factors[a][j]
            S['x'][a] += sign * xa
            S['xy'][a] += sign * xa * y[j]
            for b in range(3):
                S['xx'][a][b] += sign * xa * factors[b][j]

    for i in range(n):
        # window is [i-window, i-1]
        if i - 1 >= 0 and valid(i - 1):
            add(i - 1, 1)
        old = i - 1 - window
        if old >= 0 and valid(old):
            add(old, -1)
        if S['n'] >= min_obs:
            k = S['n']
            mx = [v / k for v in S['x']]
            my = S['y'] / k
            cov = [[S['xx'][a][b] - k * mx[a] * mx[b] for b in range(3)] for a in range(3)]
            cxy = [S['xy'][a] - k * mx[a] * my for a in range(3)]
            out[i] = solve3(cov, cxy)
    return out


LEDGER = Path(__file__).resolve().parents[1] / 'validation' / 'trial_ledger.json'


def ledger_total(path=LEDGER):
    try:
        return sum(r['looks'] for r in json.loads(Path(path).read_text())['rounds'])
    except (OSError, ValueError, KeyError):
        return 0
