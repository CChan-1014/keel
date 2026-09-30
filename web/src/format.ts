export function px(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function compactUsd(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const units: [number, string][] = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
  ];
  for (const [cut, suffix] of units) {
    if (abs >= cut) return `${sign}$${(abs / cut).toFixed(2)}${suffix}`;
  }
  return px(value);
}

export function pct(value: number | null | undefined, digits = 1): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(digits)}%`;
}

export function num(value: number | null | undefined, digits = 0): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function prettyDay(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return iso;
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function ago(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(0, (Date.now() - then) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  const days = Math.floor(seconds / 86400);
  if (days < 14) return `${days}d ago`;
  return prettyDay(iso);
}

export function sessionLabel(session: string): string {
  switch (session) {
    case "REG_MKT":
      return "Regular session";
    case "PRE_MKT":
      return "Premarket";
    case "POST_MKT":
      return "After hours";
    default:
      return "Last print";
  }
}

export function analogue(paths: number[][], shock: number) {
  if (!paths.length) return null;
  const band = Math.max(0.03, Math.abs(shock) * 0.25);
  let subset = paths.filter(([btc]) => Math.abs(btc - shock) <= band);
  let tight = true;
  if (subset.length < 12) {
    tight = false;
    subset = [...paths].sort((a, b) => Math.abs(a[0] - shock) - Math.abs(b[0] - shock)).slice(0, 24);
  }
  const returns = subset.map((row) => row[1]).sort((a, b) => a - b);
  const q = (p: number) => {
    if (returns.length === 1) return returns[0];
    const idx = p * (returns.length - 1);
    const lo = Math.floor(idx);
    const hi = Math.ceil(idx);
    const w = idx - lo;
    return returns[lo] * (1 - w) + returns[hi] * w;
  };
  return { n: returns.length, tight, p10: q(0.1), med: q(0.5), p90: q(0.9) };
}

export function betaPrice(mark: number, beta: number, shock: number): number | null {
  // Backend beta is estimated on arithmetic returns, not log returns.
  const price = mark * (1 + beta * shock);
  if (![mark, beta, shock, price].every(Number.isFinite) || mark <= 0 || shock <= -1 || price <= 0) return null;
  return price;
}

export function cls(value: number | null | undefined): string {
  if (value == null || value === 0) return "flat";
  return value > 0 ? "up" : "down";
}
