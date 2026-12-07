"""Log and grade the Ladder Builder's picks (NBA and NFL), so we can see how
the ladders actually do. Run by .github/workflows/log_ladders.yml a few
times a day; nothing here is shown on the site.

Each run:
  1. Asks the same functions the Props page uses (get_ladder) for the
     current top ladders -- best price at any book and FanDuel only -- and
     logs every ladder whose legs haven't started, one row per leg.
  2. Grades what's logged against final stats and writes
     {sport}_ladder_record.json.

Every run also logs one "summary" row per variant (legs_passed,
ladders_found, ladders_logged, error) even with 0 ladders, so an empty
night can be explained. Leg rows carry cushion / cushion_pct / l10_rate
(NBA, Dec 1 2026 rules) so results can be graded by them.

What counts as "the" ladder: for each day (NBA) or week (NFL), variant and
rank, the LAST version logged before its first leg started -- what the page
showed going into the games. A leg that pushes drops out of the ladder (the
book's rule); a ladder wins only if every remaining leg wins. Units: 1 risked
per ladder at the logged combined price.

    python backend/app/log_ladders.py                 # both sports
    python backend/app/log_ladders.py --sport nba     # run by update_nba.yml after it publishes
"""
from __future__ import annotations

import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                 # so `app.` imports resolve when run as a script

from app import nba_projection_edges as NE           # noqa: E402
from app import nfl_projection_edges as FE           # noqa: E402

DATA = HERE.parent / "data"
VARIANTS = (("any", False), ("fanduel", True))
NFL_STATS = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{y}.parquet"
NFL_COLS = {"receptions": ["receptions"], "reception_yds": ["receiving_yards"], "rush_attempts": ["carries"],
            "rush_yds": ["rushing_yards"], "rush_reception_yds": ["rushing_yards", "receiving_yards"],
            "pass_yds": ["passing_yards"], "pass_attempts": ["attempts"], "pass_completions": ["completions"],
            "pass_tds": ["passing_tds"]}


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def snapshot(sport: str) -> pd.DataFrame:
    """Current ladders, one row per leg (row_type "leg"), only ladders
    entirely pregame -- plus one "summary" row per variant every run, even
    with 0 ladders, so empty nights can be explained (legs_passed,
    ladders_found, error)."""
    if sport == "nba":
        from app.data import nba_projections as D
    else:
        from app.data import nfl_projections as D
    rows, stamp = [], datetime.now(timezone.utc).isoformat(timespec="seconds")
    fn = getattr(D.get_ladder, "__wrapped__", D.get_ladder)     # skip the 5-minute cache
    rules = None
    if sport == "nba":
        from app import nba_ladder as _LD
        rules = getattr(_LD, "RULES_VERSION", None)
    for variant, only in VARIANTS:
        summary = {"row_type": "summary", "sport": sport, "variant": variant, "logged_at": stamp,
                   "legs_passed": 0, "ladders_found": 0, "ladders_logged": 0, "error": None}
        try:
            r = fn("fanduel", only)
        except Exception as e:                        # noqa: BLE001 -- log the failure, try the other variant
            summary["error"] = f"{type(e).__name__}: {e}"[:300]
            rows.append(summary)
            continue
        key = r.get("date") if sport == "nba" else f"{r.get('season')}-W{r.get('week')}"
        summary.update(slate=str(key), legs_passed=len(r.get("legs", [])), ladders_found=len(r.get("ladders", [])))
        for rank, lad in enumerate(r.get("ladders", []), 1):
            starts = pd.to_datetime([l.get("start_utc") for l in lad["legs"]], utc=True, errors="coerce")
            if starts.isna().all() or (starts.min() <= _now()):
                continue
            lid = f"{sport}|{key}|{variant}|{rank}|{stamp}"
            summary["ladders_logged"] += 1
            for l in lad["legs"]:
                games = l.get("l10_games")
                rows.append({"row_type": "leg", "sport": sport, "slate": str(key), "variant": variant, "rank": rank,
                             "rules": rules, "ladder_same_game": lad.get("same_game"),
                             "ladder_id": lid, "ladder_price": lad["price"], "ladder_decimal": lad["decimal"],
                             "ladder_chance": lad.get("chance"), "ladder_min_cushion_pct": lad.get("min_cushion_pct"),
                             "player": l["player"], "team": l["team"], "game": l["game"], "start_utc": l.get("start_utc"),
                             "market": l["market"], "label": l["label"], "line": l["line"], "price": l["price"],
                             "book": l["book"], "chance": l.get("chance"), "projection": l.get("projection"),
                             "cushion": l.get("cushion"), "cushion_pct": l.get("cushion_pct"),
                             "l10_rate": l.get("l10_rate"), "l10_hits": l.get("l10_hits"), "l10_games": games,
                             "minutes": l.get("minutes"), "first_start": starts.min().isoformat(), "logged_at": stamp})
        rows.append(summary)
        print(f"{sport} {variant}: {summary['legs_passed']} legs, {summary['ladders_found']} ladders, "
              f"{summary['ladders_logged']} logged (pregame)")
    return pd.DataFrame(rows)


