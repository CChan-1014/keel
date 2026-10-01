import asyncio
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from . import alerts as AL
from . import events as EV
from . import journal
from . import oracle as ORC
from . import settings as SET
from . import signals as S
from .desks import BUILTIN, Desk, Registry
from .test_signals import bench_pairs, walk

DESK = Desk('nvda', 'NVDA', 'NVIDIA', 'generic', 'stocks', False, None)
CFG = dict(SET.DEFAULTS)


def dash(dial='neutral', bias='neutral', change=0.0, events=(), blocked=False, atr=5.0, mark=100.0, as_of='2026-09-30', prov=False):
    return {'quote': {'change_pct': change, 'mark': mark},
            'model': {'signals': {'as_of': as_of, 'blocked': blocked, 'provisional': prov,
                                  'dial': {'balanced': {'state': dial, 'drivers': [{'name': 'Donchian breakout'}, {'name': 'MACD signal cross'}]}}},
                      'oracle': {'bias': bias, 'action': {'bullish': 'BUY', 'bearish': 'SELL'}.get(bias, 'HOLD'), 'score': 2,
                                 'votes': [{'vote': 1, 'why': 'Price is above a rising 50-day average.'}], 'blocked': blocked},
                      'event_impact': {'upcoming': list(events)}, 'swing': {'metrics': {'atr14': atr}},
                      'data_quality': {'blocked': blocked}}}


def ev(days, kind='earnings', impact=True, est=False):
    return {'id': f'{kind}:2026-10-{10 + days}', 'date': f'2026-10-{10 + days}', 'days': days, 'kind': kind, 'title': 'NVDA earnings',
            'estimated': est, 'note': None,
            'impact': {'median_abs': 0.07, 'ratio': 4.0, 'rms': 0.08, 'n': 12, 'p75_abs': 0.09, 'up_share': 0.5} if impact else None}


