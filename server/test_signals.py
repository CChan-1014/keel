import math
import os
import random
import tempfile
import unittest
from pathlib import Path

from . import journal
from . import signals as S
from .evidence import _side
from .research import benjamini_hochberg, bootstrap, events_for, verdict
from .tape import build_tape, reconcile
from .test_engine import _weekdays


def walk(n=800, seed=3, drift=0.0004, vol=0.02):
    rng = random.Random(seed)
    price, out = 100.0, []
    for d in _weekdays(n):
        o = price * (1 + rng.gauss(0, vol / 3))
        c = o * math.exp(rng.gauss(drift, vol))
        hi, lo = max(o, c) * (1 + abs(rng.gauss(0, vol / 3))), min(o, c) * (1 - abs(rng.gauss(0, vol / 3)))
        out.append(dict(date=d, open=o, high=hi, low=lo, close=c, volume=1e6 * (1 + abs(rng.gauss(0, 0.5)))))
        price = c
    return out


def bench_pairs(bars, seed=9):
    rng = random.Random(seed)
    v, out = 100.0, []
    for b in bars:
        v *= math.exp(rng.gauss(0.0003, 0.01))
        out.append((b['date'], v))
    return out


class SignalContractTests(unittest.TestCase):
    def test_no_signal_changes_its_past_when_future_bars_arrive(self):
        bars = walk(900)
        bm = bench_pairs(bars)
        _, full = S.compute(bars, bm)
        for cut in (400, 600, 777):
            _, part = S.compute(bars[:cut], bm)
            for sid in full:
                for side in ('buy', 'sell'):
                    self.assertEqual(full[sid][side][:cut], part[sid][side], f'{sid}/{side} changed at cut {cut}')

    def test_every_signal_fires_somewhere_and_nothing_before_warmup(self):
        bars = walk(2000, seed=5)
        _, trig = S.compute(bars, bench_pairs(bars))
        for sid, t in trig.items():
            self.assertFalse(any(t['buy'][:S.WARMUP]) or any(t['sell'][:S.WARMUP]), sid)
        rare = {'golden_cross', 'climax', 'gap', 'gap_fill'}  # need regime changes / volume spikes; covered by constructed cases
        silent = [sid for sid, t in trig.items() if sid not in rare and not (any(t['buy']) and any(t['sell']))]
        self.assertEqual(silent, [])

    def test_gap_and_climax_fire_on_constructed_cases(self):
        bars = walk(320, seed=1, drift=0, vol=0.001)
        for b in bars:
            b.update(open=100, high=100.5, low=99.5, close=100, volume=1e6)
        bars[300].update(open=104, high=106, low=103.5, close=105.5, volume=3e6)          # gap up, closes up, 3x volume
        bars[310].update(open=93, high=93.5, low=88, close=92.5, volume=3e6)              # capitulation: deep under EMA21
        _, trig = S.compute(bars)
        self.assertTrue(trig['gap']['buy'][300])
        self.assertTrue(trig['climax']['buy'][310])

    def test_triggers_are_onsets_not_states(self):
        self.assertEqual(S._onset([False, True, True, False, True]), [False, True, False, False, True])

    def test_donchian_buy_fires_once_on_the_first_close_above_the_prior_high(self):
        bars = walk(300, seed=1, drift=0, vol=0.001)
        for b in bars[:290]:
            b.update(open=100, high=100.5, low=99.5, close=100, volume=1e6)
        for k in (290, 291):
            bars[k].update(open=101, high=103, low=100.8, close=102 + k - 290, volume=2e6)
        _, trig = S.compute(bars)
        self.assertEqual([i for i, v in enumerate(trig['donchian']['buy']) if v], [290])

    def test_rsi2_buy_requires_price_above_the_200_day(self):
        down = walk(400, seed=2, drift=-0.004, vol=0.01)
        _, trig = S.compute(down)
        ctx, _ = S.compute(down)
        for i, v in enumerate(trig['rsi2']['buy']):
            if v:
                self.assertGreater(ctx.c[i], ctx.sma200[i])

    def test_stance_expires_cancels_and_latest_trigger_wins(self):
        b = [False] * 12
        s = [False] * 12
        b[2], s[5], b[6] = True, True, True
        self.assertEqual(S.stance_series(3, b, s), [0, 0, 1, 1, 1, -1, 1, 1, 1, 0, 0, 0])
        both = [False, True, False, False]
        self.assertEqual(S.stance_series(5, both, both), [0, 0, 0, 0])

    def test_conviction_is_bounded_and_banded(self):
        bars = walk(900)
        _, trig = S.compute(bars, bench_pairs(bars))
        st = S.stances(trig)
        for i in range(S.WARMUP, len(bars), 37):
            score, parts = S.conviction_at(st, i)
            self.assertLessEqual(abs(score), len(S.FAMILIES))
            self.assertEqual(set(parts), set(S.FAMILIES))
        self.assertEqual([S.conviction_label(x) for x in (2, 1, 0, -1, -2)],
                         ['Strong buy', 'Buy', 'Neutral', 'Sell', 'Strong sell'])

    def test_disabled_sides_do_not_vote(self):
        bars = walk(900)
        _, trig = S.compute(bars, bench_pairs(bars))
        none = S.stances(trig, enabled=set())
        self.assertTrue(all(v == 0 for series in none.values() for v in series))

    def test_tape_payload_is_consistent(self):
        bars = walk(900)
        tape = build_tape(bars, bench_pairs(bars))
        self.assertEqual(tape['total'], len(S.SIGNALS))
        self.assertEqual(tape['active_buys'], sum(r['state'] == 'buy' for r in tape['rows']))
        self.assertLess(tape['generic_plan']['stop'], tape['generic_plan']['reference'])
        self.assertIsNone(build_tape(bars[:100]))