def append_log(path: Path, new: pd.DataFrame) -> pd.DataFrame:
    old = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    out = pd.concat([old, new], ignore_index=True) if len(new) else old
    if len(out):
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(path, index=False)
    return out


def legs_only(log: pd.DataFrame) -> pd.DataFrame:
    """Leg rows (logs written before Dec 1 2026 have no row_type: all legs)."""
    if log.empty or "row_type" not in log.columns:
        return log
    return log[log["row_type"].fillna("leg") == "leg"]


def shown(log: pd.DataFrame) -> pd.DataFrame:
    """The last version of each (slate, variant, rank) logged before its first leg."""
    log = legs_only(log)
    if log.empty:
        return log
    lad = log.drop_duplicates("ladder_id")
    lad = lad[pd.to_datetime(lad["logged_at"], utc=True) < pd.to_datetime(lad["first_start"], utc=True)]
    keep = lad.sort_values("logged_at").groupby(["slate", "variant", "rank"]).tail(1)["ladder_id"]
    return log[log["ladder_id"].isin(set(keep))]


def nba_results(log: pd.DataFrame) -> dict:
    """(player key, game date, market) -> result."""
    st = pd.read_parquet(io.BytesIO(_get("https://github.com/mtdewrocks/sports-analytics/releases/download/data-nba/nba_player_stats.parquet")))
    if "Played" in st.columns:
        st = st[pd.to_numeric(st["Played"], errors="coerce") == 1]
    st["_d"] = pd.to_datetime(st["GAME DATE"]).dt.date.astype(str)
    st["_k"] = st["PLAYER"].map(NE.match_key)
    out = {}
    for r in st.to_dict("records"):
        for m, parts in NE.MARKETS.items():
            if all(p in r for p in parts):
                out[(r["_k"], r["_d"], m)] = float(sum(float(r[p] or 0) for p in parts))
    return out


def nfl_results(log: pd.DataFrame) -> dict:
    seasons = {int(s.split("-")[0]) for s in log["slate"] if s and s[0].isdigit()}
    out = {}
    for y in seasons:
        try:
            ps = pd.read_parquet(io.BytesIO(_get(NFL_STATS.format(y=y))))
        except Exception as e:                        # noqa: BLE001
            print(f"NFL stats {y}: {e}")
            continue
        ps["_k"] = ps["player_display_name"].map(FE.match_key)
        for r in ps.to_dict("records"):
            for m, cols in NFL_COLS.items():
                if all(c in r for c in cols):
                    out[(r["_k"], f"{y}-W{int(r['week'])}", m)] = float(sum(float(r[c] or 0) for c in cols))
    return out


def _get(url: str) -> bytes:
    import urllib.request
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sports-analytics"}), timeout=120).read()


