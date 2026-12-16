"""Dynamic Indian business calendar: multi-year Diwali/Holi windows and payment dates."""

from __future__ import annotations

from datetime import date, timedelta
import pandas as pd

# Multi-year Indian festival & Holi windows (covers 2024–2030 cleanly)
FESTIVE_WINDOWS: list[tuple[str, str]] = [
    ("2024-10-15", "2024-11-05"),
    ("2025-10-01", "2025-11-05"),
    ("2026-10-15", "2026-11-12"),
    ("2027-10-05", "2027-11-02"),
    ("2028-10-01", "2028-10-25"),
    ("2029-10-18", "2029-11-10"),
    ("2030-10-10", "2030-11-01"),
]

HOLI_WINDOWS: list[tuple[str, str]] = [
    ("2024-03-24", "2024-03-26"),
    ("2025-03-12", "2025-03-14"),
    ("2026-03-02", "2026-03-04"),
    ("2027-03-21", "2027-03-23"),
    ("2028-03-10", "2028-03-12"),
    ("2029-02-28", "2029-03-02"),
    ("2030-03-19", "2030-03-21"),
]

STATUTORY_DOMS: list[int] = [1, 5, 10, 15, 20, 28]


def get_indian_holidays_df(start_date: date, end_date: date) -> pd.DataFrame:
    """Return Prophet-formatted holiday DataFrame clipped to [start_date, end_date]."""
    rows: list[dict[str, object]] = []
    for name, windows in [("festive", FESTIVE_WINDOWS), ("holi", HOLI_WINDOWS)]:
        for s_str, e_str in windows:
            s_dt = date.fromisoformat(s_str)
            e_dt = date.fromisoformat(e_str)
            cur = max(s_dt, start_date)
            lim = min(e_dt, end_date)
            while cur <= lim:
                rows.append({"holiday": name, "ds": pd.Timestamp(cur)})
                cur += timedelta(days=1)
    if not rows:
        return pd.DataFrame(columns=["holiday", "ds"])
    return pd.DataFrame(rows)


def select_active_dom_regressors(dates: pd.DatetimeIndex, min_occurrences: int = 3) -> list[int]:
    """Only include statutory day-of-month regressors with enough observations to avoid singular fits."""
    active: list[int] = []
    dom_series = dates.day
    for d in STATUTORY_DOMS:
        count = int((dom_series == d).sum())
        if count >= min_occurrences and count < len(dates):
            active.append(d)
    return active


def build_dom_regressor_frame(dates: pd.DatetimeIndex, active_doms: list[int]) -> pd.DataFrame:
    """Create binary regressor columns d1, d5, ... for Prophet."""
    data = {f"d{d}": (dates.day == d).astype(float) for d in active_doms}
    return pd.DataFrame(data)
