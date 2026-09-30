import asyncio
import math
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from .engine import _best_line, _macd_hist_series, _pivots, _rsi, _rsi_series
from .forecast import forecast_history
from .indicators import atr_adx, validate_bars
from .parse import parse_binance_klines, parse_compact
from .sessions import add_sessions, completed_bars
from .sources import Feed
from .swing import Config, features, intrabar_exit, replay
from .test_engine import _weekdays


def bars(n=500):
    days = _weekdays(n)
    out = []
    for i,d in enumerate(days):
        c = 100*math.exp(0.001*i+0.03*math.sin(i/7))
        out.append(dict(date=d,open=c*0.995,high=c*1.02,low=c*0.98,close=c,volume=1e6*(1+(i%5)/4)))
    return out


class IndicatorTests(unittest.TestCase):
    def test_flat_rsi_is_neutral(self):
        self.assertEqual(_rsi([100.0]*50),50)
        self.assertEqual(_rsi_series([100.0]*50)[-1],50)

    def test_atr_includes_overnight_gap(self):
        b = [dict(date=d,open=100,high=101,low=99,close=100,volume=1) for d in _weekdays(16)]
        b[15].update(open=110,high=111,low=109,close=110)
        atr,adx,_,_ = atr_adx(b)
        self.assertAlmostEqual(atr[14],2)
        self.assertAlmostEqual(atr[15],(13*2+11)/14)

    def test_macd_first_histogram_has_26_plus_9_minus_one_bars(self):
        hist = _macd_hist_series([float(i+1) for i in range(50)])
        self.assertTrue(all(v is None for v in hist[:33]))
        self.assertIsNotNone(hist[33])

    def test_nonfinite_and_bad_candles_rejected(self):
        self.assertIsNone(parse_compact('NaN'))
        for invalid in (float('nan'),float('inf'),-1):
            b=bars(2); b[1]['close']=invalid
            with self.assertRaises(ValueError): validate_bars(b)
        b=bars(2); b[1]['low']=b[1]['high']+1
        with self.assertRaises(ValueError): validate_bars(b)

    def test_duplicate_dates_rejected(self):
        b=bars(2); b[1]['date']=b[0]['date']
        with self.assertRaises(ValueError): validate_bars(b)

    def test_pivot_needs_five_future_bars_before_confirmation(self):
        b=bars(25)
        b[18]['high']=1000
        self.assertNotIn(18,_pivots(b[:23])[0])
        self.assertIn(18,_pivots(b[:24])[0])

    def test_later_break_invalidates_old_support(self):
        b=[]
        for i,d in enumerate(_weekdays(100)):
            base=100+0.2*i
            b.append(dict(date=d,open=base+4,close=base+4,high=base+7,low=base if i in (20,40,60) else base+2,volume=1000))
        self.assertIsNotNone(_best_line(b,[20,40,60],'support',0))
        b[80].update(open=90,high=91,low=89,close=90)
        self.assertIsNone(_best_line(b,[20,40,60],'support',0))


class TimingTests(unittest.TestCase):
    def test_holidays_are_not_sessions(self):
        self.assertEqual(add_sessions('2026-07-02',1),'2026-07-06')
        self.assertEqual(add_sessions('2025-01-08',1),'2025-01-10')

    def test_early_close_and_settling_buffer(self):
        b=[dict(date='2026-11-25'),dict(date='2026-11-27')]
        out,_=completed_bars(b,datetime(2026,11,27,18,10,tzinfo=timezone.utc))
        self.assertEqual(out[-1]['date'],'2026-11-25')
        out,_=completed_bars(b,datetime(2026,11,27,18,16,tzinfo=timezone.utc))
        self.assertEqual(out[-1]['date'],'2026-11-27')

    def test_btc_close_is_not_available_at_same_day_stock_close(self):
        start=int(datetime(2026,9,28,tzinfo=timezone.utc).timestamp()*1000)
        row=[start,'1','1','1','65000','1',start+86400000-1]
        self.assertEqual(parse_binance_klines([row],datetime(2026,9,28,20,tzinfo=timezone.utc)),[])
        self.assertEqual(parse_binance_klines([row],datetime(2026,9,29,1,tzinfo=timezone.utc)),[('2026-09-29',65000)])

    def test_features_do_not_change_when_future_is_appended(self):
        b=bars(420); q=[(x['date'],100+i/10) for i,x in enumerate(b)]
        self.assertEqual(features(b[:310],q[:310]),features(b,q)[:310])

    def test_forecast_selection_and_intervals_are_causal(self):
        b=bars(430)
        before=forecast_history(b[:390],5)
        after=forecast_history(b,5)
        for key in before[0]:
            self.assertEqual(before[0][key],after[0][key])
            self.assertEqual(before[2][key],after[2][key])
        for key in before[3]: self.assertEqual(before[3][key],after[3][key])