class ResearchMathTests(unittest.TestCase):
    def test_benjamini_hochberg_known_values(self):
        adj = benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
        for got, want in zip(adj, [0.02, 0.04, 0.04, 0.02]):
            self.assertAlmostEqual(got, want)

    def test_bootstrap_refuses_tiny_samples_and_centers_on_the_sample(self):
        self.assertEqual(bootstrap([(0, '2020-01-01', '2020-01', 0, 0.01, 0)] * 5), (None, None, None))
        ev = [(i, f'2020-{1 + i % 12:02d}-01', f'{2020 + i // 12}-{1 + i % 12:02d}', 0, 0.02 + 0.01 * ((i % 5) - 2), 0)
              for i in range(240)]
        lo, hi, p = bootstrap(ev, boot=500)
        self.assertLess(lo, 0.02)
        self.assertGreater(hi, 0.02)
        self.assertLess(p, 0.05)

    def test_verdict_rules(self):
        pooled = {'n': 500, 'mean_edge': 0.004, 'p_wrong': 0.9}
        good = {'n': 100, 'mean_edge': 0.003}
        bad = {'n': 100, 'mean_edge': -0.003}
        self.assertEqual(verdict(pooled, 0.05, good, good, t=3.4, dsr=0.97), 'Validated')
        self.assertEqual(verdict(pooled, 0.05, good, good, t=2.4, dsr=0.97), 'Promising, unconfirmed')   # t below 3
        self.assertEqual(verdict(pooled, 0.05, good, good, t=3.4, dsr=0.60), 'Promising, unconfirmed')   # deflated Sharpe too low
        self.assertEqual(verdict(pooled, 0.30, good, good, t=3.4, dsr=0.97), 'Promising, unconfirmed')
        self.assertEqual(verdict(pooled, 0.05, bad, good), 'No edge')
        self.assertEqual(verdict({'n': 500, 'mean_edge': -0.01}, 0.9, bad, bad, t=-2.6), 'Wrong way')
        self.assertEqual(verdict({'n': 500, 'mean_edge': -0.01}, 0.9, bad, bad, t=-0.9), 'No edge')       # negative but not reliable
        self.assertEqual(verdict({'n': 10, 'mean_edge': 0.1}, 0.0, good, good), 'Too few events')

    def test_sell_edge_is_positive_when_price_falls_below_baseline(self):
        bars = walk(700, seed=4)
        from .research import prep
        p = prep('X', bars, bench_pairs(bars))
        idx = next(i for i in range(S.WARMUP + 50, 600) if p['base'][10][i] is not None)
        p['trig']['rsi2']['sell'][idx] = True
        ev = [e for e in events_for(p, 'rsi2', 'sell', 10) if e[0] == idx][0]
        self.assertAlmostEqual(ev[4], -(p['fwd'][10][idx] - p['base'][10][idx]))

    def test_baseline_uses_only_completed_outcomes(self):
        bars = walk(700, seed=4)
        from .research import prep
        a = prep('X', bars, bench_pairs(bars))
        shortened = prep('X', bars[:500], bench_pairs(bars))
        for i in range(S.WARMUP, 480):
            self.assertEqual(a['base'][10][i], shortened['base'][10][i])


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'j.sqlite'
        self.bars = walk(300)
        self.d = [b['date'] for b in self.bars[-3:]]

    def tearDown(self):
        self.dir.cleanup()

    def test_log_once_never_backfill_and_detect_restatements(self):
        fires = {self.d[0]: [('rsi2', 'buy', 100.0, 2.0)], self.d[1]: [], self.d[2]: [('donchian', 'sell', 101.0, 2.0)]}
        first = journal.record('x', self.bars, fires, 'v1', log_from=self.d[2], path=self.path)
        self.assertEqual(first, {'logged': 1, 'restated': 0})  # older sessions are not backfilled
        again = journal.record('x', self.bars, fires, 'v1', log_from=self.d[2], path=self.path)
        self.assertEqual(again, {'logged': 0, 'restated': 0})
        changed = {**fires, self.d[2]: [('supertrend', 'buy', 101.0, 2.0)]}
        result = journal.record('x', self.bars, changed, 'v1', log_from=self.d[2], path=self.path)
        self.assertEqual(result['restated'], 2)  # one appeared, one disappeared
        self.assertEqual(journal.record('x', self.bars, changed, 'v1', log_from=self.d[2], path=self.path)['restated'], 0)
        view = journal.outcomes('x', self.bars, path=self.path)
        self.assertEqual(view['restatements'], 2)
        self.assertEqual([f['signal_id'] for f in view['fires']], ['donchian'])

    def test_forward_returns_use_the_next_open(self):
        day = self.bars[-8]['date']  # signal bar is index -8, so +1 and +5 exist but +10 does not yet
        journal.record('x', self.bars, {day: [('rsi2', 'buy', 1.0, 1.0)]}, 'v1', log_from=day, path=self.path)
        fwd = journal.outcomes('x', self.bars, path=self.path)['fires'][0]['forward']
        self.assertAlmostEqual(fwd['5'], self.bars[-3]['close'] / self.bars[-7]['open'] - 1)
        self.assertAlmostEqual(fwd['1'], self.bars[-7]['close'] / self.bars[-7]['open'] - 1)
        self.assertEqual(set(fwd), {'1', '5'})