def grade(sport: str, log: pd.DataFrame) -> dict:
    s = shown(log)
    if s.empty:
        return {"sport": sport, "ladders": 0}
    key = NE.match_key if sport == "nba" else FE.match_key
    res = nba_results(s) if sport == "nba" else nfl_results(s)
    rows = []
    for lid, g in s.groupby("ladder_id"):
        outcomes, dec = [], 1.0
        for l in g.to_dict("records"):
            d = str(pd.Timestamp(l["start_utc"]).tz_convert("America/New_York").date()) if sport == "nba" else l["slate"]
            v = res.get((key(l["player"]), d, l["market"]))
            if v is None:
                outcomes.append(None)
                continue
            if v == l["line"]:
                outcomes.append("push")
                continue
            hit = v > l["line"]
            outcomes.append("win" if hit else "loss")
            if hit:
                dec *= NE.american_to_decimal(l["price"])
        if "loss" in outcomes:
            result, units = "loss", -1.0
        elif None in outcomes:
            continue                                   # not final yet
        else:
            result, units = "win", round(dec - 1, 3)
        r0 = g.iloc[0]
        rows.append({"slate": r0["slate"], "variant": r0["variant"], "rank": int(r0["rank"]), "price": int(r0["ladder_price"]),
                     "chance": pd.to_numeric(r0.get("ladder_chance"), errors="coerce"), "result": result, "units": units,
                     "legs_won": outcomes.count("win"), "legs": len(outcomes),
                     "rule": "cushion" if pd.notna(r0.get("ladder_min_cushion_pct", np.nan)) else "chance",
                     "rules": r0.get("rules") if isinstance(r0.get("rules"), str) else None,
                     "decimal": round(dec, 3) if result == "win" else float(r0["ladder_decimal"])})
    G = pd.DataFrame(rows)
    if G.empty:
        return {"sport": sport, "ladders": 0}

    def summ(x):
        return {"ladders": int(len(x)), "won": int((x["result"] == "win").sum()), "units": round(float(x["units"].sum()), 2),
                "roi_pct": round(100 * float(x["units"].mean()), 1),
                "expected_hit_pct": round(100 * float(x["chance"].mean()), 1) if x["chance"].notna().any() else None,
                "actual_hit_pct": round(100 * float((x["result"] == "win").mean()), 1),
                "legs_hit_pct": round(100 * float(x["legs_won"].sum() / max(1, x["legs"].sum())), 1)}
    return {"sport": sport, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "overall": summ(G), "by_variant": {k: summ(x) for k, x in G.groupby("variant")},
            "top_ladder": summ(G[G["rank"] == 1]),
            "by_rule": {k: summ(x) for k, x in G.groupby("rule")},      # "cushion" = the Dec 1 2026 NBA rules
            "by_leg_cushion": _by_leg(sport, s, res, key),
            "by_slate": {k: summ(x) for k, x in G.groupby("slate")},
            # the current method only (rules tag), all ladders and the day's top one
            "new_method": _new_method(G, summ),
            # Shawn's ladder challenge: the day's #1 ladder, rolled day to day
            "challenge": {v: challenge(G, v) for v in sorted(G["variant"].unique())},
            "ladders_list": G.sort_values("slate").to_dict("records")[-40:]}


def _by_leg(sport: str, s: pd.DataFrame, res: dict, key) -> dict:
    """Leg hit rate by cushion % and L10 band (NBA cushion-rule legs)."""
    if "cushion_pct" not in s.columns:
        return {}
    legs = s.drop_duplicates(["slate", "player", "market", "line"]).copy()
    legs = legs[pd.to_numeric(legs["cushion_pct"], errors="coerce").notna()]
    if legs.empty:
        return {}
    out = []
    for l in legs.to_dict("records"):
        d = str(pd.Timestamp(l["start_utc"]).tz_convert("America/New_York").date()) if sport == "nba" else l["slate"]
        v = res.get((key(l["player"]), d, l["market"]))
        if v is not None and v != l["line"]:
            out.append({"cushion_pct": float(l["cushion_pct"]), "l10_rate": float(l.get("l10_rate") or np.nan), "hit": v > l["line"]})
    if not out:
        return {}
    o = pd.DataFrame(out)
    o["cushion_band"] = pd.cut(o["cushion_pct"], [0, 0.3, 0.5, 1.0, 100], labels=["<30%", "30-50%", "50-100%", "100%+"]).astype(str)
    o["l10_band"] = pd.cut(o["l10_rate"], [0, 0.85, 0.95, 1.01], labels=["8/10", "9/10", "10/10"]).astype(str)
    f = lambda x: {"legs": int(len(x)), "hit_pct": round(100 * float(x["hit"].mean()), 1)}   # noqa: E731
    return {"cushion": {k: f(x) for k, x in o.groupby("cushion_band")}, "l10": {k: f(x) for k, x in o.groupby("l10_band")}}


