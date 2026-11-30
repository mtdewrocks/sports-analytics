"""Did tonight's projections log every team that has tipped (or is about to)?

The projection and pick logs are what everything gets graded on. Runs that
fail or come late used to leave whole games out silently (Nov 28 2026: the
4 PM ORL-WAS game never logged). This compares today's teams in
nba_projection_log.parquet with the schedule's teams whose games tip within
LOOKAHEAD_MIN, prints any missing, and with --strict exits 1 so the run goes
red.

    python backend/app/check_nba_coverage.py [--strict]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

D = Path(__file__).resolve().parent.parent / "data" / "nba"
LOOKAHEAD_MIN = 90


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="exit 1 when any team is missing")
    ap.add_argument("--now", help="pretend it's this UTC time (testing)")
    a = ap.parse_args()
    now = pd.Timestamp(a.now, tz="UTC") if a.now else pd.Timestamp.now(tz="UTC")
    cutoff = now + pd.Timedelta(f"{LOOKAHEAD_MIN}min")
    today = now.tz_convert("America/New_York").date()
    try:
        sc = pd.read_parquet(D / "nba_schedule.parquet")
    except Exception as e:                            # noqa: BLE001
        print(f"::warning::coverage check: no schedule ({e})")
        return 0
    sc = sc[pd.to_datetime(sc["date"]).dt.date == today]
    if "state" in sc.columns:
        sc = sc[~sc["state"].astype(str).str.lower().isin({"postponed", "canceled", "cancelled"})]
    tip = pd.to_datetime(sc["start_utc"], utc=True, errors="coerce")
    due = sc[(tip <= cutoff).to_numpy()]
    expected = set(due["home"]) | set(due["away"])
    if not expected:
        print(f"coverage: no games tipping before {cutoff.strftime('%H:%M')} UTC today")
        return 0
    try:
        lg = pd.read_parquet(D / "nba_projection_log.parquet")
        logged = set(lg.loc[pd.to_datetime(lg["GAME DATE"]).dt.date == today, "TEAM"])
    except Exception:                                 # noqa: BLE001
        logged = set()
    missing = sorted(expected - logged)
    print(f"coverage {today}: {len(expected) - len(missing)}/{len(expected)} teams logged for games tipped or due")
    if missing:
        games = [f"{r.away}@{r.home} ({pd.Timestamp(r.start_utc).tz_convert('America/Chicago').strftime('%I:%M %p')} CT)"
                 for r in due.itertuples() if r.home in missing or r.away in missing]
        msg = f"projection log is missing {', '.join(missing)}: {'; '.join(games)}"
        print(f"::{'error' if a.strict else 'warning'}::{msg}")
        return 1 if a.strict else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
