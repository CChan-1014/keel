import unittest
from datetime import date, timedelta
from .rider import RiderConfig, build_rider, run


def series(n, f):
    bars = []
    for i in range(n):
        p = f(i)
        bars.append({'date': (date(2000, 1, 3) + timedelta(days=i)).isoformat(), 'open': p, 'high': p * 1.01,
                     'low': p * 0.99, 'close': p, 'volume': 1e6})
    return bars


class RiderTests(unittest.TestCase):
    def test_prefix_invariance(self):
        bars = series(500, lambda i: 100 + i * 0.2 + (5 if i % 40 < 20 else 0))
        a = run(bars[:400]); b = run(bars)
        self.assertEqual(a['events'], [e for e in b['events'] if e['date'] <= bars[399]['date']][:len(a['events'])] if a['events'] else [])

    def test_buy_fills_at_next_open_not_signal_close(self):
        bars = series(400, lambda i: 100 if i < 300 else 100 + (i - 300) * 1.5)
        r = run(bars)
        buys = [e for e in r['events'] if e['side'] == 'BUY']
        self.assertTrue(buys)
        i = next(k for k, b in enumerate(bars) if b['date'] == buys[0]['date'])
        self.assertAlmostEqual(buys[0]['price'], bars[i]['open'] * (1 + 10 / 10000), places=6)

    def test_stop_is_raise_only_and_gap_exits_at_open(self):
        bars = series(400, lambda i: 100 if i < 300 else 100 + (i - 300) * 1.5)
        for b in bars[360:]: b.update(open=50, high=51, low=49, close=50)
        r = run(bars)
        self.assertEqual(r['trades'][0]['reason'], 'Gap through trailing stop')
        self.assertAlmostEqual(r['trades'][0]['exit'], 50 * (1 - 10 / 10000), places=6)

    def test_short_history_returns_none(self):
        self.assertIsNone(build_rider(series(100, lambda i: 100 + i)))


if __name__ == '__main__':
    unittest.main()
