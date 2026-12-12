from __future__ import annotations

import pytest

from bot.main import select_pending_dates


def test_select_pending_dates_initial_run_only_latest() -> None:
    dates = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    assert select_pending_dates(dates, last_processed_date=None) == ["2026-12-11"]


def test_select_pending_dates_catches_up_missed_days() -> None:
    dates = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    assert select_pending_dates(dates, last_processed_date="2026-12-08") == [
        "2026-12-09",
        "2026-12-10",
        "2026-12-11",
    ]


def test_select_pending_dates_duplicate_and_force() -> None:
    dates = ["2026-12-09", "2026-12-10", "2026-12-11"]
    assert select_pending_dates(dates, last_processed_date="2026-12-11") == ["2026-12-11"]
    assert select_pending_dates(dates, last_processed_date="2026-12-09", force=True) == [
        "2026-12-11"
    ]


def test_select_pending_dates_empty_raises() -> None:
    with pytest.raises(ValueError):
        select_pending_dates([], last_processed_date=None)