class ReconcileTests(unittest.TestCase):
    def test_disagreement_is_flagged_and_unknown_labels_are_neutral(self):
        model = {'swing': {'label': 'Buy setup'}, 'stance': {'label': 'Sell'}, 'rider': {'label': 'Data blocked'}}
        r = reconcile(model)
        self.assertTrue(r['disagree'])
        self.assertEqual([c['direction'] for c in r['calls']], [1, 0, -1])
        self.assertFalse(reconcile({'swing': {'label': 'Wait'}, 'stance': {'label': 'Sell'}})['disagree'])


class EvidenceTests(unittest.TestCase):
    def test_promising_label_is_downgraded_and_empty_blocks_are_safe(self):
        block = {'verdict': 'Promising, unconfirmed', 'triggers_per_ticker_year': 3.0,
                 'h10': {'all': {'n': 10, 'mean_edge': 0.01}, 'holdout_time': {}, 'holdout_tickers': {}}}
        self.assertEqual(_side(block)['verdict'], 'Unconfirmed')


if __name__ == '__main__':
    unittest.main()


class StatsTests(unittest.TestCase):
    def test_expected_max_sharpe_matches_the_known_value(self):
        from . import stats
        self.assertAlmostEqual(stats.expected_max_sharpe(100, 1.0), 2.53, places=1)
        self.assertEqual(stats.expected_max_sharpe(1, 1.0), 0.0)

    def test_deflated_sharpe_falls_as_trials_grow(self):
        from . import stats
        rng = random.Random(1)
        xs = [rng.gauss(0.02, 0.1) for _ in range(120)]
        one, many = stats.deflated_sharpe(xs, 1, 0.01), stats.deflated_sharpe(xs, 200, 0.01)
        self.assertGreater(one, many)
        self.assertGreater(one, 0.9)
        self.assertLess(many, 0.5)
        self.assertIsNone(stats.deflated_sharpe(xs[:5], 10, 0.01))

    def test_rolling_betas_recover_loadings_and_never_peek(self):
        from . import stats
        rng = random.Random(2)
        f = [[rng.gauss(0, 0.01) for _ in range(500)] for _ in range(3)]
        y = [0.9 * f[0][i] + 0.3 * f[1][i] - 0.5 * f[2][i] + rng.gauss(0, 0.002) for i in range(500)]
        b = stats.rolling_betas(y, f)
        self.assertIsNone(b[100])
        for got, want in zip(b[-1], (0.9, 0.3, -0.5)):
            self.assertAlmostEqual(got, want, delta=0.1)
        changed = y[:300] + [v + 5.0 for v in y[300:]]
        self.assertEqual(stats.rolling_betas(changed, f)[300], b[300])   # beta at i ignores y[i] and later

    def test_singular_systems_return_none(self):
        from . import stats
        self.assertIsNone(stats.solve3([[1, 2, 3], [2, 4, 6], [1, 1, 1]], [1, 2, 3]))


