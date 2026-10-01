import json
import unittest
from datetime import date

from .parse import parse_earnings_date
from .seasonal import build_seasonality
from .stats import student_t_p
from .tesla_quarters import _facts, merge, parse_delivery_release, quarterly_financials
from .test_signals import bench_pairs, walk

NEW_FORMAT = ("EX-99.1 Document Exhibit 99.1 Tesla Second Quarter 2026 Production, Deliveries &#38; Deployments "
              "In the second quarter, we produced over 450,000 vehicles, delivered over 480,000 vehicles and deployed 13.5 GWh of "
              "energy storage products. Q2 2026 Production Deliveries Subject to operating lease accounting Model 3&#47;Y 442,936 467,762 2% "
              "Other Models 8,822 12,364 2% Total 451,758 480,126 2% *** Tesla will post its financial results for the second quarter of "
              "2026 after market close on Wednesday, July 22, 2026. At that time")
OLD_FORMAT = ("Exhibit 99.1 Tesla Vehicle Production &#38; Deliveries and Date for Financial Results &#38; Webcast for Second Quarter 2024 "
              "In the second quarter, we produced approximately 411,000 vehicles and delivered approximately 444,000 vehicles. "
              "Total 410,831 443,956 *** Tesla will post its financial results for the second quarter of 2024 after market close on "
              "Tuesday, July 23, 2024.")


class DeliveryParseTests(unittest.TestCase):
    def test_both_release_formats(self):
        a = parse_delivery_release(NEW_FORMAT)
        self.assertEqual((a['quarter'], a['production'], a['deliveries'], a['storage_gwh'], a['earnings_date']),
                         ('2026Q2', 451758, 480126, 13.5, '2026-07-22'))
        b = parse_delivery_release(OLD_FORMAT)
        self.assertEqual((b['quarter'], b['production'], b['deliveries'], b['earnings_date']), ('2024Q2', 410831, 443956, '2024-07-23'))

    def test_unrelated_8k_text_is_ignored(self):
        self.assertIsNone(parse_delivery_release("Exhibit 99.1 Tesla Announces Departure of Director Total 100,000 200,000"))
        self.assertIsNone(parse_delivery_release("Tesla Second Quarter 2026 Production, Deliveries and Deployments with no table"))

    def test_next_earnings_date_is_flagged_estimated(self):
        payload = {'data': {'reportText': 'Tesla is estimated to report earnings on  10/28/2026. The consensus EPS forecast for the quarter is $0.25. The reported EPS...'}}
        self.assertEqual(parse_earnings_date(payload), {'date': '2026-10-28', 'estimated': True, 'consensus_eps': 0.25})
        self.assertIsNone(parse_earnings_date({'data': {'reportText': 'no date here'}}))


def fact(frame, val, filed='2026-01-01', form='10-Q'):
    return {'frame': frame, 'val': val, 'filed': filed, 'form': form}


class FinancialsTests(unittest.TestCase):
    def facts(self):
        rev = [fact('CY2025Q1', 10), fact('CY2025Q2', 20), fact('CY2025Q3', 30), fact('CY2025', 100, form='10-K')]
        return {'facts': {'us-gaap': {'Revenues': {'units': {'USD': rev}},
                                      'GrossProfit': {'units': {'USD': [fact('CY2025Q1', 2), fact('CY2025Q4', 9)]}},
                                      'OperatingIncomeLoss': {'units': {'USD': []}},
                                      'NetIncomeLoss': {'units': {'USD': [fact('CY2025Q1', 1)]}}}}}

    def test_q4_is_derived_as_full_year_minus_three_quarters(self):
        fin = quarterly_financials(self.facts())
        self.assertEqual(fin['2025Q4']['revenue'], 40)
        self.assertEqual(fin['2025Q1']['gross_profit'], 2)
        self.assertIsNone(fin['2025Q2']['gross_profit'])

    def test_no_fabricated_q4_without_all_three_quarters(self):
        rev = [fact('CY2025Q1', 10), fact('CY2025', 100, form='10-K')]
        self.assertNotIn((2025, 4), _facts({'Revenues': {'units': {'USD': rev}}}, 'Revenues'))

    def test_merge_computes_margins_yoy_and_upcoming_comps(self):
        fin = {'2025Q3': {'revenue': 100.0, 'gross_profit': 20.0, 'operating_income': 5.0, 'net_income': 3.0, 'filed': 'x'},
               '2026Q2': {'revenue': 125.0, 'gross_profit': 20.0, 'operating_income': 2.5, 'net_income': 1.0, 'filed': 'y'},
               '2025Q2': {'revenue': 100.0, 'gross_profit': 18.0, 'operating_income': 4.0, 'net_income': 1.0, 'filed': 'z'}}
        rel = {'2025Q3': {'deliveries': 500, 'production': 450, 'storage_gwh': 12.0, 'earnings_date': None, 'release_date': '2025-10-02'},
               '2025Q2': {'deliveries': 400, 'production': 410, 'storage_gwh': 9.0, 'earnings_date': None, 'release_date': '2025-07-02'},
               '2026Q2': {'deliveries': 500, 'production': 450, 'storage_gwh': 13.5, 'earnings_date': '2026-07-22', 'release_date': '2026-07-02'}}
        out = merge(fin, rel, date(2026, 9, 30), {'date': '2026-10-28', 'consensus_eps': 0.25})
        latest = out['quarters'][-1]
        self.assertAlmostEqual(latest['revenue_yoy'], 0.25)
        self.assertAlmostEqual(latest['deliveries_yoy'], 0.25)
        self.assertAlmostEqual(latest['operating_margin'], 0.02)
        nxt = out['upcoming'][0]
        self.assertEqual((nxt['quarter'], nxt['ended'], nxt['deliveries_expected'], nxt['earnings_date'], nxt['earnings_confirmed']),
                         ('2026Q3', True, '2026-10-02', '2026-10-28', False))
        self.assertEqual(nxt['prior_year']['deliveries'], 500)
        self.assertEqual(out['upcoming'][1]['quarter'], '2026Q4')
        self.assertIsNone(out['upcoming'][1]['earnings_date'])


