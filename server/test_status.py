import unittest
from datetime import date, timedelta
from .status import build_status


def make(n, step=0.3, wobble=2.0):
    bars, p = [], 100.0
    for i in range(n):
        p += step + (wobble if i % 7 == 0 else -wobble / 6)
        bars.append({'date': (date(2000, 1, 3) + timedelta(days=i)).isoformat(),
                     'open': p - .2, 'high': p + 1, 'low': p - 1, 'close': p, 'volume': 1e6})
    return bars


class StatusTests(unittest.TestCase):
    def test_short_history_returns_none(self):
        self.assertIsNone(build_status(make(100)))

    def test_prefix_invariance(self):
        bars = make(400)
        now = build_status(bars[:350])
        later = build_status(bars)
        again = build_status(bars[:350])
        self.assertEqual(now, again)
        self.assertNotEqual(now['as_of'], later['as_of'])

    def test_levels_sit_on_the_correct_side_of_price(self):
        s = build_status(make(400))
        if s['support']: self.assertLess(s['support']['price'], s['close'])
        if s['resistance']: self.assertGreater(s['resistance']['price'], s['close'])
        self.assertTrue(0 <= s['range_position'] <= 1)

    def test_no_forecast_fields(self):
        s = build_status(make(400))
        self.assertFalse({'target', 'forecast', 'signal', 'buy', 'sell'} & set(s))


if __name__ == '__main__':
    unittest.main()
