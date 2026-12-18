from __future__ import annotations

import math
from typing import Sequence


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 8:
        return 0.0
    x = xs[-n:]
    y = ys[-n:]
    mx = sum(x) / n
    my = sum(y) / n
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    dx = math.sqrt(sum((a - mx) ** 2 for a in x))
    dy = math.sqrt(sum((b - my) ** 2 for b in y))
    if dx < 1e-12 or dy < 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / (dx * dy)))


def correlation_matrix(symbols: list[str], returns_by_sym: dict[str, list[float]], window: int = 60) -> dict:
    """Compute a live rolling N×N Pearson return correlation matrix."""
    matrix: list[list[float]] = []
    for s1 in symbols:
        r1 = returns_by_sym.get(s1, [])[-window:]
        row = []
        for s2 in symbols:
            if s1 == s2:
                row.append(1.0)
            else:
                r2 = returns_by_sym.get(s2, [])[-window:]
                row.append(round(_pearson(r1, r2), 2))
        matrix.append(row)
    return {"symbols": symbols, "matrix": matrix}


def stylized_facts(returns: Sequence[float], mid_returns: Sequence[float] | None = None) -> dict:
    """Empirical finance validation scorecard (real markets vs Gaussian noise).

    Reports both trade-price lag-1 ACF (includes Roll bid-ask bounce) and
    mid-price lag-1 ACF (isolates true serial correlation), plus Roll's (1984)
    implied effective spread estimator in bps.
    """
    n = len(returns)
    if n < 24:
        return {
            "n": n,
            "skew": 0.0,
            "excess_kurtosis": 0.0,
            "vol_clustering_acf1": 0.0,
            "return_acf1": 0.0,
            "mid_return_acf1": 0.0,
            "roll_spread_bps": 0.0,
            "jarque_bera": 0.0,
            "fat_tails_pass": False,
            "vol_cluster_pass": False,
        }
    mean = sum(returns) / n
    diffs = [r - mean for r in returns]
    var = sum(d * d for d in diffs) / n
    if var < 1e-12:
        return {
            "n": n, "skew": 0.0, "excess_kurtosis": 0.0, "vol_clustering_acf1": 0.0,
            "return_acf1": 0.0, "mid_return_acf1": 0.0, "roll_spread_bps": 0.0,
            "jarque_bera": 0.0, "fat_tails_pass": False, "vol_cluster_pass": False,
        }
    std = math.sqrt(var)
    skew = (sum((d / std) ** 3 for d in diffs) / n)
    kurt = (sum((d / std) ** 4 for d in diffs) / n) - 3.0
    jb = (n / 6.0) * (skew * skew + (kurt * kurt) / 4.0)

    # Trade-price lag-1 ACF (Roll bounce) vs mid-price lag-1 ACF (clean signal) vs |r| ACF1 (vol clustering).
    ret_acf = _pearson(returns[:-1], returns[1:])
    mid_acf = _pearson(mid_returns[:-1], mid_returns[1:]) if (mid_returns and len(mid_returns) >= 24) else ret_acf
    abs_r = [abs(r) for r in returns]
    vol_acf = _pearson(abs_r[:-1], abs_r[1:])

    # Roll (1984) implied effective spread: 2 * sqrt(-Cov(r_t, r_{t-1})) when Cov < 0.
    cov1 = sum(diffs[i] * diffs[i + 1] for i in range(n - 1)) / max(1, n - 1)
    roll_bps = 2.0 * math.sqrt(max(0.0, -cov1)) * 10000.0

    return {
        "n": n,
        "skew": round(skew, 2),
        "excess_kurtosis": round(kurt, 2),
        "vol_clustering_acf1": round(vol_acf, 3),
        "return_acf1": round(ret_acf, 3),
        "mid_return_acf1": round(mid_acf, 3),
        "roll_spread_bps": round(roll_bps, 1),
        "jarque_bera": round(jb, 1),
        "fat_tails_pass": kurt > 1.0,
        "vol_cluster_pass": vol_acf > 0.08,
    }
