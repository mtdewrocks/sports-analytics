"""Behind-the-scenes tracking for NBA Projections flags -- nothing here is
shown on the site yet.

Two experiments, logged every run and graded once games are final:

1. RULE VERSIONS. The live rule ("centered": chances read the projection as
   the typical result, Nov 13 2026) is logged as usual; the previous rule
   ("old": chances read it as the average, which leaned hard to unders) is
   re-run on the same lines and logged to a shadow file. Same games, same
   prices, same results -> a fair before/after.

2. STAR TIERS. Every live flag gets a 3/4/5-star rating from independent
   signals, plus the raw signals themselves so the rating can be redesigned
   later without waiting for new data:
     ev        expected return after the shrink + book blend
     hist_rate share of his last 10 games on the flagged side of this line
     books     books dealing this exact line (one stale outlier vs consensus)
     clean     no injury tag on the player
   (Every flag already passed the minutes check, so it isn't a signal here.)

   points: EV 8-12% = 1, 12%+ = 2; history 60%+ = 1; 3+ books = 1; clean = 1
   stars:  0-1 -> 3, 2-3 -> 4, 4-5 -> 5

Backtest that motivated it (Nov 10-12, centered rule, 356 flags): EV 5-8%
returned +0.3% (89 flags), 8-12% +15.9% (135), 12-20% +13.1% (102), 20%+
+23.4% (30). The report below grades stars, EV bands and sides per version.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

try:
    import nba_projection_edges as E      # run as a script from backend/app
except ImportError:
    from app import nba_projection_edges as E
_E = E

HIST_GAMES = 10
EV_BANDS = [0.05, 0.08, 0.12, 0.20, 10.0]
EV_LABELS = ["5-8%", "8-12%", "12-20%", "20%+"]
# long shots are where a model is most likely overconfident -- watch them
PRICE_BANDS = [-10000, -121, -100, 150, 10000]
PRICE_LABELS = ["-121 or shorter", "-120 to -100", "+101 to +150", "+151 and up"]


def recent_values(history: pd.DataFrame, n: int = HIST_GAMES) -> Dict[tuple, list]:
    """(match_key, market) -> the player's last n results, oldest first."""
    h = history.copy()
    if "Played" in h.columns:
        h = h[pd.to_numeric(h["Played"], errors="coerce") == 1]
    h["GAME DATE"] = pd.to_datetime(h["GAME DATE"])
    h = h.sort_values("GAME DATE").groupby("PLAYER").tail(n)
    out: Dict[tuple, list] = {}
    for p, g in h.groupby("PLAYER"):
        k = E.match_key(p)
        for m, parts in E.MARKETS.items():
            if all(c in g.columns for c in parts):
                out[(k, m)] = g[list(parts)].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1).tolist()
    return out


def hist_rate(vals: Optional[list], line: float, side: str) -> Optional[float]:
    if not vals:
        return None
    v = np.asarray(vals, float)
    hit = (v > line) if side == "over" else (v < line)
    return float(hit.mean())


def stars(ev: float, hrate: Optional[float], books: Optional[int], status: Optional[str]) -> int:
    pts = (2 if ev >= 0.12 else 1 if ev >= 0.08 else 0)
    pts += 1 if (hrate is not None and hrate >= 0.6) else 0
    pts += 1 if (books or 0) >= 3 else 0
    pts += 1 if not status or str(status) in ("nan", "None", "Probable") else 0
    return 5 if pts >= 4 else 4 if pts >= 2 else 3


# "Best picks" (Dec 2 2026), tracked quietly -- not shown yet. The signals
# that held up in BOTH halves of Nov 13 - Dec 1 (925 graded picks): overs beat
# unders, rebound overs lose, and the model's biggest disagreements with the
# line are mostly the model being wrong. Overs (not rebounds) with the
# projection 10-30% from the line and expected return under 20% went 112-90,
# +12.3% (+8.4% / +16.3% by half), about 2.4 picks a game vs 11 today.
# Picked on the same data that scores it, so judge it on new games (Shawn:
# re-check around Dec 14).
BEST_GAP = (0.10, 0.30)
BEST_MAX_EV = 0.20
BEST_SKIP_MARKETS = {"rebounds"}
# Low-history warning (tracked, Dec 2 2026): an over he's cleared in 2 or
# fewer of his last 10, or a projection 1.5x+ his last-10 average (Anfernee
# Simons 2.5 assists: 1.2 a game, 3+ twice all season). So far these overs
# haven't lost (0-2/10: 9-10, +23%), so it's a flag, not a filter.
LOW_HIST_RATE = 0.2
LOW_HIST_RATIO = 1.5