class AlphaAndDialTests(unittest.TestCase):
    def setUp(self):
        from .research import make_factors
        self.stock = walk(700, seed=11)
        self.spy, self.iwm, self.qqq = walk(700, seed=12), walk(700, seed=13), walk(700, seed=14)
        for series in (self.spy, self.iwm, self.qqq):
            for a, b in zip(self.stock, series):
                b['date'] = a['date']
        self.F = make_factors({'SPY': self.spy, 'IWM': self.iwm}, self.qqq)

    def test_alpha_returns_are_prefix_invariant(self):
        from .research import prep
        full = prep('X', self.stock, bench_pairs(self.stock), self.F)
        cut = 520
        short = prep('X', self.stock[:cut], bench_pairs(self.stock[:cut]), self.F)
        for j in range(300, cut - 10):
            self.assertEqual(full['afwd'][10][j], short['afwd'][10][j])
            self.assertEqual(full['abase'][10][j], short['abase'][10][j])

    def test_factor_etfs_are_excluded_from_alpha(self):
        from .research import prep
        self.assertIsNone(prep('SPY', self.spy, bench_pairs(self.spy), self.F)['afwd'])

    def test_dial_nesting_and_warmup(self):
        bars = walk(900)
        x, trig = S.compute(bars, bench_pairs(bars))
        fa = S.fresh_arrays(trig, x.n)
        active, balanced = S.dial_series(fa, 'active', x.n), S.dial_series(fa, 'balanced', x.n)
        self.assertTrue(all(v == 'neutral' for v in active[:S.WARMUP]))
        for a, b in zip(active, balanced):
            if b != 'neutral':
                self.assertEqual(a, b)          # balanced is a strict subset of active's calls
        self.assertGreater(sum(v != 'neutral' for v in active), sum(v != 'neutral' for v in balanced))

    def test_dial_is_prefix_invariant(self):
        bars = walk(900)
        bm = bench_pairs(bars)
        x, trig = S.compute(bars, bm)
        full = {s: S.dial_series(S.fresh_arrays(trig, x.n), s, x.n) for s in S.DIAL}
        x2, trig2 = S.compute(bars[:650], bm)
        for s in S.DIAL:
            self.assertEqual(full[s][:650], S.dial_series(S.fresh_arrays(trig2, x2.n), s, x2.n))