CHALLENGE_DAYS = 10
CHALLENGE_START = 100.0          # dollars on day 1


def _current_rules(G: pd.DataFrame):
    r = G["rules"].dropna() if "rules" in G.columns else pd.Series(dtype=object)
    return r.max() if len(r) else None


def _new_method(G: pd.DataFrame, summ) -> dict:
    v = _current_rules(G)
    if v is None:
        return {}
    x = G[G["rules"] == v]
    return {"rules": v, "since": x["slate"].min(), "all": summ(x), "top_ladder": summ(x[x["rank"] == 1])}


def challenge(G: pd.DataFrame, variant: str) -> dict:
    """Shawn's ladder challenge on the day's #1 ladder (current rules only):
    $100 on day 1; after each win the next day's bet is DOUBLE the last one,
    and anything a ladder pays beyond that (prices above +100) is set aside.
    A loss ends the run -- the day's bet is lost, the set-aside money is kept
    -- and the next day starts over at $100. Days without a ladder don't
    count. Ten wins in a row completes the challenge (that run then restarts)."""
    v = _current_rules(G)
    x = G[(G["variant"] == variant) & (G["rank"] == 1)]
    if v is not None:
        x = x[x["rules"] == v]
    x = x.sort_values("slate")
    streak, best, done, stake, banked, net, days = 0, 0, 0, CHALLENGE_START, 0.0, 0.0, []
    for r in x.itertuples():
        bet = stake
        if r.result == "win":
            streak += 1
            payout = bet * float(r.decimal)
            nxt = 2 * bet
            banked += max(0.0, payout - nxt)              # paid more than double: keep the extra
            stake = nxt
            if streak == CHALLENGE_DAYS:
                done += 1
                net += payout + banked - CHALLENGE_START  # cash out the whole run
                streak, stake, banked = 0, CHALLENGE_START, 0.0
        else:
            net += banked - CHALLENGE_START               # run over: lost the $100 we started with, kept the extra
            streak, stake, banked = 0, CHALLENGE_START, 0.0
        best = max(best, streak if r.result == "win" else best)
        days.append({"slate": r.slate, "price": int(r.price), "result": r.result, "bet": round(bet, 2),
                     "streak": streak, "next_bet": round(stake, 2), "set_aside": round(banked, 2)})
    return {"rules": v, "days": days, "current_day": streak + 1, "current_streak": streak, "best_streak": best,
            "completed": done, "target": CHALLENGE_DAYS, "next_bet": round(stake, 2), "set_aside_now": round(banked, 2),
            "net_finished_runs": round(net, 2),
            "record": f"{sum(d['result'] == 'win' for d in days)}-{sum(d['result'] == 'loss' for d in days)}"}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sport", choices=("nba", "nfl"), action="append")
    sports = ap.parse_args().sport or ["nba", "nfl"]
    for sport in sports:
        path = DATA / sport / f"{sport}_ladder_log.parquet"
        try:
            snap = snapshot(sport)
        except Exception as e:                         # noqa: BLE001 -- one sport failing mustn't stop the other
            print(f"{sport}: snapshot failed: {e}")
            snap = pd.DataFrame()
        log = append_log(path, snap)
        lg = legs_only(log)
        print(f"{sport}: log has {lg['ladder_id'].nunique() if len(lg) else 0} ladders")
        try:
            rec = grade(sport, log)
        except Exception as e:                         # noqa: BLE001
            print(f"{sport}: grading failed: {e}")
            continue
        (DATA / sport / f"{sport}_ladder_record.json").write_text(json.dumps(rec, indent=1, default=str))
        print(f"{sport}: record {rec.get('overall')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
