"""Live signal tape: which buy/sell triggers are active on the last completed close.

Everything here is descriptive and causal. Evidence comes from ``evidence.load()``. The
agreement score is shown only as a count; ``research`` found it has no monotone relationship
with forward returns, and the payload carries that finding so the UI cannot hide it.
"""
from . import oracle as ORC
from . import pricemap as PM
from . import confidence as CF
from . import signals as S
from .evidence import load as load_evidence

RECENT = 10
LOG_SESSIONS = 20


def build_tape(bars, benchmark_pairs=()):
    x, trig = S.compute(bars, benchmark_pairs)
    n = x.n
    if n < S.WARMUP + 1 or not x.atr[-1]:
        return None
    i = n - 1
    vm = CF.live_vm(x.c)
    model = CF.load_model()
    odds = lambda k, side: CF.odds(vm, k, side, model)
    st = S.stances(trig)
    evidence = load_evidence()
    rows, fires = [], []
    for d, _ in S.SIGNALS:
        t, stance = trig[d.id], st[d.id][i]
        last = None
        for k in range(i, max(-1, i - d.ttl), -1):
            if t['buy'][k] or t['sell'][k]:
                last = k
                break
        year = slice(max(S.WARMUP, n - 252), n)
        ev = (evidence or {}).get('signals', {}).get(d.id)
        rows.append({
            'id': d.id, 'name': d.name, 'family': d.family, 'buy_rule': d.buy, 'sell_rule': d.sell,
            'state': 'buy' if stance > 0 else 'sell' if stance < 0 else 'none',
            'fired_today': 'buy' if t['buy'][i] else 'sell' if t['sell'][i] else None,
            'age': None if last is None or stance == 0 else i - last,
            'ttl': d.ttl, 'hold': d.hold, 'plain_buy': S.PLAIN[d.id][0], 'plain_sell': S.PLAIN[d.id][1],
            'buys_1y': sum(t['buy'][year]), 'sells_1y': sum(t['sell'][year]),
            'evidence': ev})
        for k in range(max(S.WARMUP, n - RECENT), n):
            for side in ('buy', 'sell'):
                if t[side][k]:
                    fires.append({'date': x.dates[k], 'id': d.id, 'name': d.name, 'side': side.upper(),
                                  'close': x.c[k], 'atr14': x.atr[k], 'plain': S.PLAIN[d.id][0 if side == 'buy' else 1],
                                  'odds': odds(k, side)})
    fa = S.fresh_arrays(trig, n)
    dial = {}
    dial_evidence = (evidence or {}).get('dial', {})
    for setting in S.DIAL:
        ser = S.dial_series(fa, setting, n)
        state = ser[i]
        since = 0
        while since < i and ser[i - since] == state:
            since += 1
        drivers = []
        if state != 'neutral':
            for d, _ in S.SIGNALS:
                for k in range(i, max(-1, i - S.FRESH), -1):
                    if trig[d.id][state][k]:
                        drivers.append({'id': d.id, 'name': d.name, 'family': d.family, 'age': i - k})
                        break
        flips = [k for k in range(S.WARMUP, n) if ser[k] != 'neutral' and ser[k] != ser[k - 1]]
        dial[setting] = {'state': state, 'since': since, 'drivers': drivers, 'rule': S.DIAL_RULES[setting],
                         'last_call': {'date': x.dates[flips[-1]], 'side': ser[flips[-1]], 'sessions_ago': i - flips[-1]} if flips else None,
                         'calls_1y': sum(1 for k in flips if k >= n - 252), 'evidence': dial_evidence.get(setting),
                         'odds': odds(i, state) if state != 'neutral' else None}
    dial['counts'] = {'net': fa['buys'][i] - fa['sells'][i], 'buys': fa['buys'][i], 'sells': fa['sells'][i],
                      'fam_buys': fa['fam_buys'][i], 'fam_sells': fa['fam_sells'][i], 'fresh_sessions': S.FRESH}
    # Plain-English log of every trigger in the last LOG_SESSIONS sessions, newest day first.
    log = []
    for k in range(n - 1, max(S.WARMUP - 1, n - 1 - LOG_SESSIONS), -1):
        day = []
        for d, _ in S.SIGNALS:
            for side in ('buy', 'sell'):
                if trig[d.id][side][k]:
                    day.append({'id': d.id, 'name': d.name, 'family': d.family, 'side': side.upper(),
                                'plain': S.PLAIN[d.id][0 if side == 'buy' else 1], 'odds': odds(k, side)})
        if day:
            log.append({'date': x.dates[k], 'close': x.c[k], 'change_pct': x.c[k] / x.c[k - 1] - 1,
                        'sessions_ago': i - k, 'fires': day})
    # Every call onset for the chart, per setting.
    calls = {}
    for setting in S.DIAL:
        ser = S.dial_series(fa, setting, n)
        calls[setting] = [{'time': x.dates[k], 'side': ser[k], 'grade': (odds(k, ser[k]) or {}).get('grade')}
                          for k in range(S.WARMUP, n) if ser[k] != 'neutral' and ser[k] != ser[k - 1]]
    oracle = ORC.read(x, i, dial['balanced']['state'])
    pricemap = PM.build(x, (evidence or {}).get('structure'))
    score, parts = S.conviction_at(st, i)
    c, a = x.c[i], x.atr[i]
    buys = [r['id'] for r in rows if r['state'] == 'buy']
    sells = [r['id'] for r in rows if r['state'] == 'sell']
    return {
        'as_of': x.dates[i], 'rule_version': S.RULE_VERSION, 'calls': calls, 'log': log,
        'confidence': model and {'buy': odds(i, 'buy'), 'sell': odds(i, 'sell'), 'tested': model['tested'],
                                 'stocks': model['stocks'], 'barrier': model['barrier'],
                                 'table': {sd: [{k: b[k] for k in ('band', 'from', 'to', 'win', 'r', 'calls', 'every_day_win')}
                                                for b in model['sides'][sd]['bands']] for sd in ('buy', 'sell')},
                                 'grades': [list(g) for g in CF.GRADES]},
        'rows': rows, 'dial': dial, 'oracle': oracle, 'pricemap': pricemap, 'recent_fires': sorted(fires, key=lambda f: (f['date'], f['id']), reverse=True),
        'active_buys': len(buys), 'active_sells': len(sells), 'total': len(rows),
        'agreement': {'score': score, 'label': S.conviction_label(score),
                      'families': {k: round(v, 3) for k, v in parts.items()}},
        'generic_plan': {'reference': c, 'atr14': a, 'stop': c - 2 * a, 'target': c + 4 * a,
                         'risk_pct': 2 * a / c,
                         'rule': 'Stop 2 ATR below the signal close, target 4 ATR above, raise-only trail after +1R, '
                                 'time exit per signal, next-open fill. The same plan used in the research replay.'},
        'evidence': evidence and {k: v for k, v in evidence.items() if k != 'signals'},
        'note': ('Sell means exit or avoid a long; it is not a short recommendation. '
                 'Triggers fire on the first bar a condition becomes true.'),
    }


