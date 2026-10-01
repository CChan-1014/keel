"""User settings for alerts, stored in data/settings.json. Unknown keys are ignored; bad values fall back to defaults."""
import json
from pathlib import Path

from .journal import DATA_DIR

DEFAULTS = {
    'alert_dial': 'balanced',      # which signal frequency raises alerts: strict | balanced | active
    'os_notify': True,             # macOS notification centre (only while the server is running)
    'move_threshold_pct': 4.0,     # price-move alert: at least this many percent AND 2.5x the stock's typical daily range
    'event_days': [7, 3, 1, 0],    # days before a scheduled event that raise an alert
    'alerts_enabled': True,
}


def _path() -> Path:
    return DATA_DIR / 'settings.json'


def _clean(raw: dict) -> dict:
    """Only the valid fields of ``raw``; anything missing or out of range is simply left out."""
    out = {}
    if raw.get('alert_dial') in ('strict', 'balanced', 'active'):
        out['alert_dial'] = raw['alert_dial']
    for k in ('os_notify', 'alerts_enabled'):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    v = raw.get('move_threshold_pct')
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1.0 <= v <= 30.0:
        out['move_threshold_pct'] = float(v)
    days = raw.get('event_days')
    if isinstance(days, list) and days and all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 30 for d in days):
        out['event_days'] = sorted(set(days), reverse=True)
    return out


def load(path: Path | None = None) -> dict:
    try:
        raw = json.loads(Path(path or _path()).read_text())
    except (OSError, ValueError):
        return dict(DEFAULTS)
    return {**DEFAULTS, **_clean(raw if isinstance(raw, dict) else {})}


def save(patch: dict, path: Path | None = None) -> dict:
    """Merge the valid parts of ``patch`` into the stored settings; invalid values keep the previous setting."""
    p = Path(path or _path())
    merged = {**load(p), **_clean(patch if isinstance(patch, dict) else {})}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(merged, indent=1))
    return merged