class AlertRuleTests(unittest.TestCase):
    def run_rules(self, d, state=None, rows=(), cfg=CFG):
        return AL.evaluate(DESK, d, list(rows), state or {}, cfg, '2026-09-30', now=1.0)

    def test_first_sighting_records_state_but_never_alerts(self):
        alerts, new = self.run_rules(dash(dial='buy', bias='bullish'))
        self.assertEqual([a for a in alerts if a['kind'] in ('signal', 'oracle')], [])
        self.assertEqual((new['dial'], new['oracle']), ('buy', 'bullish'))

    def test_signal_and_oracle_transitions_alert_once_with_stable_ids(self):
        d = dash(dial='sell', bias='bearish')
        first, _ = self.run_rules(d, {'dial': 'neutral', 'oracle': 'neutral'})
        kinds = {a['kind']: a for a in first}
        self.assertEqual(kinds['signal']['title'], 'NVDA: SELL signal')
        self.assertIn('Donchian breakout', kinds['signal']['body'])
        self.assertEqual(kinds['oracle']['severity'], 'negative')
        again, _ = self.run_rules(d, {'dial': 'neutral', 'oracle': 'neutral'})
        self.assertEqual([a['id'] for a in first], [a['id'] for a in again])      # same id, so the store de-duplicates
        none, _ = self.run_rules(d, {'dial': 'sell', 'oracle': 'bearish'})
        self.assertEqual([a for a in none if a['kind'] in ('signal', 'oracle')], [])
        back, _ = self.run_rules(dash(dial='neutral', bias='neutral'), {'dial': 'sell', 'oracle': 'bearish'})
        self.assertEqual([a for a in back if a['kind'] in ('signal', 'oracle')], [])  # going quiet is not an alert

    def test_blocked_data_pauses_signal_alerts_and_raises_a_data_alert(self):
        alerts, _ = self.run_rules(dash(dial='buy', bias='bullish', blocked=True), {'dial': 'neutral', 'oracle': 'neutral'})
        self.assertEqual({a['kind'] for a in alerts}, {'data'})

    def test_event_alert_fires_once_per_distance_bucket(self):
        a7, _ = self.run_rules(dash(events=[ev(6)]))
        self.assertEqual(len(a7), 1)
        self.assertTrue(a7[0]['id'].endswith(':7'))
        self.assertIn('4×', a7[0]['body'])
        a3, _ = self.run_rules(dash(events=[ev(3)]))
        self.assertTrue(a3[0]['id'].endswith(':3'))
        self.assertNotEqual(a7[0]['id'], a3[0]['id'])
        self.assertEqual(self.run_rules(dash(events=[ev(20)]))[0], [])             # too far away
        fomc = self.run_rules(dash(events=[ev(1, kind='fomc', impact=False)]))[0][0]
        self.assertEqual(fomc['desk'], 'market')                                   # market-wide: one alert, not one per desk

    def test_move_alert_needs_both_percent_and_range_thresholds(self):
        self.assertEqual(self.run_rules(dash(change=0.045, atr=1.0))[0][0]['kind'], 'move')
        self.assertEqual(self.run_rules(dash(change=0.03, atr=1.0))[0], [])        # under the 4% floor
        self.assertEqual(self.run_rules(dash(change=0.045, atr=8.0))[0], [])       # normal for a stock that volatile
        self.assertEqual(self.run_rules(dash(change=-0.06, atr=1.0))[0][0]['severity'], 'negative')

    def test_new_filings_alert_but_old_and_minor_ones_do_not(self):
        def row(acc, form='8-K', items='2.02,9.01'):
            return {'accessionNumber': acc, 'form': form, 'filingDate': '2026-09-30', 'items': items, 'accepted': '2026-09-30T20:00:00.000Z',
                    'primaryDocDescription': 'FORM'}
        rows = [row('c'), row('b', form='4'), row('a')]
        alerts, new = self.run_rules(dash(), {'filing': 'a'}, rows)
        self.assertEqual([x['kind'] for x in alerts], ['filing'])                  # only 'c'; Form 4 is ignored; 'a' was already seen
        self.assertIn('Results of operations', alerts[0]['body'])
        self.assertEqual(new['filing'], 'c')
        self.assertEqual(self.run_rules(dash(), {}, rows)[0], [])                  # first run: remember, do not flood


class StoreAndHubTests(unittest.IsolatedAsyncioTestCase):
    async def test_store_deduplicates_and_tracks_read_state(self):
        with tempfile.TemporaryDirectory() as d:
            store = AL.Store(Path(d) / 'a.sqlite')
            a = {'id': 'x', 'ts': 1.0, 'desk': 'nvda', 'kind': 'move', 'severity': 'info', 'title': 't', 'body': 'b', 'data': {'k': 1}}
            self.assertTrue(store.add(a))
            self.assertFalse(store.add(a))
            self.assertEqual(store.counts(), {'unread': 1, 'by_desk': {'nvda': 1}})
            store.mark_read(['x'])
            self.assertEqual(store.counts()['unread'], 0)
            self.assertEqual(store.recent()[0]['data'], {'k': 1})
            store.set_state('nvda', 'dial', 'buy')
            self.assertEqual(store.get_state('nvda', 'dial'), 'buy')
            self.assertIsNone(store.get_state('nvda', 'missing'))

    async def test_hub_delivers_to_every_subscriber_and_drops_full_ones(self):
        hub = AL.Hub()
        q1, q2 = hub.subscribe(), hub.subscribe()
        hub.publish({'id': 1})
        self.assertEqual((await q1.get())['id'], 1)
        self.assertEqual((await q2.get())['id'], 1)
        for i in range(150):
            hub.publish({'id': i})
        self.assertEqual(len(hub.queues), 0)                                       # slow consumers are dropped, never block

    async def test_os_notification_escapes_text_and_never_raises(self):
        await AL.notify_os('KEEL · "quoted"', 'line1\nline2 \\ back')               # must not raise even if osascript is unavailable


