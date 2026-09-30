import unittest

from .indicators import sanitize_bars, validate_bars


def bar(d, o, h, l, c, v=1e6):
    return dict(date=d, open=o, high=h, low=l, close=c, volume=v)


class SanitizeTests(unittest.TestCase):
    def test_open_above_high_is_repaired_and_reported(self):
        # The real provider glitch: JPM 2023-06-05 printed open 140.11 above high 139.31.
        bars = [bar('2023-06-02', 139.56, 141.48, 139.34, 140.47),
                bar('2023-06-05', 140.11, 139.31, 138.13, 139.09)]
        with self.assertRaises(ValueError):
            validate_bars(bars)
        clean, report = sanitize_bars(bars)
        validate_bars(clean)
        self.assertEqual(clean[1]['high'], 140.11)
        self.assertEqual(report['repaired'][0]['date'], '2023-06-05')
        self.assertEqual(report['dropped'], [])
        self.assertEqual(bars[1]['high'], 139.31)  # input untouched

    def test_large_inconsistency_and_garbage_are_dropped_not_repaired(self):
        bars = [bar('2024-01-02', 100, 101, 99, 100), bar('2024-01-03', 100, 101, 99, 100),
                bar('2024-01-04', 150, 101, 99, 100),
                bar('2024-01-05', 100, float('nan'), 99, 100),
                bar('2024-01-08', 100, 101, 99, -1),
                bar('2024-01-03', 100, 101, 99, 100),
                bar('2024-01-09', 100, 101, 99, 100)]
        clean, report = sanitize_bars(bars)
        validate_bars(clean)
        self.assertEqual([b['date'] for b in clean], ['2024-01-02', '2024-01-03', '2024-01-09'])
        self.assertEqual(len(report['dropped']), 4)

    def test_clean_input_is_returned_unchanged(self):
        bars = [bar('2024-01-02', 100, 101, 99, 100), bar('2024-01-03', 100, 102, 99, 101)]
        clean, report = sanitize_bars(bars)
        self.assertEqual(clean, bars)
        self.assertEqual(report, {'repaired': [], 'dropped': []})


if __name__ == '__main__':
    unittest.main()