class ExecutionTests(unittest.TestCase):
    def fixture(self):
        b=[dict(date=d,open=100,high=101,low=99,close=100,volume=1000) for d in _weekdays(80)]
        r=[dict(date=x['date'],setup=None,plan=None,exit=False,atr14=2) for x in b]
        r[61].update(setup='Breakout',plan=dict(reference=100,stop=95,target=110,min_open=98,max_open=102))
        return b,r

    def test_entry_uses_next_open_not_signal_close(self):
        b,r=self.fixture(); b[62].update(open=101,high=102,low=100,close=101)
        r[61]['plan']['target']=112  # retain enough reward after the opening move
        out=replay(b,r,start_index=61)
        self.assertEqual(out['events'][0]['date'],b[62]['date'])
        self.assertAlmostEqual(out['events'][0]['price'],101*1.001)

    def test_stop_gap_can_exceed_one_r(self):
        b,r=self.fixture(); b[63].update(open=80,high=82,low=78,close=80)
        out=replay(b,r,start_index=61)
        trade=out['trades'][0]
        self.assertEqual(trade['reason'],'Gap through stop')
        self.assertAlmostEqual(trade['exit'],80*.999)
        self.assertLess(trade['r_multiple'],-3)

    def test_same_bar_ambiguity_is_conservative(self):
        self.assertEqual(intrabar_exit(dict(stop=95,target=110),dict(open=100,high=111,low=94)),(95,'Both touched: stop first'))

    def test_chasing_open_is_canceled(self):
        b,r=self.fixture(); b[62].update(open=108,high=109,low=107,close=108)
        out=replay(b,r,start_index=61)
        self.assertEqual(out['stats']['trades'],0)
        self.assertEqual(out['stats']['canceled_entries'],1)

    def test_exit_decision_at_close_waits_for_next_open(self):
        b,r=self.fixture(); r[64]['exit']=True
        out=replay(b,r,start_index=61)
        self.assertEqual(out['trades'][0]['exit_date'],b[65]['date'])

    def test_future_bars_cannot_rewrite_trade_events(self):
        b,r=self.fixture(); r[64]['exit']=True
        first=replay(b[:70],r[:70],start_index=61)
        full=replay(b,r,start_index=61)
        self.assertEqual(first['events'],[e for e in full['events'] if e['date']<=b[69]['date']])
        self.assertEqual(first['equity'],full['equity'][:len(first['equity'])])

    def test_costs_reduce_pnl(self):
        b,r=self.fixture(); b[63].update(open=112,high=113,low=111,close=112)
        cheap=replay(b,r,Config(cost_bps=0),start_index=61)
        dear=replay(b,r,Config(cost_bps=25),start_index=61)
        self.assertGreater(cheap['trades'][0]['return'],dear['trades'][0]['return'])


class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_refresh_is_visible_and_recovery_clears_flag(self):
        feed=Feed()
        try:
            await feed.cached('test',0,AsyncMock(return_value=[1]))
            with self.assertLogs('keel',level='WARNING'):
                value=await feed.cached('test',0,AsyncMock(side_effect=RuntimeError('offline')))
            self.assertEqual(value,[1])
            self.assertIn('test',feed.stale_keys)
            await feed.cached('test',0,AsyncMock(return_value=[2]))
            self.assertNotIn('test',feed.stale_keys)
        finally: await feed.aclose()


class IntegrationTests(unittest.TestCase):
    def test_stale_required_feed_blocks_new_entry(self):
        from .service import _quality_gate
        model={'swing':{'label':'Buy setup','plan':{'stop':95},'action_if_flat':'Buy setup'}}
        quality={'stale':False,'excluded_unfinished':0,'recent_missing':[]}
        feed=type('FakeFeed',(),{'stale_keys':{'daily'}})()
        warnings=[]
        _quality_gate(model,quality,feed,'mstr',warnings)
        self.assertEqual(model['swing']['label'],'Data blocked')
        self.assertIsNone(model['swing']['plan'])
        self.assertTrue(warnings)

    def test_near_zero_yields_are_not_rescaled(self):
        from .service import _scale_yield
        pairs=[('2020-01-02',0.1),('2020-01-03',0.15)]
        self.assertEqual(_scale_yield(pairs),pairs)

    def test_tsla_shared_training_matches_each_separate_rule(self):
        from .tsla import _all_own_buckets, _own_buckets, _states, RULES
        b=bars(700); q=[100+i/10 for i in range(len(b))]; y=[4+0.4*math.sin(i/50) for i in range(len(b))]
        states=_states(b,q,y)
        samples=[(i,states[i],b[i+21]['close']/b[i]['close']-1) for i in range(63,len(b)-21)]
        combined=_all_own_buckets(samples)
        for rule,*_ in RULES:
            self.assertEqual(combined[rule],_own_buckets(samples,rule))


if __name__ == '__main__': unittest.main()
