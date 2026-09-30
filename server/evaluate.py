"""Reproduce price-estimation checks and fixed-rule swing paper trades.

python -m server.evaluate --data-dir validation/data --output validation/results.json
Input files: MSTR.json, TSLA.json, QQQ.json, oldest-first OHLCV bars.
Use --csv and --benchmark-csv for other split-consistent daily OHLCV exports.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from .forecast import build_forecasts
from .indicators import validate_bars
from .sessions import calendar
from .swing import Config, features, replay


def read_bars(path):
    path=Path(path)
    if path.suffix.lower()=='.csv':
        with path.open(newline='') as f:
            rows=list(csv.DictReader(f))
        rows=[{k.lower():v for k,v in row.items()} for row in rows]
        data=[{'date':row['date'][:10],**{k:float(row[k]) for k in ('open','high','low','close','volume')}} for row in rows]
    else:
        data=json.loads(path.read_text())
    validate_bars(data)
    return data


def evaluate(bars, benchmark):
    pairs=[(b['date'],b['close']) for b in benchmark]
    base=Config()
    rows=features(bars,pairs,base)
    full=replay(bars,rows,base)
    recent=replay(bars,rows,base,start_index=max(252,len(bars)-252))
    costs={}
    for bp in (5,10,25):
        c=Config(cost_bps=bp)
        r=features(bars,pairs,c)
        costs[str(bp)]=replay(bars,r,c)['stats']
    session_dates={d.strftime('%Y-%m-%d') for d in calendar().sessions_in_range(bars[0]['date'],bars[-1]['date'])}
    observed={b['date'] for b in bars}
    return {'bars':len(bars),'first':bars[0]['date'],'last':bars[-1]['date'],
            'missing_sessions':sorted(session_dates-observed),
            'large_close_moves':[{'date':bars[i]['date'],'return':bars[i]['close']/bars[i-1]['close']-1}
                                 for i in range(1,len(bars)) if abs(bars[i]['close']/bars[i-1]['close']-1)>0.40],
            'full':full,'recent':recent,'cost_sensitivity':costs,'forecasts':build_forecasts(bars)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',default='validation/data')
    p.add_argument('--output',default='validation/results.json')
    p.add_argument('--csv')
    p.add_argument('--benchmark-csv')
    args=p.parse_args()
    if bool(args.csv)!=bool(args.benchmark_csv): p.error('provide both --csv and --benchmark-csv')
    root=Path(args.data_dir)
    benchmark_path=Path(args.benchmark_csv) if args.csv else root/'QQQ.json'
    benchmark=read_bars(benchmark_path)
    paths=[Path(args.csv)] if args.csv else [root/'MSTR.json',root/'TSLA.json']
    out={'method':'Retrospective causal replay; defaults fixed, not a claim of untouched prospective performance.',
         'selection_note':'An initial EMA-distance breakout filter was revised after inspecting sparse signal counts. No threshold search was conducted on profits; all reported results remain exploratory.',
         'limits':['Single-provider, retrospectively adjusted OHLCV; no corporate-action vintage archive.',
                   'No point-in-time event calendar, dividends, tax, cash interest, or intraday fill verification.',
                   'No short positions. Opening gaps can exceed planned risk. Small and dependent trade samples.',
                   'Forecast comparison is against the original trend component, not the full four-part blend.'],
         'inputs':{},'symbols':{}}
    for file in paths+[benchmark_path]:
        out['inputs'][file.name]={'sha256':hashlib.sha256(file.read_bytes()).hexdigest()}
    for path in paths:
        result=evaluate(read_bars(path),benchmark)
        out['symbols'][path.stem]=result
        print(path.stem,json.dumps({'full':result['full']['stats'],'recent':result['recent']['stats']}))
    dest=Path(args.output);dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(out,indent=2,allow_nan=False))
    print('Wrote',str(dest))


if __name__=='__main__': main()
