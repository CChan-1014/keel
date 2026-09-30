"""Causal, benchmark-aware price estimates with empirical error bands.

Every model choice uses only forecasts whose outcomes were already observed.
Bands use past errors of that complete selection policy. They are empirical
ranges, not guaranteed probabilities. The old blend's trend component is a
comparator, not a calibrated forecast.
"""
import math
from .engine import _linreg, quantile

MODELS = ('No change', '21d / quarter drift', '63d / quarter drift', '63d / half drift')


def forecast_history(bars, horizon):
    closes = [b['close'] for b in bars]
    predictions, errors, selected, intervals = {}, {}, {}, {}
    for i in range(251,len(bars)):
        fits = {n:_linreg([math.log(c) for c in closes[i-n+1:i+1]]) for n in (21,63,252)}
        values = {'No change':closes[i]}
        for name,n,shrink in ((MODELS[1],21,0.25),(MODELS[2],63,0.25),(MODELS[3],63,0.5)):
            values[name] = closes[i]*math.exp(max(-1.5,min(1.5,fits[n][0]*horizon*shrink)))
        values['Original trend component'] = sum(
            weight*math.exp(fits[n][1]+fits[n][0]*(n-1+horizon)) for n,weight in ((63,0.6),(252,0.4)))
        predictions[i] = values
        # Non-overlapping completed horizons; never use tomorrow's outcome.
        past = list(range(i-horizon, max(251,i-756)-1, -horizon))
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


def build_forecasts(bars, horizons=(5,10,21,63)):
    if len(bars) < 252: return []
    result = []
    for h in horizons:
        predictions, errors, choices, bands = forecast_history(bars,h)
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
        result.append({'sessions':h, 'as_of':bars[-1]['date'], 'price':predictions[last]['Adaptive'],
                       'selected':choices[last], 'low':interval[0] if interval else None,
                       'high':interval[1] if interval else None, 'nominal_coverage':0.80,
                       'measured_coverage':sum(covered)/len(covered) if covered else None,
                       'coverage_n':len(covered), 'evaluation':stats,
                       'evaluation_from':bars[origins[0]]['date'] if origins else None,
                       'evaluation_to':bars[origins[-1]+h]['date'] if origins else None,
                       'note':'Empirical 10th–90th percentile forecast errors; limited and dependent history, no probability guarantee.'})
    return result