def pick_signals(side: str, market: str, line: float, projection: float, ev: float,
                 hrate: Optional[float], vals: Optional[list]) -> dict:
    gap = abs(projection - line) / max(line, 0.5)
    avg = float(np.mean(vals)) if vals else None
    best = (side == "over" and market not in BEST_SKIP_MARKETS
            and BEST_GAP[0] <= gap <= BEST_GAP[1] and ev < BEST_MAX_EV)
    low = side == "over" and ((hrate is not None and hrate <= LOW_HIST_RATE)
                              or (avg is not None and projection >= LOW_HIST_RATIO * max(avg, 0.3)))
    return {"gap": round(gap, 3), "l10_avg": None if avg is None else round(avg, 2),
            "best": bool(best), "low_history": bool(low)}


def flag_rows(rule: str, today_rows: pd.DataFrame, lines: dict, calibration: dict, alt_for, hist: dict,
              center: bool, edges=None) -> List[dict]:
    """Every flag one rule makes on tonight's lines, with tier signals.
    `edges` is the caller's nba_projection_edges module (the rule switch must
    flip the same module object the caller uses)."""
    E = edges or _E
    was = E.CENTER_ON_TYPICAL
    E.CENTER_ON_TYPICAL = center
    try:
        out = []
        for r in today_rows.to_dict("records"):
            for m, e in E.edges_for(r["PLAYER"], r, lines, calibration, alt_for(r)).items():
                if not e["side"] or e["price"] is None:
                    continue
                vals = hist.get((E.match_key(r["PLAYER"]), m))
                hr = hist_rate(vals, e["line"], e["side"])
                out.append({
                    "rule": rule, "tracking": m in E.TRACK_ONLY, "PLAYER": r["PLAYER"], "TEAM": r["TEAM"], "GAME DATE": r["GAME DATE"],
                    "start_utc": r.get("start_utc"), "market": m, "side": e["side"], "line": e["line"],
                    "price": e["price"], "book": e["book"], "projection": e["projection"], "diff": e["diff"], "ev": e["ev"],
                    "prob": e["prob_over"] if e["side"] == "over" else e["prob_under"],
                    "hist_rate": hr, "books": e.get("books"), "status": r.get("status"),
                    "stars": stars(e["ev"], hr, e.get("books"), r.get("status")),
                    "minutes": r.get("default_min"), "logged_at": r.get("logged_at"),
                    **pick_signals(e["side"], m, e["line"], e["projection"], e["ev"], hr, vals),
                })
        return out
    finally:
        E.CENTER_ON_TYPICAL = was


# "rate" shadow rule (Nov 28 2026): pull the lowest- and highest-rate scorers'
# projections halfway toward their own per-minute rate (last 10 games) x
# tonight's minutes. Backtest Nov 10-27: more accurate (points miss 4.93 ->
# 4.87; low scorers +0.8 -> 0.0, top -1.1 -> -0.6) but it would have dropped
# picks that went +12% -- luck or a real edge? Logged quietly to find out.
RATE_STATS = {"PTS": (0.377, 0.571), "REB": (0.127, 0.244), "AST": (0.068, 0.157)}  # per-minute: bottom 30% / top 20%
RATE_PULL = 0.5
RATE_GAMES = 10


