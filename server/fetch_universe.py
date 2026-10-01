"""Download split-adjusted daily OHLCV for the research universe from Nasdaq's public endpoint.

python -m server.fetch_universe            # writes validation/data/universe/<SYM>.json
(--confirm and --fresh fetch the held-out sets)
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
# Untouched until the range test was pre-registered (validation/PREREGISTERED_RANGES.md).
FRESH = ['ABBV','ABT','ACN','ADP','AMGN','AXP','BKNG','BLK','BMY','CMCSA','CSCO','CVS','DHR','EOG','FDX','GILD',
         'IBM','KLAC','LLY','MA','MDT','MMM','MO','NEE','NOC','PM','RTX','SCHW','SPGI','T','TGT','TMO','UNP','UPS',
         'V','VZ','MRNA','ZM','ETSY','W','CVNA','NIO','BABA','MELI','TTD','SE','PANW','CRWD']
# Untouched until the swing test was pre-registered (validation/PREREGISTERED_SWING.md).
FRESH2 = ['ADI','AEP','AFL','AIG','ALL','AMT','AON','APD','AZO','BDX','BK','BSX','CB','CCI','CI','CL','CME','COF','CSX',
          'D','DUK','ECL','EMR','EW','FIS','GD','GIS','GM','HCA','HUM','ICE','ITW','KMB','MCK','MCO','MDLZ','MET','MMC',
          'MSI','NSC','ORLY','PGR','PH','PLD','PNC','PSA','SHW','SO','SYK','TRV','USB','VRTX','WM','ZTS','NET','DDOG',
          'OKTA','TWLO','LYFT','PINS','DOCU','ZS','MDB','TEAM']
OUT = Path('validation/data/universe')


async def one(client, sym, asset):
    r = await client.get(f'https://api.nasdaq.com/api/quote/{sym}/historical',
                         params={'assetclass': asset, 'fromdate': '2014-01-01', 'todate': date.today().isoformat(), 'limit': '99999'})
    r.raise_for_status()
    bars, report = sanitize_bars(parse_nasdaq_history(r.json()))
    validate_bars(bars)
    return bars, report


async def main():
    if '--fresh2' in sys.argv:
        out_dir, groups = Path('validation/data/fresh2'), (('stocks', FRESH2),)
    elif '--fresh' in sys.argv:
        out_dir, groups = Path('validation/data/fresh'), (('stocks', FRESH),)
    elif '--confirm' in sys.argv:
        out_dir, groups = Path('validation/data/confirm'), (('stocks', CONFIRM), ('etf', CONFIRM_ETFS))
    else:
        out_dir, groups = OUT, (('stocks', STOCKS), ('etf', ETFS))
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
