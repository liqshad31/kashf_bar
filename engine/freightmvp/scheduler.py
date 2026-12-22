"""بخش ۴-۱: زمان‌بندی بازدید بر اساس نرخ تغییر (فرایند پواسون) و برآوردگر Cho & Garcia-Molina."""
import math


def lambda_hat(n_visits: int, n_changes: int, mean_interval_h: float) -> float:
    """λ̂ = −ln((n − X + 0.5) / (n + 0.5)) / I   (تغییر در ساعت)"""
    if n_visits <= 0 or mean_interval_h <= 0:
        return 0.0
    x = min(n_changes, n_visits)
    return -math.log((n_visits - x + 0.5) / (n_visits + 0.5)) / mean_interval_h


def ewma(prev, new, a=0.3):
    return new if prev is None else a * new + (1 - a) * prev


def revisit_interval_h(lam: float, p=0.05, dt_min_min=1, dt_max_h=24) -> float:
    """dt = clamp(−ln(1−p)/λ̂, dt_min, dt_max)"""
    lo, hi = dt_min_min / 60.0, float(dt_max_h)
    if lam <= 0:
        return hi
    return max(lo, min(hi, -math.log(1 - p) / lam))


def priority(importance: float, lam: float, dt_h: float) -> float:
    """priority = importance × (1 − exp(−λ̂·dt))"""
    return importance * (1 - math.exp(-lam * dt_h))


def p_change(lam: float, dt_h: float) -> float:
    return 1 - math.exp(-lam * dt_h)