_DIRECTION = {'Buy setup': 1, 'Long': 1, 'Buy': 1, 'Strong buy': 1, 'Buy bias': 1,
              'Exit / avoid': -1, 'Sell': -1, 'Strong sell': -1, 'Sell bias': -1}
_BIAS = {'buy': 'Buy bias', 'sell': 'Sell bias', 'neutral': 'Neutral'}


def reconcile(model):
    """Line up every method's current call. Disagreement is reported, never averaged away."""
    calls = []
    def add(source, label):
        if label:
            calls.append({'source': source, 'call': label, 'direction': _DIRECTION.get(label, 0)})
    add('Swing engine', (model.get('swing') or {}).get('label'))
    add('Trend rider', (model.get('rider') or {}).get('label'))
    dial = (model.get('signals') or {}).get('dial') or {}
    for setting in ('balanced', 'active'):
        if setting in dial:
            add(f'Signal dial · {setting.title()}', _BIAS[dial[setting]['state']])
    add('Legacy monthly vote', (model.get('stance') or {}).get('label'))
    dirs = {c['direction'] for c in calls}
    return {'calls': calls, 'disagree': 1 in dirs and -1 in dirs,
            'note': 'These methods use different horizons and rules. None has confirmed predictive edge '
                    '(see the evidence panel); a disagreement is information about uncertainty, not a tie to break.'}
