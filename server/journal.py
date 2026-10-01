"""Append-only signal journal: what KEEL said, when, from which inputs.

Recomputing from provider history can silently change the past (late corrections, splits). This
records each completed session's triggers once; a later recompute that disagrees for an already
journaled session is written to ``restatements`` instead of overwriting anything. Forward results
are then measured on the record as it was.
"""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get('KEEL_DATA_DIR', Path(__file__).resolve().parents[1] / 'data'))
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (desk TEXT, as_of TEXT, rule_version TEXT, input_sha TEXT, logged_at REAL,
                                     PRIMARY KEY (desk, as_of, rule_version));
CREATE TABLE IF NOT EXISTS fires (desk TEXT, as_of TEXT, signal_id TEXT, side TEXT, close REAL, atr14 REAL,
                                  rule_version TEXT, input_sha TEXT, logged_at REAL,
                                  PRIMARY KEY (desk, as_of, signal_id, side, rule_version));
CREATE TABLE IF NOT EXISTS oracle (desk TEXT, as_of TEXT, score INTEGER, label TEXT, action TEXT, rule_version TEXT,
                                   logged_at REAL, PRIMARY KEY (desk, as_of, rule_version));
CREATE TABLE IF NOT EXISTS restatements (desk TEXT, as_of TEXT, signal_id TEXT, side TEXT, kind TEXT,
                                         rule_version TEXT, seen_at REAL);
"""


def _connect(path=None):
    path = Path(path) if path else DATA_DIR / 'journal.sqlite'
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.executescript(SCHEMA)
    return db


def input_hash(bars):
    tail = [[b['date'], b['open'], b['high'], b['low'], b['close'], b['volume']] for b in bars[-400:]]
    return hashlib.sha256(json.dumps(tail, separators=(',', ':')).encode()).hexdigest()[:16]


def record(desk, bars, triggers_by_date, rule_version, log_from=None, path=None, now=None):
    """``triggers_by_date``: {date: [(signal_id, side, close, atr14), ...]} for recent completed sessions.

    First sight of a session is journaled, but only for sessions on or after ``log_from`` so history is
    never backfilled and passed off as a contemporaneous call. Known sessions are compared; differences
    are restatements.
    Returns {'logged': n_new_fires, 'restated': n_differences}.
    """
    now = now or time.time()
    sha = input_hash(bars)
    db = _connect(path)
    logged = restated = 0
    try:
        with db:
            for day, fires in sorted(triggers_by_date.items()):
                known = db.execute('SELECT 1 FROM sessions WHERE desk=? AND as_of=? AND rule_version=?',
                                   (desk, day, rule_version)).fetchone()
                now_set = {(sid, side) for sid, side, *_ in fires}
                if not known and log_from and day < log_from:
                    continue
                if not known:
                    db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (desk, day, rule_version, sha, now))
                    for sid, side, close, atr in fires:
                        db.execute('INSERT OR IGNORE INTO fires VALUES (?,?,?,?,?,?,?,?,?)',
                                   (desk, day, sid, side, close, atr, rule_version, sha, now))
                        logged += 1
                    continue
                before = {(r[0], r[1]) for r in db.execute(
                    'SELECT signal_id, side FROM fires WHERE desk=? AND as_of=? AND rule_version=?', (desk, day, rule_version))}
                for sid, side in sorted(now_set - before):
                    restated += _note(db, desk, day, sid, side, 'appeared', rule_version, now)
                for sid, side in sorted(before - now_set):
                    restated += _note(db, desk, day, sid, side, 'disappeared', rule_version, now)
    finally:
        db.close()
    return {'logged': logged, 'restated': restated}


def _note(db, desk, day, sid, side, kind, rule_version, now):
    seen = db.execute('SELECT 1 FROM restatements WHERE desk=? AND as_of=? AND signal_id=? AND side=? AND kind=? AND rule_version=?',
                      (desk, day, sid, side, kind, rule_version)).fetchone()
    if seen:
        return 0
    db.execute('INSERT INTO restatements VALUES (?,?,?,?,?,?,?)', (desk, day, sid, side, kind, rule_version, now))
    return 1


def outcomes(desk, bars, limit=200, path=None):
    """Journaled fires with realized forward returns (next open to close h sessions after the signal)."""
    index = {b['date']: i for i, b in enumerate(bars)}
    db = _connect(path)
    try:
        rows = db.execute('SELECT as_of, signal_id, side, close, rule_version, input_sha, logged_at FROM fires '
                          'WHERE desk=? ORDER BY as_of DESC, signal_id LIMIT ?', (desk, limit)).fetchall()
        restated = db.execute('SELECT COUNT(*) FROM restatements WHERE desk=?', (desk,)).fetchone()[0]
        sessions = db.execute('SELECT COUNT(*), MIN(as_of), MAX(as_of) FROM sessions WHERE desk=?', (desk,)).fetchone()
    finally:
        db.close()
    out = []
    for day, sid, side, close, version, sha, at in rows:
        i = index.get(day)
        fwd = {}
        for h in (1, 5, 10):
            if i is not None and i + h < len(bars):
                fwd[str(h)] = bars[i + h]['close'] / bars[i + 1]['open'] - 1
        out.append({'as_of': day, 'signal_id': sid, 'side': side, 'close': close, 'rule_version': version,
                    'input_sha': sha, 'logged_at': at, 'forward': fwd})
    return {'fires': out, 'sessions_logged': sessions[0], 'first': sessions[1], 'last': sessions[2],
            'restatements': restated,
            'note': 'Forward values are raw next-open-to-close returns, not edge over baseline; they are a record, not a verdict.'}


def record_oracle(desk, as_of, score, label, action, rule_version, path=None, now=None):
    """Journal the fortune teller's reading for an official, completed session. First write wins; never rewritten."""
    db = _connect(path)
    try:
        with db:
            cur = db.execute('INSERT OR IGNORE INTO oracle VALUES (?,?,?,?,?,?,?)',
                             (desk, as_of, int(score), label, action, rule_version, now or time.time()))
        return cur.rowcount == 1
    finally:
        db.close()