class EventTests(unittest.TestCase):
    def row(self, form='8-K', items='2.02,9.01', day='2026-07-22', accepted='2026-07-22T20:30:00.000Z'):
        return {'form': form, 'items': items, 'filingDate': day, 'accepted': accepted, 'accessionNumber': 'a'}

    def test_classification(self):
        self.assertEqual(EV.classify_filing(self.row(), 'tsla'), 'earnings')
        self.assertEqual(EV.classify_filing(self.row(day='2026-07-02'), 'tsla'), 'deliveries')          # item 2.02 in the first days of a quarter month
        self.assertEqual(EV.classify_filing(self.row(day='2026-07-02'), 'generic'), 'earnings')
        self.assertEqual(EV.classify_filing(self.row(items='8.01,9.01', day='2026-09-28'), 'mstr'), 'btc_update')   # a Monday
        self.assertEqual(EV.classify_filing(self.row(items='8.01,9.01', day='2026-09-29'), 'mstr'), 'other_8k')
        self.assertEqual(EV.classify_filing(self.row(items='1.01'), 'generic'), 'financing')
        self.assertIsNone(EV.classify_filing(self.row(form='4'), 'tsla'))

    def test_after_close_filings_react_on_the_next_session(self):
        self.assertEqual(EV.reaction_day(self.row(accepted='2026-07-22T20:30:00.000Z')), '2026-07-23')      # 4:30 pm ET: after the close
        self.assertEqual(EV.reaction_day(self.row(accepted='2026-07-22T21:30:00.000Z')), '2026-07-23')      # 5:30 pm ET
        self.assertEqual(EV.reaction_day(self.row(accepted='2026-07-22T19:30:00.000Z')), '2026-07-22')      # 3:30 pm ET: before the close
        self.assertEqual(EV.reaction_day(self.row(accepted='2026-07-22T12:00:00.000Z')), '2026-07-22')      # 8 am ET: before the open

    def test_reaction_uses_close_to_close_on_the_first_session(self):
        bars = [{'date': d, 'close': c} for d, c in (('2026-07-21', 100.0), ('2026-07-22', 101.0), ('2026-07-23', 90.9))]
        self.assertAlmostEqual(EV.reaction(bars, '2026-07-23')['move'], 90.9 / 101 - 1)
        self.assertIsNone(EV.reaction(bars, '2026-09-01'))

    def test_stats_need_enough_events_and_report_typical_multiples(self):
        self.assertFalse(EV.stats([0.05] * 3, 0.01)['enough'])
        st = EV.stats([0.05, -0.08, 0.10, -0.06, 0.07, -0.09, 0.04], 0.02)
        self.assertTrue(st['enough'])
        self.assertAlmostEqual(st['median_abs'], 0.07)
        self.assertAlmostEqual(st['ratio'], 3.5)
        self.assertAlmostEqual(st['up_share'], 4 / 7)        # 0.05, 0.10, 0.07 and 0.04 are up

    def test_stress_ranges_widen_only_around_events_and_never_shrink(self):
        bars = walk(400, seed=8)
        events = {'history': {}, 'upcoming': [{'date': '2026-10-20', 'title': 'E', 'impact': {'rms': 0.10}}]}
        fc = [{'sessions': 5, 'target_date': '2026-10-10', 'low': bars[-1]['close'] * 0.9, 'high': bars[-1]['close'] * 1.1},
              {'sessions': 21, 'target_date': '2026-10-30', 'low': bars[-1]['close'] * 0.85, 'high': bars[-1]['close'] * 1.15}]
        out = EV.stress_ranges(fc, bars, events)
        self.assertNotIn('5', out)                                                  # the event is after this window
        self.assertGreater(out['21']['factor'], 1.0)
        self.assertLess(out['21']['low'], bars[-1]['close'] * 0.85)
        self.assertGreater(out['21']['high'], bars[-1]['close'] * 1.15)

    def test_window_dispersion_detects_a_planted_event_effect(self):
        import math, random
        rng = random.Random(4)
        price, bars, days = 100.0, [], []
        dates = [b['date'] for b in walk(900, seed=2)]
        for i, d in enumerate(dates):
            r = rng.gauss(0, 0.01)
            if i % 63 == 0 and i > 300:
                r = rng.choice([-1, 1]) * 0.10                                       # a 10% shock every quarter
                days.append(d)
            price *= math.exp(r)
            bars.append({'date': d, 'close': price})
        out = EV.window_dispersion(bars, days, h=21)
        self.assertGreater(out['ratio'], 1.5)                                       # the check can see a real effect

    def test_custom_events_ignore_garbage_and_filter_by_desk(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'e.json'
            EV.save_custom([{'id': '1', 'date': '2026-10-20', 'title': 'A', 'desk': 'tsla'}, {'id': '2', 'date': 'not-a-date', 'title': 'B'}], path)
            rows = EV.load_custom(path)
            self.assertEqual([r['id'] for r in rows], ['1'])


class OracleTests(unittest.TestCase):
    def test_label_action_and_bias_mapping(self):
        self.assertEqual([ORC.action_for(s) for s in (4, 2, 1, 0, -1, -2, -4)], ['BUY', 'BUY', 'HOLD', 'HOLD', 'HOLD', 'SELL', 'SELL'])
        self.assertEqual([ORC.bias_for(s) for s in (3, 1, -1, -3)], ['bullish', 'neutral', 'neutral', 'bearish'])
        self.assertEqual(ORC.label_for(9), 'Strongly bullish')
        self.assertEqual(ORC.label_for(-9), 'Strongly bearish')

    def test_votes_are_bounded_causal_and_explained(self):
        bars = walk(800, seed=5)
        x, trig = S.compute(bars, bench_pairs(bars))
        fa = S.fresh_arrays(trig, x.n)
        ds = S.dial_series(fa, 'balanced', x.n)
        scores = ORC.series(x, ds)
        self.assertTrue(all(-4 <= v <= 4 for v in scores if v is not None))
        self.assertTrue(all(v is None for v in scores[:S.WARMUP]))
        x2, trig2 = S.compute(bars[:600], bench_pairs(bars))
        ds2 = S.dial_series(S.fresh_arrays(trig2, x2.n), 'balanced', x2.n)
        self.assertEqual(ORC.series(x2, ds2), scores[:600])                         # prefix-invariant: no look-ahead
        for v in ORC.votes(x, 700, 'buy'):
            self.assertIn(v['vote'], (-1, 0, 1))
            self.assertTrue(v['why'])

    def test_caution_only_for_close_high_impact_events_and_never_changes_the_score(self):
        near = {'upcoming': [{'days': 2, 'title': 'TSLA earnings', 'estimated': True, 'impact': {'ratio': 5.0, 'median_abs': 0.09}}]}
        self.assertIn('TSLA earnings in 2 days', ORC.caution(near, 0.02))
        self.assertIn('estimated', ORC.caution(near, 0.02))
        far = {'upcoming': [{'days': 9, 'title': 'x', 'impact': {'ratio': 5.0, 'median_abs': 0.09}}]}
        mild = {'upcoming': [{'days': 1, 'title': 'x', 'impact': {'ratio': 1.2, 'median_abs': 0.02}}]}
        self.assertIsNone(ORC.caution(far, 0.02))
        self.assertIsNone(ORC.caution(mild, 0.02))
        self.assertIsNone(ORC.caution(None, None))

    def test_live_record_scores_only_completed_readings_against_the_right_direction(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'j.sqlite'
            bars = [{'date': f'2026-06-{k + 1:02d}', 'open': 100.0 + k, 'close': 100.0 + k + (1 if k % 2 else -1)} for k in range(28)]
            journal.record_oracle('x', bars[2]['date'], 3, 'Strongly bullish', 'BUY', 'v', path)
            journal.record_oracle('x', bars[3]['date'], -2, 'Bearish', 'SELL', 'v', path)
            journal.record_oracle('x', bars[4]['date'], 0, 'Neutral', 'HOLD', 'v', path)          # HOLD is never scored
            journal.record_oracle('x', bars[27]['date'], 3, 'Strongly bullish', 'BUY', 'v', path)  # too recent to score
            self.assertFalse(journal.record_oracle('x', bars[2]['date'], -3, 'Strongly bearish', 'SELL', 'v', path))  # first write wins
            rec = journal.oracle_record('x', bars, horizon=10, path=path)
            self.assertEqual((rec['readings_logged'], rec['scored']), (4, 2))
            buy = bars[12]['close'] / bars[3]['open'] - 1
            sell = bars[13]['close'] / bars[4]['open'] - 1
            self.assertAlmostEqual(rec['buy']['mean'], buy)
            self.assertEqual(rec['hits'], int(buy > 0) + int(sell < 0))


class RegistryAndSettingsTests(unittest.TestCase):
    def test_registry_persists_validates_and_protects_built_ins(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'w.json'
            reg = Registry(path)
            self.assertEqual([x.id for x in reg.all()], ['mstr', 'tsla'])
            nv = reg.add('nvda', 'NVIDIA', 'stocks', '0001045810')
            self.assertEqual((nv.id, nv.kind, nv.cik), ('nvda', 'generic', '0001045810'))
            self.assertEqual([x.id for x in Registry(path).all()], ['mstr', 'tsla', 'nvda'])    # survives a restart
            for bad in ('', 'n v', '1ABC', 'TOOLONGSYMBOL1', 'NV$'):
                with self.assertRaises(ValueError):
                    reg.add(bad, 'x', 'stocks')
            with self.assertRaises(ValueError):
                reg.add('NVDA', 'dup', 'stocks')
            with self.assertRaises(ValueError):
                reg.remove('tsla')
            reg.remove('nvda')
            with self.assertRaises(KeyError):
                reg.remove('nvda')
            self.assertEqual([x.id for x in reg.all()], ['mstr', 'tsla'])
            self.assertEqual(reg.add('brk.b', 'Berkshire', 'stocks').id, 'brk_b')

    def test_registry_caps_the_number_of_extra_tickers(self):
        with tempfile.TemporaryDirectory() as d:
            reg = Registry(Path(d) / 'w.json')
            for i in range(12):
                reg.add(f'A{chr(65 + i)}', 'x', 'stocks')
            with self.assertRaises(ValueError):
                reg.add('ZZ', 'x', 'stocks')

    def test_settings_reject_bad_values_and_keep_good_ones(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 's.json'
            self.assertEqual(SET.load(path), SET.DEFAULTS)
            out = SET.save({'alert_dial': 'active', 'os_notify': False, 'move_threshold_pct': 6, 'event_days': [3, 1, 7], 'bogus': 1}, path)
            self.assertEqual((out['alert_dial'], out['os_notify'], out['move_threshold_pct'], out['event_days']), ('active', False, 6.0, [7, 3, 1]))
            self.assertNotIn('bogus', out)
            bad = SET.save({'alert_dial': 'wild', 'move_threshold_pct': 500, 'event_days': ['x'], 'os_notify': 'yes'}, path)
            self.assertEqual((bad['alert_dial'], bad['move_threshold_pct'], bad['os_notify']), ('active', 6.0, False))   # unchanged

    def test_builtin_desks_are_stable(self):
        self.assertEqual([(d.id, d.kind, d.cik) for d in BUILTIN], [('mstr', 'mstr', '0001050446'), ('tsla', 'tsla', '0001318605')])


if __name__ == '__main__':
    unittest.main()


def _bars_from(rows):
    return [{'date': f'2026-01-{k + 2:02d}', 'open': o, 'high': h, 'low': l, 'close': c, 'volume': 1e6} for k, (o, h, l, c) in enumerate(rows)]


class GapTests(unittest.TestCase):
    ATR = [2.0] * 30

    def test_up_gap_fills_only_when_price_returns_to_the_previous_close(self):
        from . import gaps as G
        bars = _bars_from([(100, 101, 99, 100), (103, 104, 102.5, 103.5), (103.5, 105, 101, 102), (102, 102.5, 99.5, 100.5)])
        gaps = G.find_gaps(bars, self.ATR, start=1)
        self.assertEqual(len(gaps), 1)
        g = gaps[0]
        self.assertEqual((g['direction'], g['index'], g['prev_close']), ('up', 1, 100))
        self.assertAlmostEqual(g['size_atr'], 1.5)
        self.assertTrue(g['true_gap'])                                              # low 102.5 is above the previous high 101
        self.assertEqual((g['fill_index'], g['days_to_fill'], g['filled_same_day']), (3, 2, False))
        self.assertGreater(g['retrace'], 0.7)                                       # got most of the way there on day 2

    def test_down_gap_uses_the_high_and_a_same_day_fill_is_flagged(self):
        from . import gaps as G
        bars = _bars_from([(100, 101, 99, 100), (97, 100.5, 96, 98), (98, 99, 97, 98.5)])
        g = G.find_gaps(bars, self.ATR, start=1)[0]
        self.assertEqual((g['direction'], g['filled_same_day'], g['days_to_fill']), ('down', True, 0))
        self.assertFalse(g['true_gap'])

    def test_small_gaps_below_half_an_atr_are_ignored(self):
        from . import gaps as G
        bars = _bars_from([(100, 101, 99, 100), (100.8, 102, 100.5, 101.5)])
        self.assertEqual(G.find_gaps(bars, self.ATR, start=1), [])

    def test_fill_stats_never_peek_past_the_end_of_the_data(self):
        from . import gaps as G
        gaps = [{'direction': 'up', 'size_atr': 0.7, 'index': i * 3, 'filled_same_day': False, 'fill_index': i * 3 + 3, 'days_to_fill': 3} for i in range(20)]
        st = G.fill_stats(gaps, n_bars=80)['up|0.5–1 ATR']
        self.assertEqual((st['p1'], st['p5'], st['median_days']), (0.0, 1.0, 3))
        self.assertIsNone(G.fill_stats(gaps[:5], n_bars=80)['up|0.5–1 ATR']['p5'])  # too few eligible gaps to quote a rate

    def test_open_gaps_exclude_filled_ones_and_sort_by_distance(self):
        from . import gaps as G
        rows = [(100, 101, 99, 100)] + [(100, 101, 99, 100)] * 5
        rows += [(104, 105, 103.5, 104.5)]                                          # up gap of 4 -> level 100, never revisited
        rows += [(105, 106, 104, 105)] * 3
        rows += [(101.5, 102, 100.8, 101.8)]                                        # down gap of 3.5, level 105, never revisited? high 102 < 105
        bars = _bars_from(rows)
        og = G.open_gaps(bars, [2.0] * len(bars), lookback=100)
        self.assertEqual([round(g['prev_close']) for g in og], [100, 105])           # last close 101.8: level 100 is 1.8% away, 105 is 3.1%
        self.assertLess(og[0]['distance'], 0)                                       # the up gap's fill level is below price
        self.assertGreater(og[1]['distance'], 0)                                    # the down gap's fill level is above


class PriceMapTests(unittest.TestCase):
    def setUp(self):
        bars = walk(700, seed=31)
        self.x, _ = S.compute(bars, bench_pairs(bars))
        from . import pricemap as PM
        self.pm = PM.build(self.x, None)

    def test_atr_ladder_is_symmetric_and_ordered(self):
        ladder = self.pm['atr']['ladder']
        self.assertEqual([r['atr'] for r in ladder], [3, 2, 1, -1, -2, -3])
        close, a = self.pm['atr']['close'], self.pm['atr']['atr']
        for r in ladder:
            self.assertAlmostEqual(r['price'], close + r['atr'] * a)
        self.assertLess(self.pm['atr']['chandelier_long'], self.pm['atr']['high22'])
        self.assertGreater(self.pm['atr']['chandelier_short'], self.pm['atr']['low22'])
        self.assertAlmostEqual(self.pm['atr']['expected_high'] - self.pm['atr']['expected_low'], 2 * a)

    def test_mean_block_is_internally_consistent(self):
        m = self.pm['mean']
        close = self.x.c[-1]
        self.assertAlmostEqual(m['z'], (close - m['mean']) / ((m['upper'] - m['mean']) / 2))
        self.assertIn(m['state'], ('stretched high', 'above average', 'near its average', 'below average', 'stretched low'))
        for side in m['own'].values():
            self.assertTrue(0 <= side['touched'] <= 1)

    def test_open_gaps_are_real_levels_and_evidence_lookup_is_none_safe(self):
        for g in self.pm['gaps']['open']:
            self.assertEqual(g['direction'] == 'up', g['distance_pct'] < 0)          # fill level below price after an up gap
            self.assertIsNone(g['evidence'])                                          # no structure study supplied
        self.assertLessEqual(len(self.pm['chart_gaps']), 3)
        near = {g['date'] for g in self.pm['gaps']['open'] if abs(g['distance_pct']) <= 0.15}
        self.assertTrue({g['date'] for g in self.pm['chart_gaps']} <= near)        # far levels are listed in the card but not drawn

    def test_evidence_is_attached_when_supplied(self):
        from . import pricemap as PM
        structure = {'gaps': {'exploratory': {'h10': {'0.5–1 ATR': {'up': {'event': .63, 'control': .63, 'n': 100}, 'down': {'event': .7, 'control': .7, 'n': 90}}}}}}
        pm = PM.build(self.x, structure)
        with_ev = [g for g in pm['gaps']['open'] if g['bucket'] == '0.5–1 ATR']
        for g in with_ev:
            self.assertEqual(g['evidence']['exploratory']['n'], 100 if g['direction'] == 'up' else 90)

    def test_atr_band_encloses_the_mean_and_respects_the_start_date(self):
        from . import pricemap as PM
        bars = walk(300, seed=3)
        band = PM.atr_band(bars, bars[100]['date'])
        self.assertTrue(all(p['time'] >= bars[100]['date'] for p in band['upper']))
        self.assertTrue(all(u['value'] > l['value'] for u, l in zip(band['upper'], band['lower'])))


class StructureMathTests(unittest.TestCase):
    def test_touch_probability_falls_with_distance(self):
        from .structure_study import _touch_prob
        exc = sorted([0.2, 0.5, 0.8, 1.1, 1.5, 2.0, 3.0, 0.1, 0.4, 0.9])
        probs = [_touch_prob(exc, d) for d in (0.0, 0.5, 1.0, 2.0, 5.0)]
        self.assertEqual(probs, sorted(probs, reverse=True))
        self.assertEqual(_touch_prob(exc, 0.0), 1.0)
        self.assertEqual(_touch_prob(exc, 5.0), 0.0)

    def test_gap_alert_needs_a_big_open_gap_on_the_latest_bar(self):
        base = dash()
        def with_gap(size_atr, same_day=False):
            d = dash()
            d['model']['pricemap'] = {'gaps': {'new': {'date': '2026-09-30', 'direction': 'down', 'size_pct': 0.04, 'size_atr': size_atr,
                                                       'filled_same_day': same_day, 'prev_close': 100.0, 'open': 96.0}}}
            return d
        run = lambda d: AL.evaluate(DESK, d, [], {}, CFG, '2026-09-30', now=1.0)[0]
        self.assertEqual([a['kind'] for a in run(with_gap(1.4))], ['gap'])
        self.assertEqual(run(with_gap(0.8)), [])                                    # under one ATR
        self.assertEqual(run(with_gap(1.4, same_day=True)), [])                     # already filled: nothing to act on
        self.assertEqual(run(base), [])
        self.assertIn('100.00', run(with_gap(1.4))[0]['body'])
