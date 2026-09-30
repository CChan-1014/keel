"""Model and parser checks. No network."""

from __future__ import annotations

import random
import unittest
from datetime import date, timedelta

from server.engine import _call_label, _stance_votes, add_sessions, analyze, write_story
from server.parse import classify_headline, headline_score, parse_8k_text, parse_compact, parse_nasdaq_history, tape_sentiment
from server.sources import _dedupe
from server.tsla import build_tsla_stance, market_link


def _weekdays(n, start=date(2023, 1, 2)):
    days = []
    d = start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    return days


def _bars_from_closes(closes, days):
    bars = []
    for day, close in zip(days, closes):
        bars.append({
            "date": day,
            "open": close * 0.995,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 1_000_000,
        })
    return bars


class EngineTests(unittest.TestCase):
    def test_add_sessions_skips_weekend(self):
        # 2024-01-05 was a Friday.
        self.assertEqual(add_sessions("2024-01-05", 1), "2024-01-08")
        # MLK Day on Jan 15 is not an equity session.
        self.assertEqual(add_sessions("2024-01-08", 5), "2024-01-16")

    def test_uptrend_base_sits_above_the_last_close(self):
        days = _weekdays(220)
        closes = []
        px = 80.0
        for _ in days:
            px *= 1.002
            closes.append(px)
        model = analyze(_bars_from_closes(closes, days), [(d, 100.0) for d in days], {}, mark=closes[-1])
        self.assertGreater(model["targets"]["m1"]["base"], closes[-1] * 1.01)
        for key in ("m1", "q1"):
            target = model["targets"][key]
            self.assertLessEqual(target["bear"], target["base"])
            self.assertLessEqual(target["base"], target["bull"])
            self.assertAlmostEqual(sum(p["weight"] for p in target["parts"]), 1, places=3)
            self.assertGreater(len(target["parts"]), 0)

    def test_beta_is_two_when_the_stock_moves_twice_bitcoin(self):
        rng = random.Random(2)
        days = _weekdays(160)
        btc = 100.0
        mstr = 40.0
        closes = []
        pairs = []
        for day in days:
            shock = (rng.random() - 0.48) * 0.02
            btc *= 1 + shock
            mstr *= 1 + 2 * shock
            closes.append(mstr)
            pairs.append((day, btc))
        model = analyze(_bars_from_closes(closes, days), pairs, {}, mark=closes[-1])
        self.assertAlmostEqual(model["beta"]["s63"]["beta"], 2.0, places=6)
        self.assertAlmostEqual(model["beta"]["s63"]["corr"], 1.0, places=6)
        self.assertGreater(len(model["paths"]["h21"]), 50)

    def test_two_votes_make_a_call_and_one_does_not(self):
        self.assertEqual(_call_label(2), "Buy")
        self.assertEqual(_call_label(-2), "Sell")
        self.assertEqual(_call_label(1), "Stand aside")
        table = {
            "rsi": {"left": "high", "right": "low", "n_left": 100, "n_right": 90, "m_left": 0.05, "m_right": 0.01},
            "macd": {"left": "up", "right": "down", "n_left": 100, "n_right": 100, "m_left": 0.01, "m_right": 0.005},
        }
        votes = _stance_votes(table)
        self.assertEqual(votes["rsi"], {"high": 1, "low": -1})
        self.assertIsNone(votes["macd"])

    def test_stance_label_matches_the_votes(self):
        days = _weekdays(400)
        closes = [100 + (i % 17) * 0.4 for i in range(len(days))]
        model = analyze(_bars_from_closes(closes, days), [(d, 100.0) for d in days], {}, mark=closes[-1])
        stance = model["stance"]
        self.assertEqual(stance["label"], _call_label(stance["net"]))
        self.assertEqual(len(stance["rows"]), 5)
        self.assertEqual(stance["net"], sum(row["vote"] for row in stance["rows"]))
        self.assertTrue(all(row["vote"] in (-1, 0, 1) for row in stance["rows"]))
        self.assertIn(stance["label"].lower(), stance["summary"])

    def test_likely_path_names_a_median_and_a_share(self):
        days = _weekdays(400)
        closes = [100 + (i % 17) * 0.4 for i in range(len(days))]
        model = analyze(_bars_from_closes(closes, days), [(d, 100.0) for d in days], {}, mark=closes[-1])
        likely = model["targets"]["m1"]["likely"]
        self.assertIsNotNone(likely)
        self.assertGreaterEqual(likely["n"], 30)
        self.assertGreaterEqual(likely["near"], 0)
        self.assertLessEqual(likely["near"], 1)
        self.assertEqual(likely["path"][0]["time"], days[-1])
        self.assertEqual(len(likely["path"]), 22)
        self.assertAlmostEqual(likely["path"][-1]["value"], likely["price"], places=2)
        shares = (likely["above_resistance"], likely["inside"], likely["below_support"])
        if all(share is not None for share in shares):
            self.assertAlmostEqual(sum(shares), 1, places=3)
            self.assertLess(likely["support"], likely["resistance"])

    def test_story_names_the_parity_gap(self):
        lines = write_story(
            150,
            180,
            150 / 180,
            {"label": "One month", "base": 170, "bull": 190, "bear": 140},
            {"sentence": "The macro tape is mixed."},
            {"mean": 220, "low": 140, "high": 400, "buy": 13, "hold": 0, "sell": 0},
        )
        self.assertIn("16.7%", lines[0])
        self.assertIn("170.00", lines[1])
        self.assertIn("220.00", lines[3])

    def test_8k_parser_reads_the_filing_language(self):
        sample = (
            "As of September 27, 2026 BTC Purchased (1) Aggregate Purchase Price (in millions) (2) "
            "Average Purchase Price (2) Aggregate BTC Holdings Aggregate Purchase Price (in billions) (2) "
            "Average Purchase Price (2) 1,665 $ 142.7 $ 85,681 847,666 $ 63.95 $ 75,437 "
            "As of September 27, 2026, the balances of the USD Reserve and USD Cash were "
            "$5.02 billion and $1.00 billion, respectively."
        )
        parsed = parse_8k_text(sample)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["btc"], 847666)
        self.assertEqual(parsed["period_btc"], 1665)
        self.assertAlmostEqual(parsed["avg_cost"], 75437)
        self.assertAlmostEqual(parsed["cost_usd"], 63.95e9)
        self.assertAlmostEqual(parsed["usd_reserve"], 5.02e9)
        self.assertAlmostEqual(parsed["usd_cash"], 1.0e9)
        self.assertEqual(parsed["as_of"], "2026-09-27")

    def test_headline_tags(self):
        tags, tone = classify_headline("Strategy plunges after a share offering")
        self.assertIn("capital", tags)
        self.assertEqual(tone, "negative")
        tags, _ = classify_headline("Strategy buys more bitcoin")
        self.assertIn("treasury", tags)
        self.assertLess(headline_score("Strategy plunges after a share offering"), 0)
        self.assertIsNone(headline_score("Strategy files a routine update"))
        published = "2026-09-30T14:00:00-04:00"
        items = [
            {"title": "Tesla plunges after a recall", "published": published, "kind": "news"},
            {"title": "Tesla drops on a delivery miss", "published": published, "kind": "news"},
            {"title": "Musk warning hits Tesla", "published": published, "kind": "news"},
            {"title": "Tesla lawsuit adds to the slide", "published": published, "kind": "news"},
            {"title": "A quiet market note", "published": published, "kind": "news"},
        ]
        tone_card = tape_sentiment(items, "tsla", today=date(2026, 9, 30))
        self.assertEqual(tone_card["label"], "Negative")
        self.assertEqual(tone_card["window"], "today")
        self.assertLess(tone_card["score"], -0.08)
        self.assertIsNone(tape_sentiment(items[:2], "tsla", today=date(2026, 9, 30))["score"])

    def test_compact_numbers(self):
        self.assertAlmostEqual(parse_compact("$60.627B"), 60.627e9)
        self.assertAlmostEqual(parse_compact("391.98M"), 391.98e6)
        self.assertIsNone(parse_compact("N/A"))

    def test_nasdaq_rows_come_back_oldest_first(self):
        payload = {
            "data": {
                "tradesTable": {
                    "rows": [
                        {"date": "09/29/2026", "close": "$154.67", "volume": "1,000", "open": "$150", "high": "$155", "low": "$149"},
                        {"date": "09/28/2026", "close": "$157.14", "volume": "2,000", "open": "$156", "high": "$158", "low": "$155"},
                    ]
                }
            }
        }
        bars = parse_nasdaq_history(payload)
        self.assertEqual([b["date"] for b in bars], ["2026-09-28", "2026-09-29"])
        self.assertEqual(bars[-1]["close"], 154.67)

    def test_nasdaq_wing_is_not_labeled_bitcoin(self):
        rng = random.Random(7)
        days = _weekdays(160)
        qqq = 100.0
        stock = 40.0
        closes = []
        pairs = []
        for day in days:
            shock = (rng.random() - 0.48) * 0.02
            qqq *= 1 + shock
            stock *= 1 + 2 * shock
            closes.append(stock)
            pairs.append((day, qqq))
        bars = _bars_from_closes(closes, days)
        model = analyze(bars, pairs, {"qqq": pairs}, mark=closes[-1], factor_name="Nasdaq", score_factor=False)
        names = [part["name"] for part in model["targets"]["m1"]["parts"]]
        self.assertIn("Nasdaq", names)
        self.assertNotIn("Bitcoin", names)
        self.assertNotIn("bitcoin", model["regime"]["sentence"].lower())
        self.assertNotIn("btc", [row["id"] for row in model["regime"]["signals"]])
        self.assertIn("qqq", [row["id"] for row in model["regime"]["signals"]])
        self.assertAlmostEqual(model["beta"]["s63"]["beta"], 2.0, places=6)
        link = market_link(closes, [price for _day, price in pairs], [4.2] * len(closes))
        self.assertEqual(link["name"], "Nasdaq 100")
        self.assertEqual(link["symbol"], "QQQ")
        self.assertAlmostEqual(link["nasdaq63"]["beta"], 2.0, places=2)
        self.assertAlmostEqual(link["nasdaq63"]["corr"], 1.0, places=2)
        joined = " ".join(note.lower() for note in model["targets"]["m1"]["notes"])
        self.assertNotIn("bitcoin", joined)

    def test_tsla_stance_rows_match_their_votes(self):
        days = _weekdays(420)
        closes = [200 + (i % 23) * 0.8 for i in range(len(days))]
        qqq = [100 * (1.0004 ** i) for i in range(len(days))]
        yld = [4.2 + (i % 11) * 0.02 for i in range(len(days))]
        stance = build_tsla_stance(_bars_from_closes(closes, days), qqq, yld)
        self.assertEqual([row["id"] for row in stance["rows"]], ["qqq21", "rates", "resid", "trend", "vol", "draw"])
        self.assertEqual(stance["need"], 2)
        self.assertTrue(all(row["vote"] in (-1, 0, 1) for row in stance["rows"]))
        self.assertEqual(stance["net"], sum(row["vote"] for row in stance["rows"]))
        mechanical = "Buy" if stance["net"] >= 2 else "Sell" if stance["net"] <= -2 else "Stand aside"
        self.assertIn(stance["label"], (mechanical, "Stand aside"))
        self.assertIn(stance["label"].lower(), stance["summary"])


class NewsTapeTests(unittest.TestCase):
    def test_recent_filings_stay_when_headlines_fill_the_tape(self):
        headlines = [
            {"title": f"Headline {i}", "published": f"2026-09-30T{i:02d}:00:00+00:00", "kind": "news"}
            for i in range(12)
        ]
        filing = {
            "title": "SEC 8-K filed 2026-08-01",
            "published": "2026-08-01T20:00:00+00:00",
            "kind": "filing",
        }
        tape = _dedupe(headlines + [filing], limit=8, pin_filings=2)
        self.assertEqual(len(tape), 8)
        self.assertIn("SEC 8-K filed 2026-08-01", [item["title"] for item in tape])
        self.assertEqual(tape[0]["title"], "Headline 11")


if __name__ == "__main__":
    unittest.main()
