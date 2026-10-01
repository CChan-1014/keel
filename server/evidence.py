"""Load the stored research evidence so every live signal carries its own track record.

Files are written by ``python -m server.research`` and ``python -m server.confirm``. If they are
missing or were made with a different rule version, the tape says so instead of implying evidence.
"""
import json
from functools import lru_cache
from pathlib import Path

from . import signals as S

VALIDATION = Path(__file__).resolve().parents[1] / 'validation'


def _read(name):
    try:
        return json.loads((VALIDATION / name).read_text())
    except (OSError, ValueError):
        return None


_VERDICT = {'Promising, unconfirmed': 'Unconfirmed'}


def _side(block):
    h = block['h10']
    a = h['all']
    al = (block.get('alpha') or {}).get('all', {})
    return {'n': a.get('n', 0), 'edge': a.get('mean_edge'), 'ci95': a.get('ci95'), 'hit': a.get('hit'),
            'alpha_edge': al.get('mean_edge'), 'alpha_ci95': al.get('ci95'), 't': al.get('t'), 'dsr': al.get('dsr'),
            'p_bh': al.get('p_bh', a.get('p_bh')), 'verdict': _VERDICT.get(block.get('verdict'), block.get('verdict')),
            'per_year': block['triggers_per_ticker_year'],
            'holdout_time_edge': h['holdout_time'].get('mean_edge'),
            'holdout_ticker_edge': h['holdout_tickers'].get('mean_edge')}


@lru_cache(maxsize=1)
def load():
    ev, conf = _read('signal_evidence.json'), _read('confirmation.json')
    if not ev:
        return None
    out = {'rule_version': ev['rule_version'], 'stale': ev['rule_version'] != S.RULE_VERSION,
           'universe': len(ev['universe']), 'input_sha256': ev['input_sha256'][:16], 'signals': {}}
    for sid, e in ev['signals'].items():
        t = e['trades']
        null = t.get('random_entry_null') or {}
        out['signals'][sid] = {
            'buy': _side(e['buy']), 'sell': _side(e['sell']),
            'trades': {'n': t['trades'], 'mean_r': t.get('mean_r'), 'win_rate': t.get('win_rate'),
                       'null_median': null.get('mean_r_median'), 'p_vs_null': null.get('p')}}
    if conf:
        for sid, row in conf['per_signal'].items():
            out['signals'][sid]['confirm'] = {'trades': row['trades'], 'mean_r': row['mean_r'],
                                              'null_median': row['null_median'], 'p': row['p_vs_null']}
    if ev.get('oracle'):
        o = ev['oracle']
        out['oracle'] = {k: {'n': o[k]['alpha'].get('n'), 'raw_edge': o[k]['raw'].get('mean_edge'), 'raw_ci95': o[k]['raw'].get('ci95'),
                             'alpha_edge': o[k]['alpha'].get('mean_edge'), 'alpha_t': o[k]['alpha'].get('t'),
                             'share': o[k]['share_of_days']} for k in ('bullish', 'neutral', 'bearish')}
        out['oracle'].update({'raw_spread': o.get('raw_spread'), 'alpha_spread': o.get('alpha_spread'), 'ordered': o.get('raw_ordered'),
                              'rule_version': o.get('rule_version')})
    out['structure'] = _read('structure_evidence.json')
    out['hurdles'] = ev.get('hurdles')
    sides = [out['signals'][k][sd] for k in out['signals'] for sd in ('buy', 'sell')]
    out['best'] = {'t': max((x['t'] for x in sides if x.get('t') is not None), default=None),
                   'dsr': max((x['dsr'] for x in sides if x.get('dsr') is not None), default=None),
                   'validated': sum(x.get('verdict') == 'Validated' for x in sides), 'sides': len(sides)}
    out['dial'] = {}
    for name, d in (ev.get('dial') or {}).items():
        side = lambda k: {'calls_per_year': d[k]['calls_per_ticker_year'], 'share_of_days': d[k]['days_in_state'],
                          'n': d[k]['raw']['n'], 'edge': d[k]['raw'].get('mean_edge'), 'ci95': d[k]['raw'].get('ci95'),
                          'alpha_edge': d[k]['alpha'].get('mean_edge'), 't': d[k]['alpha'].get('t'),
                          'focus_n': d[k]['raw']['focus'].get('n'), 'focus_edge': d[k]['raw']['focus'].get('mean_edge')}
        out['dial'][name] = {'rule': d['rule'], 'buy': side('buy'), 'sell': side('sell')}
    c = ev['conviction']
    out['agreement'] = {'monotonic': c['monotonic'], 'bands': {k: c['all'][k].get('mean_edge') for k in c['labels']},
                        'spread': c['spread_strong_buy_minus_strong_sell']}
    if conf:
        h = conf['hypotheses']
        test = lambda k: {'estimate': h[k]['estimate'], 'ci95': h[k]['ci95'], 'p': h[k]['p_one_sided']}
        out['confirmation'] = {'tickers': len(conf['tickers']), 'trend': test('H1_trend_family'),
                               'sell': test('H3_sell_triggers'), 'agreement_monotone': h['H4_agreement_score']['monotone']}
        out['confirmed'] = h['H1_trend_family']['p_one_sided'] < 0.05
    else:
        out['confirmation'] = None
        out['confirmed'] = False
    return out


@lru_cache(maxsize=1)
def ranges():
    """Measured coverage of the shipped range and the volatility range, on the 48 fresh stocks, by horizon and regime."""
    ev = _read('range_evidence.json')
    if not ev:
        return None
    out = {'decision': ev['decision'], 'stocks': ev['decision']['stocks'], 'by_h': {}}
    for hk, block in ev['fresh'].items():
        m = block['methods']
        out['by_h'][int(hk[1:])] = {
            'origins': block['origins'],
            'shipped': {'coverage': m['current']['coverage'], 'score': m['current']['interval_score']},
            'vol': {'coverage': m['range11']['coverage'], 'score': m['range11']['interval_score'],
                    'improvement': -m['range11']['vs_current_pct'], 't': m['range11']['t_stat'],
                    'stocks_better': m['range11']['stocks_better']},
            'regime': {reg: {'shipped': r['current']['coverage'], 'vol': r['range11']['coverage'], 'n': r['origins']}
                       for reg, r in block['by_regime'].items()}}
    return out
