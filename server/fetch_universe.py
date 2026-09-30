"""Download split-adjusted daily OHLCV for the research universe from Nasdaq's public endpoint.

python -m server.fetch_universe            # writes validation/data/universe/<SYM>.json
Same provider and parser the live app uses; one request per symbol, paced.
"""
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

import httpx

from .indicators import sanitize_bars, validate_bars
from .parse import parse_nasdaq_history
from .sources import BROWSER

STOCKS = ['NVDA','AMD','AAPL','MSFT','AMZN','META','GOOGL','NFLX','AVGO','CRM','ADBE','UBER','SHOP','PLTR','COIN',
          'MARA','RIOT','SMCI','ENPH','BA','JPM','XOM','CAT','DIS','NKE','INTC','PYPL','ROKU','SNAP','F']
ETFS = ['SPY','IWM','XLE','XLF','GLD','TLT','ARKK','SMH']
CONFIRM = ['AMAT','LRCX','MU','QCOM','TXN','ORCL','NOW','INTU','ISRG','LULU','SBUX','MCD','HD','LOW','COST','WMT',
           'PEP','KO','PG','JNJ','UNH','PFE','MRK','GS','MS','BAC','C','WFC','CVX','COP','SLB','DE','GE','HON','LMT','DAL']
CONFIRM_ETFS = []
OUT = Path('validation/data/universe')


async def one(client, sym, asset):
    r = await client.get(f'https://api.nasdaq.com/api/quote/{sym}/historical',
                         params={'assetclass': asset, 'fromdate': '2014-01-01', 'todate': date.today().isoformat(), 'limit': '99999'})
    r.raise_for_status()
    bars, report = sanitize_bars(parse_nasdaq_history(r.json()))
    validate_bars(bars)
    return bars, report


async def main():
    out_dir = Path('validation/data/confirm') if '--confirm' in sys.argv else OUT
    groups = (('stocks', CONFIRM), ('etf', CONFIRM_ETFS)) if '--confirm' in sys.argv else (('stocks', STOCKS), ('etf', ETFS))
    out_dir.mkdir(parents=True, exist_ok=True)
    repairs = {}
    headers = {'User-Agent': BROWSER, 'Accept': 'application/json', 'Referer': 'https://www.nasdaq.com/'}
    async with httpx.AsyncClient(timeout=30, headers=headers, follow_redirects=True) as client:
        for asset, syms in groups:
            for s in syms:
                try:
                    if (out_dir / f'{s}.json').exists() and '--refresh' not in sys.argv:
                        continue
                    bars, report = await one(client, s, asset)
                    (out_dir / f'{s}.json').write_text(json.dumps(bars))
                    repairs[s] = report
                    print(s, len(bars), bars[0]['date'], bars[-1]['date'],
                          f"repaired={len(report['repaired'])} dropped={len(report['dropped'])}")
                except Exception as e:
                    print(s, 'FAILED', type(e).__name__, str(e)[:80], file=sys.stderr)
                await asyncio.sleep(0.6)
    if repairs:
        (out_dir / '_repairs.json').write_text(json.dumps(repairs, indent=1))

if __name__ == '__main__':
    asyncio.run(main())