def oracle_record(desk, bars, horizon=10, path=None):
    """How the journaled readings have actually done: bullish readings scored as hits when the next-open-to-close
    return ``horizon`` sessions later was positive, bearish when negative. HOLD readings are not scored.
    The stock's own base rate of up periods is returned so a hit rate can be judged against it."""
    index = {b['date']: i for i, b in enumerate(bars)}
    db = _connect(path)
    try:
        rows = db.execute('SELECT as_of, score, action FROM oracle WHERE desk=? ORDER BY as_of', (desk,)).fetchall()
    finally:
        db.close()
    scored = {'BUY': [], 'SELL': []}
    for day, score, action in rows:
        i = index.get(day)
        if action in scored and i is not None and i + horizon < len(bars):
            scored[action].append(bars[i + horizon]['close'] / bars[i + 1]['open'] - 1)
    ups = [bars[j + horizon]['close'] / bars[j + 1]['open'] - 1 for j in range(max(0, len(bars) - 520), len(bars) - horizon)]
    hits = sum(r > 0 for r in scored['BUY']) + sum(r < 0 for r in scored['SELL'])
    n = len(scored['BUY']) + len(scored['SELL'])
    return {'readings_logged': len(rows), 'scored': n, 'hits': hits, 'hit_rate': hits / n if n else None,
            'buy': {'n': len(scored['BUY']), 'mean': sum(scored['BUY']) / len(scored['BUY']) if scored['BUY'] else None},
            'sell': {'n': len(scored['SELL']), 'mean': sum(scored['SELL']) / len(scored['SELL']) if scored['SELL'] else None},
            'base_rate_up': sum(r > 0 for r in ups) / len(ups) if ups else None, 'horizon': horizon,
            'since': rows[0][0] if rows else None}
