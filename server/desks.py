"""The desks KEEL watches. MSTR and TSLA are built in and specialized; any other ticker is a generic desk.

Extra tickers live in ``data/watchlist.json`` so they survive restarts. Adding one is validated against the
same public sources the app already uses (daily history plus a live quote) before it is accepted.
"""
import json
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from .journal import DATA_DIR

MAX_EXTRA = 12
SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


@dataclass(frozen=True)
class Desk:
    id: str
    symbol: str
    name: str
    kind: str          # 'mstr' | 'tsla' | 'generic'
    asset: str         # Nasdaq asset class: 'stocks' | 'etf'
    builtin: bool
    cik: str | None = None

    def public(self) -> dict:
        d = asdict(self)
        d.pop('cik')
        return d


BUILTIN = (
    Desk('mstr', 'MSTR', 'Strategy', 'mstr', 'stocks', True, '0001050446'),
    Desk('tsla', 'TSLA', 'Tesla', 'tsla', 'stocks', True, '0001318605'),
)


def desk_id(symbol: str) -> str:
    return re.sub(r"[^a-z0-9]", "_", symbol.lower())


def builtin(desk_key: str) -> Desk:
    for d in BUILTIN:
        if d.id == desk_key:
            return d
    raise KeyError(desk_key)


class Registry:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DATA_DIR / 'watchlist.json'
        self._lock = threading.Lock()

    def _extra(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text())
            return [x for x in data if isinstance(x, dict) and SYMBOL.match(str(x.get('symbol', '')))]
        except (OSError, ValueError):
            return []

    def _save(self, rows: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(rows, indent=1))
        tmp.replace(self.path)

    def all(self) -> list[Desk]:
        with self._lock:
            extra = [Desk(desk_id(x['symbol']), x['symbol'], x.get('name') or x['symbol'], 'generic',
                          x.get('asset', 'stocks'), False, x.get('cik')) for x in self._extra()]
        return list(BUILTIN) + extra

    def get(self, key: str | None) -> Desk | None:
        key = (key or 'mstr').lower()
        return next((d for d in self.all() if d.id == key), None)

    def add(self, symbol: str, name: str, asset: str, cik: str | None = None) -> Desk:
        symbol = (symbol or '').strip().upper()
        if not SYMBOL.match(symbol):
            raise ValueError('Enter a ticker such as NVDA or BRK.B.')
        with self._lock:
            rows = self._extra()
            if desk_id(symbol) in {d.id for d in BUILTIN} or any(desk_id(x['symbol']) == desk_id(symbol) for x in rows):
                raise ValueError(f'{symbol} is already on the dashboard.')
            if len(rows) >= MAX_EXTRA:
                raise ValueError(f'The dashboard holds at most {MAX_EXTRA} extra tickers. Remove one first.')
            row = {'symbol': symbol, 'name': (name or symbol).strip()[:60], 'asset': asset if asset in ('stocks', 'etf') else 'stocks'}
            if cik:
                row['cik'] = cik
            rows.append(row)
            self._save(rows)
        return self.get(desk_id(symbol))

    def remove(self, key: str) -> None:
        if any(d.id == key for d in BUILTIN):
            raise ValueError('MSTR and TSLA are built in and cannot be removed.')
        with self._lock:
            rows = self._extra()
            kept = [x for x in rows if desk_id(x['symbol']) != key]
            if len(kept) == len(rows):
                raise KeyError(key)
            self._save(kept)