def rate_adjusted(rows: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Tonight's projections with the "rate" pull applied (shadow only)."""
    h = history.copy()
    if "Played" in h.columns:
        h = h[pd.to_numeric(h["Played"], errors="coerce") == 1]
    h = h[pd.to_numeric(h["MIN"], errors="coerce") > 0]
    h["GAME DATE"] = pd.to_datetime(h["GAME DATE"])
    last = h.sort_values("GAME DATE").groupby("PLAYER").tail(RATE_GAMES)
    tot = last.groupby("PLAYER")[["MIN"] + [s for s in RATE_STATS if s in last.columns]].sum()
    out = rows.copy()
    mins = pd.to_numeric(out.get("default_min"), errors="coerce")
    for s_, (lo, hi) in RATE_STATS.items():
        if s_ not in tot.columns or s_ not in out.columns:
            continue
        rate = out["PLAYER"].map(tot[s_] / tot["MIN"].replace(0, np.nan))
        naive = rate * mins
        pull = ((rate < lo) | (rate >= hi)) & naive.notna()
        out.loc[pull, s_] = out.loc[pull, s_] + RATE_PULL * (naive[pull] - out.loc[pull, s_])
    return out


def _profit(price: float) -> float:
    return price / 100.0 if price > 0 else 100.0 / abs(price)


def grade(plays: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Each logged flag with its result; ungraded (not final / didn't play) dropped."""
    if plays is None or plays.empty:
        return pd.DataFrame()
    h = history.copy()
    if "Played" in h.columns:
        h = h[pd.to_numeric(h["Played"], errors="coerce") == 1]
    h["_d"] = pd.to_datetime(h["GAME DATE"]).dt.normalize()
    h["_k"] = h["PLAYER"].map(E.match_key)
    act = h.drop_duplicates(["_k", "_d"]).set_index(["_k", "_d"])
    rows = []
    for r in plays.to_dict("records"):
        key = (E.match_key(r["PLAYER"]), pd.Timestamp(r["GAME DATE"]).normalize())
        if key not in act.index:
            continue
        a = act.loc[key]
        v = float(sum(float(a[c]) for c in E.MARKETS[r["market"]]))
        if v == r["line"]:
            u, res = 0.0, "push"
        else:
            won = (v > r["line"]) == (r["side"] == "over")
            u, res = (_profit(r["price"]), "win") if won else (-1.0, "loss")
        rows.append({**r, "result": v, "outcome": res, "units": u})
    return pd.DataFrame(rows)


def _summ(g: pd.DataFrame) -> dict:
    dec = g[g["outcome"] != "push"]
    return {"plays": int(len(g)), "wins": int((g["outcome"] == "win").sum()),
            "losses": int((g["outcome"] == "loss").sum()),
            "win_pct": round(100 * float((dec["outcome"] == "win").mean()), 1) if len(dec) else None,
            "units": round(float(g["units"].sum()), 2), "roi_pct": round(100 * float(g["units"].mean()), 1)}


def report(graded: pd.DataFrame) -> dict:
    """Per rule: overall, by side, by stars, by EV band, by night."""
    out = {}
    if graded is None or graded.empty:
        return out
    g = graded.copy()
    g["ev_band"] = pd.cut(g["ev"], EV_BANDS, labels=EV_LABELS, right=False).astype(str)
    g["night"] = pd.to_datetime(g["GAME DATE"]).dt.date.astype(str)
    g["price_band"] = pd.cut(g["price"], PRICE_BANDS, labels=PRICE_LABELS).astype(str)
    trk = g["market"].isin(E.TRACK_ONLY)          # also catches rows logged before the flag existed
    new_rule = g["tracking"].fillna(False).astype(bool) if "tracking" in g.columns else pd.Series(False, index=g.index)
    for (rule, mk), x in g[trk & new_rule].groupby(["rule", "market"]):     # fresh start: new-rule picks only
        out.setdefault("tracking_only", {})[f"{rule} {mk}"] = {"overall": _summ(x),
                                                               "by_side": {k: _summ(y) for k, y in x.groupby("side")}}
    g = g[~trk]
    for rule, rg in g.groupby("rule"):
        rep = {"overall": _summ(rg)}
        for col in ("side", "ev_band", "price_band", "night") + (("stars",) if "stars" in rg.columns else ()):
            rep[f"by_{col}"] = {str(k): _summ(x) for k, x in rg.groupby(col) if len(x)}
        for col in ("best", "low_history"):              # tracked from Dec 3 2026; older rows have no value
            if col in rg.columns and rg[col].notna().any():
                x = rg[rg[col].notna()]
                rep[f"by_{col}"] = {str(bool(k)): _summ(y) for k, y in x.groupby(x[col].astype(bool))}
        out[rule] = rep
    return out


def run_keys(slate: pd.DataFrame) -> set:
    """(game date, team) pairs a run projected."""
    return set(zip(pd.to_datetime(slate["GAME DATE"]).dt.normalize(), slate["TEAM"]))


def drop_rerun(old: pd.DataFrame, ran: set) -> pd.DataFrame:
    """Old rows minus the games this run re-projected; everything else --
    other days, and today's games already under way -- is kept."""
    if old.empty or not ran:
        return old
    k = list(zip(pd.to_datetime(old["GAME DATE"]).dt.normalize(), old["TEAM"]))
    return old[[x not in ran for x in k]]


def update_log(path, new_rows: Iterable[dict], ran: set) -> pd.DataFrame:
    """Replace the games this run projected (`ran`, from run_keys), keep the
    rest -- an evening run must not wipe the early games' picks."""
    new = pd.DataFrame(list(new_rows))
    if path.exists():
        new = pd.concat([drop_rerun(pd.read_parquet(path), ran), new], ignore_index=True)
    if not new.empty:
        new.to_parquet(path, index=False)
    return new