class SeasonalTests(unittest.TestCase):
    def test_pure_noise_is_not_called_seasonal(self):
        bars = walk(2600, seed=21, drift=0.0003)
        s = build_seasonality(bars, bench_pairs(bars))
        self.assertGreaterEqual(len(s['quarters']), 4)
        self.assertFalse(any(v.get('distinguishable') for v in s['quarters'].values()))
        self.assertLessEqual(min(v['n'] for v in s['quarters'].values()), 12)

    def test_planted_quarter_effect_is_detected_against_the_average_window(self):
        import math
        bars = walk(2600, seed=22, drift=0.0, vol=0.004)
        # Plant: every Q3 session gains +1.2% per day, others lose a hair; makes Q3 reliably above average.
        price, out = 100.0, []
        for b in bars:
            month = int(b['date'][5:7])
            r = 0.012 if month in (7, 8, 9) else -0.0005
            price *= math.exp(r)
            out.append({**b, 'open': price, 'high': price * 1.001, 'low': price * 0.999, 'close': price})
        s = build_seasonality(out)
        self.assertTrue(s['quarters']['Q3']['distinguishable'])
        self.assertGreater(s['quarters']['Q3']['edge'], 0)

    def test_requires_enough_history(self):
        self.assertIsNone(build_seasonality(walk(300)))

    def test_t_distribution_p_value_is_textbook(self):
        self.assertAlmostEqual(student_t_p(2.306, 8), 0.05, places=3)
        self.assertAlmostEqual(student_t_p(0.0, 5), 1.0, places=6)


if __name__ == '__main__':
    unittest.main()


