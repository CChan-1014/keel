import json
import math
import random
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from .engine import _linreg
from .forecast import build_forecasts, rolling_fits
from .volmodel import NORMAL_Q, VolModel, interval_score, regime_label

ROOT = Path(__file__).resolve().parents[1]


def walk(n, seed=3, vol=0.02, start=100.0):
    rng = random.Random(seed)
    closes, c = [], start
    for k in range(n):
        v = vol * (3 if 600 <= k < 700 else 1)            # a stormy stretch
        c *= math.exp(rng.gauss(0, v))
        closes.append(c)
    return closes


def bars_from(closes):
    return [{"date": f"2010-01-01", "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6} for c in closes]


class VolModelTests(unittest.TestCase):
    def test_causal(self):
        closes = walk(1500)
        a = VolModel(closes[:1200]).band(1199, 21, empirical=True)
        b = VolModel(closes).band(1199, 21, empirical=True)
        for k in ("low", "high", "sigma", "q_low", "q_high"):
            self.assertAlmostEqual(a[k], b[k], places=12)

    def test_sigma_grows_with_horizon_and_reverts(self):
        vm = VolModel(walk(1500), phi=0.92)
        self.assertLess(vm.sigma(1400, 5), vm.sigma(1400, 21))
        # inside the stormy stretch tomorrow's vol is above the long-run level, so per-day variance falls with horizon
        i = 690
        self.assertGreater(vm.regime(i), 1.25)
        self.assertEqual(regime_label(vm.regime(i)), "stormy")
        self.assertGreater(vm.sigma(i, 1) ** 2, vm.sigma(i, 63) ** 2 / 63)

    def test_normal_band_uses_normal_quantile(self):
        vm = VolModel(walk(900))
        b = vm.band(800, 10, empirical=False)
        self.assertAlmostEqual(math.log(b["high"] / walk(900)[800]), NORMAL_Q * b["sigma"], places=12)

    def test_interval_score(self):
        self.assertAlmostEqual(interval_score(90, 110, 100), math.log(110 / 90))
        miss = interval_score(90, 110, 120)
        self.assertAlmostEqual(miss, math.log(110 / 90) + 10 * math.log(120 / 110))


class RollingFitTests(unittest.TestCase):
    def test_matches_linreg(self):
        closes = walk(400, seed=9)
        fits = rolling_fits(closes)
        for n in (21, 63, 252):
            for i in (n - 1, 300, 399):
                ref = _linreg([math.log(c) for c in closes[i - n + 1:i + 1]])
                self.assertAlmostEqual(fits[n][i][0], ref[0], places=10)
                self.assertAlmostEqual(fits[n][i][1], ref[1], places=9)
            self.assertIsNone(fits[n][n - 2])


class ForecastPayloadTests(unittest.TestCase):
    def test_vol_range_attached(self):
        out = build_forecasts(bars_from(walk(1400)))
        f = next(x for x in out if x["sessions"] == 21)
        vr = f["vol_range"]
        self.assertLess(vr["low"], vr["high"])
        self.assertIn(vr["regime"], ("calm", "normal", "stormy"))
        self.assertEqual(vr["model"], "range-1.1")
        if vr["tested"]:
            self.assertFalse(vr["tested"]["passed"])   # failed its pre-registered bar; must never be presented as passed


class EvidenceFileTests(unittest.TestCase):
    def test_range_evidence_records_failure(self):
        ev = json.loads((ROOT / "validation" / "range_evidence.json").read_text())
        self.assertFalse(ev["decision"]["ship"])
        self.assertFalse(ev["round1_decision"]["ship"])
        self.assertEqual(ev["decision"]["stocks"], 48)


class CacheHeaderTests(unittest.TestCase):
    def test_page_is_revalidated(self):
        from . import main
        if not (main.DIST / "index.html").exists():
            self.skipTest("UI not built")
        client = TestClient(main.app)          # no lifespan: only the static routes are exercised
        r = client.get("/")
        self.assertEqual(r.headers.get("cache-control"), "no-cache")
        asset = next((main.DIST / "assets").glob("*.js"))
        r = client.get(f"/assets/{asset.name}")
        self.assertIn("immutable", r.headers.get("cache-control", ""))


if __name__ == "__main__":
    unittest.main()


class SingleFlightTests(unittest.TestCase):
    def test_concurrent_builds_share_one_run(self):
        import asyncio
        from unittest import mock
        from . import service
        calls = []

        async def fake(feed, desk):
            calls.append(desk.id)
            await asyncio.sleep(0.05)
            return {"desk": desk.id, "rows": [1, 2]}

        async def run():
            desk = service._as_desk("tsla")
            with mock.patch.object(service, "_dashboard_nasdaq", fake):
                a, b, c = await asyncio.gather(*(service.build_dashboard(None, desk) for _ in range(3)))
                a["rows"].append(3)                       # callers get independent copies
                self.assertEqual(b["rows"], [1, 2])
                await service.build_dashboard(None, desk)  # a later call builds again
            return calls

        self.assertEqual(asyncio.run(run()), ["tsla", "tsla"])


class ConfidenceTests(unittest.TestCase):
    def test_barrier_outcome(self):
        from . import confidence as C
        closes = [100.0] * 300
        bars = [{"date": f"2020-01-{k:03d}", "open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1e6} for k, c in enumerate(closes)]
        bars[261]["high"] = 200.0                                 # day after bar 260: a huge spike up
        book = C.Book(bars, [])
        win, r = book.outcome(260, "buy")
        self.assertEqual((win, r), (1, C.UP))
        win, r = book.outcome(260, "sell")
        self.assertEqual(win, 0)                                    # for a sell the spike is the stop

    def test_grades_and_odds_lookup(self):
        from . import confidence as C
        self.assertEqual(C.grade(0.62), "high")
        self.assertEqual(C.grade(0.56), "good")
        self.assertEqual(C.grade(0.53), "fair")
        self.assertEqual(C.grade(0.45), "low")
        model = C.load_model()
        if model is None:
            self.skipTest("no confidence model")
        vm = C.live_vm(walk(1500))
        o = C.odds(vm, 690, "buy", model)                           # inside the stormy stretch
        self.assertIn(o["band"], ("stormy", "extreme"))
        self.assertGreater(o["p"], C.odds(vm, 1400, "buy", model)["p"] - 0.2)

    def test_scorecard_order(self):
        from . import scorecard as SC
        rows = SC.build({}, "TEST")
        order = {"proven": 0, "measured": 1, "no_edge": 2, "untested": 3}
        tiers = [order[r["tier"]] for r in rows]
        self.assertEqual(tiers, sorted(tiers))
        self.assertEqual([r["rank"] for r in rows], list(range(1, len(rows) + 1)))


class SwingStanceTests(unittest.TestCase):
    def test_votes_are_causal(self):
        from . import swing_factors as SF
        closes = walk(900, seed=4)
        dates = []
        from datetime import date, timedelta
        d = date(2018, 1, 1)
        while len(dates) < 900:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += timedelta(days=1)
        bars = [{"date": dt, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6} for dt, c in zip(dates, closes)]
        a = SF.Frame(bars[:700], []).votes(690, 21)
        b = SF.Frame(bars, []).votes(690, 21)
        for f in ("tsmom", "trend200", "reversal", "volregime", "samemonth"):
            self.assertEqual(a[f], b[f], f)

    def test_grades(self):
        from . import swing_stance as SS
        self.assertEqual(SS.grade(0.06), "strong_bull")
        self.assertEqual(SS.grade(0.03), "bull")
        self.assertEqual(SS.grade(0.0), "neutral")
        self.assertEqual(SS.grade(-0.03), "bear")
        self.assertEqual(SS.grade(-0.06), "strong_bear")

    def test_evidence_matches_preregistration(self):
        from .swing_study import PREREGISTERED
        ev = json.loads((ROOT / "validation" / "swing_evidence.json").read_text())
        self.assertEqual(ev["weights"], PREREGISTERED)
        self.assertEqual(ev["test"]["stocks"], 62)


class CryptoTests(unittest.TestCase):
    def test_metric_unbiased_on_random_walk(self):
        ev = json.loads((ROOT / "validation" / "crypto_evidence.json").read_text())
        for k, x in ev["null_check"].items():        # mean of 64 random-walk runs
            self.assertLess(abs(x), 0.01, k)

    def test_liquidation_map_mechanics(self):
        from . import crypto_live as CL
        t0, hour = 1_700_000_000_000, 3_600_000
        bars, oi = [], []
        for k in range(60):
            px = 100.0
            bars.append([t0 + k * hour, px, px * 1.001, px * 0.999, px, 1000.0, 0, 0, 0, 500.0])
            oi.append({"timestamp": t0 + (k + 1) * hour, "sumOpenInterest": 1000 + 10 * k, "sumOpenInterestValue": 0})
        m = CL.liquidation_map({"oi_hist": oi, "hourly": bars}, 100.0)
        self.assertIsNotNone(m)
        # 10x and 25x tiers carry the most weight: long liquidations at 100*(1-1/L+0.005)
        self.assertTrue(any(abs(m["largest_long"]["price"] - p) < 1.0 for p in (90.5, 96.5)), m["largest_long"])
        self.assertTrue(any(abs(m["largest_short"]["price"] - p) < 1.0 for p in (109.5, 103.5)), m["largest_short"])
        self.assertGreater(m["long_total"], 0)

    def test_crypto_result_recorded(self):
        ev = json.loads((ROOT / "validation" / "crypto_evidence.json").read_text())
        self.assertTrue(ev["test"]["H1"]["passed"])
        self.assertLess(ev["test"]["H4"]["funding_neg"]["mean"], 0)
