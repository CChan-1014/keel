"""Causal, benchmark-aware price estimates with empirical error bands.

Every model choice uses only forecasts whose outcomes were already observed.
Bands use past errors of that complete selection policy. They are empirical
ranges, not guaranteed probabilities. The old blend's trend component is a
comparator, not a calibrated forecast.
"""
import math
from .engine import quantile
from .sessions import add_sessions
from .volmodel import VolModel, regime_label
from . import evidence

MODELS = ('No change', '21d / quarter drift', '63d / quarter drift', '63d / half drift')


def rolling_fits(closes, windows=(21, 63, 252)):
    """(slope, intercept) of log close on 0..n-1 for the window ending at every bar, from prefix sums.

    Same numbers as engine._linreg on each window (to rounding), in one pass instead of one regression per bar.
    """
    y = [math.log(c) for c in closes]
    s1, s2 = [0.0], [0.0]
    for j, v in enumerate(y):
        s1.append(s1[-1] + v)
        s2.append(s2[-1] + j * v)
    out = {}
    for n in windows:
        mx = (n - 1) / 2
        varx = n * (n * n - 1) / 12
        rows = [None] * len(y)
        for i in range(n - 1, len(y)):
            a = i - n + 1
            sy = s1[i + 1] - s1[a]
            sxy = (s2[i + 1] - s2[a]) - a * sy          # sum of (j - a) * y_j over the window
            my = sy / n
            slope = (sxy - n * mx * my) / varx
            rows[i] = (slope, my - slope * mx)
        out[n] = rows
    return out


def forecast_history(bars, horizon, fits_by_n=None):
    closes = [b['close'] for b in bars]
    fits_by_n = fits_by_n or rolling_fits(closes)
    predictions, errors, selected, intervals = {}, {}, {}, {}
    for i in range(251,len(bars)):
        fits = {n:fits_by_n[n][i] for n in (21,63,252)}
        values = {'No change':closes[i]}
        for name,n,shrink in ((MODELS[1],21,0.25),(MODELS[2],63,0.25),(MODELS[3],63,0.5)):
            values[name] = closes[i]*math.exp(max(-1.5,min(1.5,fits[n][0]*horizon*shrink)))
        values['Original trend component'] = sum(
            weight*math.exp(fits[n][1]+fits[n][0]*(n-1+horizon)) for n,weight in ((63,0.6),(252,0.4)))
        predictions[i] = values
        # Non-overlapping completed horizons; never use tomorrow's outcome.
        # Long horizons need a longer window to reach 20 non-overlapping outcomes for an empirical band.
        past = list(range(i-horizon, max(251,i-(1260 if horizon >= 42 else 756))-1, -horizon))
        name = 'No change'
        if len(past) >= 12:
            losses = {m:sum(abs(predictions[j][m]/closes[j+horizon]-1) for j in past)/len(past) for m in MODELS}
            best = min(MODELS,key=lambda m:losses[m])
            if losses[best] < losses['No change']*0.98:
                name = best
        selected[i] = name
        values['Adaptive'] = values[name]
        # Prequential residuals: each past estimate used its own earlier data.
        calibration = [math.log(closes[j+horizon]/predictions[j]['Adaptive']) for j in past]
        if len(calibration) >= 20:
            intervals[i] = (values['Adaptive']*math.exp(quantile(calibration,0.1)),
                            values['Adaptive']*math.exp(quantile(calibration,0.9)))
        if i+horizon < len(bars):
            errors[i] = {m:abs(v/closes[i+horizon]-1) for m,v in values.items()}
    return predictions, errors, selected, intervals


def build_forecasts(bars, horizons=(5,10,21,42,63)):
    if len(bars) < 252: return []
    result = []
    # range-1.1 (volatility forecast). Failed its pre-registered bar narrowly, so it is shown as an alternative.
    vm = VolModel([b['close'] for b in bars], phi=0.92, lr_window=756, lam=0.97)
    ratio = vm.regime(len(bars)-1)
    regime = regime_label(ratio)
    rev = evidence.ranges()
    fits = rolling_fits([b['close'] for b in bars])
    for h in horizons:
        predictions, errors, choices, bands = forecast_history(bars,h,fits)
        last = len(bars)-1
        # Latest-year origins, disjoint outcome windows. No hyperparameter search on this table.
        origins = list(range(max(251,len(bars)-252),len(bars)-h,h))
        stats = {}
        for name in ('Adaptive','No change','Original trend component'):
            err = [errors[i][name] for i in origins]
            predicted_moves = [(predictions[i][name]/bars[i]['close']-1,
                                bars[i+h]['close']/bars[i]['close']-1) for i in origins]
            directional = [(p,a) for p,a in predicted_moves if abs(p) > 1e-12 and abs(a) > 1e-12]
            stats[name] = {'mape':sum(err)/len(err) if err else None,
                           'direction_accuracy':sum(p*a>0 for p,a in directional)/len(directional) if directional else None,
                           'directional_n':len(directional), 'n':len(err)}
        covered = [bands[i][0] <= bars[i+h]['close'] <= bands[i][1] for i in origins if i in bands]
        interval = bands.get(last)
        # Descriptive one-sigma range from the last 63 sessions of daily log returns; not a probability claim.
        rets = [math.log(bars[k]['close'] / bars[k-1]['close']) for k in range(len(bars)-63, len(bars))]
        mean_r = sum(rets) / len(rets)
        sigma_d = math.sqrt(sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1))
        move = sigma_d * math.sqrt(h)
        result.append({'sessions':h, 'as_of':bars[-1]['date'], 'target_date':add_sessions(bars[-1]['date'], h), 'price':predictions[last]['Adaptive'],
                       'selected':choices[last], 'one_sigma_low':bars[-1]['close']*math.exp(-move), 'one_sigma_high':bars[-1]['close']*math.exp(move),
                       'low':interval[0] if interval else None,
                       'high':interval[1] if interval else None, 'nominal_coverage':0.80,
                       'measured_coverage':sum(covered)/len(covered) if covered else None,
                       'coverage_n':len(covered), 'evaluation':stats,
                       'evaluation_from':bars[origins[0]]['date'] if origins else None,
                       'evaluation_to':bars[origins[-1]+h]['date'] if origins else None,
                       'note':'Empirical 10th–90th percentile forecast errors; limited and dependent history, no probability guarantee.',
                       'vol_range':_vol_range(vm, len(bars)-1, h, ratio, regime, rev)})
    return result


def _vol_range(vm, i, h, ratio, regime, rev):
    band = vm.band(i, h, empirical=False)
    tested = (rev or {}).get('by_h', {}).get(h)
    reg = (tested or {}).get('regime', {}).get(regime) if tested else None
    return {'low': band['low'], 'high': band['high'], 'model': 'range-1.1', 'regime': regime, 'vol_ratio': ratio,
            'tested': None if not tested else {
                'stocks': rev['stocks'], 'origins': tested['origins'], 'passed': rev['decision']['ship'],
                'improvement': tested['vol']['improvement'], 't': tested['vol']['t'], 'stocks_better': tested['vol']['stocks_better'],
                'coverage': tested['vol']['coverage'], 'shipped_coverage': tested['shipped']['coverage'],
                'regime_coverage': reg['vol'] if reg else None, 'regime_shipped_coverage': reg['shipped'] if reg else None,
                'regime_n': reg['n'] if reg else None,
                'decision_t': rev['decision']['t_stat'], 'decision_coverage': rev['decision']['coverage']}}