class ProvisionalBarTests(unittest.TestCase):
    def rows(self, day, start, end_offset=0, volume=100.0, drop=()):
        from .sessions import calendar
        cal = calendar()
        o, c = int(cal.session_open(day).timestamp()), int(cal.session_close(day).timestamp())
        out, k = [], 0
        for t in range(o, c + end_offset, 300):
            if k not in drop:
                price = start + k * 0.01
                out.append({'time': t, 'date': day, 'open': price, 'high': price + 0.5, 'low': price - 0.5, 'close': price + 0.1, 'volume': volume})
            k += 1
        return out

    def daily(self, day, volume):
        return {'date': day, 'open': 1, 'high': 2, 'low': 0.5, 'close': 1.5, 'volume': volume}

    def test_aggregates_regular_session_and_rescales_volume_to_the_official_scale(self):
        from .provisional import build_bar
        days = ['2026-09-23', '2026-09-24', '2026-09-25', '2026-09-28']
        intraday = [r for d in days + ['2026-09-29'] for r in self.rows(d, 100.0)]
        daily = [self.daily(d, 78 * 100.0 * 1.5) for d in days]          # official volume is 1.5x the 5-minute total
        bar = build_bar(intraday, '2026-09-29', daily)
        self.assertEqual(bar['date'], '2026-09-29')
        self.assertTrue(bar['provisional'])
        self.assertAlmostEqual(bar['volume'], 78 * 100.0 * 1.5)
        self.assertEqual(bar['volume_basis'], 'scaled')
        self.assertAlmostEqual(bar['open'], 100.0)
        self.assertAlmostEqual(bar['close'], 100.0 + 77 * 0.01 + 0.1)
        self.assertAlmostEqual(bar['high'], 100.0 + 77 * 0.01 + 0.5)

    def test_extended_hours_rows_are_ignored(self):
        from .provisional import build_bar
        days = ['2026-09-23', '2026-09-24', '2026-09-25', '2026-09-28']
        late = self.rows('2026-09-29', 100.0, end_offset=3600)          # 5-minute bars past the close
        intraday = [r for d in days for r in self.rows(d, 100.0)] + late
        bar = build_bar(intraday, '2026-09-29', [self.daily(d, 7800.0) for d in days])
        self.assertAlmostEqual(bar['close'], 100.0 + 77 * 0.01 + 0.1)   # last regular bar, not an after-hours bar

    def test_refuses_incomplete_sessions_and_missing_calibration(self):
        from .provisional import build_bar
        days = ['2026-09-23', '2026-09-24', '2026-09-25', '2026-09-28']
        base = [r for d in days for r in self.rows(d, 100.0)]
        daily = [self.daily(d, 7800.0) for d in days]
        partial = self.rows('2026-09-29', 100.0, drop=set(range(40, 78)))   # session cut off at lunchtime
        self.assertIsNone(build_bar(base + partial, '2026-09-29', daily))
        self.assertIsNone(build_bar(base + self.rows('2026-09-29', 100.0), '2026-09-26', daily))  # a Saturday

    def test_unstable_volume_ratio_falls_back_to_average_volume_not_a_guess(self):
        from .provisional import build_bar
        days = ['2026-09-23', '2026-09-24', '2026-09-25', '2026-09-28']
        intraday = [r for d in days + ['2026-09-29'] for r in self.rows(d, 100.0)]
        # Official volume is 0.5x, 1.3x, 0.8x, 1.1x of the 5-minute total: an unusable calibration.
        daily = [{**self.daily(d, 7800.0 * f)} for d, f in zip(days, (0.5, 1.3, 0.8, 1.1))]
        padded = [self.daily(f'2026-08-{k:02d}', 5000.0) for k in range(3, 20)] + daily
        bar = build_bar(intraday, '2026-09-29', padded)
        self.assertEqual(bar['volume_basis'], 'assumed')
        self.assertIsNone(bar['volume_scale'])
        recent = [b['volume'] for b in padded[-20:]]
        self.assertAlmostEqual(bar['volume'], sum(recent) / len(recent))

    def test_no_calibration_and_no_history_refuses(self):
        from .provisional import build_bar
        bar = build_bar(self.rows('2026-09-29', 100.0), '2026-09-29', [self.daily('2026-09-28', 1.0)])
        self.assertIsNone(bar)


class ChartPayloadTests(unittest.TestCase):
    def test_intraday_calls_land_on_the_last_regular_session_bar(self):
        from .service import _intraday_calls
        helper = ProvisionalBarTests()
        rows = helper.rows('2026-09-29', 100.0, end_offset=3600)     # includes after-hours bars
        calls = {'active': [{'time': '2026-09-29', 'side': 'buy'}, {'time': '2026-09-15', 'side': 'sell'}]}
        out = _intraday_calls(rows, calls)
        from .sessions import calendar
        close = int(calendar().session_close('2026-09-29').timestamp())
        self.assertEqual(out['active'], [{'time': close - 300, 'side': 'buy'}])   # the 15:55 bar; other date is outside the window

    def test_daily_lines_stop_at_the_last_bar(self):
        from .engine import analyze
        from .service import _daily_payload
        bars = walk(900, seed=6)
        model = analyze(bars, [], {}, mark=bars[-1]['close'], factor_name='Nasdaq', score_factor=False)
        payload = _daily_payload(bars, model['geom'], '1Y', (), {'balanced': [{'time': bars[-1]['date'], 'side': 'buy'}]})
        last = bars[-1]['date']
        for key in ('regression', 'support', 'resistance'):
            self.assertTrue(all(p['time'] <= last for p in payload[key]), key)
        self.assertEqual(payload['call_markers']['balanced'][0]['side'], 'buy')


class TrendlineDistanceTests(unittest.TestCase):
    def test_lines_far_from_price_are_not_drawn(self):
        from .engine import _line_points
        bars = [{'date': d, 'close': 100.0} for d in __import__('server.test_engine', fromlist=['_weekdays'])._weekdays(60)]
        near = {'i1': 10, 'intercept': 95.0, 'slope': 0.0}      # 5% below price: drawn
        far = {'i1': 10, 'intercept': 160.0, 'slope': -2.0}     # falls to about 42 by the last bar: 58% below price
        self.assertEqual(len(_line_points(bars, near, 0, 0)), 2)
        self.assertEqual(_line_points(bars, far, 0, 0), [])
