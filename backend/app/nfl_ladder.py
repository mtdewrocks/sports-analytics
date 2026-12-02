"""NFL ladder builder: alt-line Overs our projections like, combined into
3-4 leg parlays paying +100 or better -- the NFL side of the ladder
challenge (same rules as the NBA builder, app/nba_ladder.py).

Every leg is a real posted Over (main line or a book's alternate ladder) at
the book's own price. Our chance uses the same number the projections page
prices with: the projection blended toward the main betting line by each
stat's market weight, read off our outcome range at the alt rung. Checked on
2026 weeks 3-9 at closing lines (~7,400 player-rungs): predicted 65% ->
actual 67%, 75% -> 76%, 85% -> 85%, 93% -> 91%.

Books post most alternate ladders late in the week, so early in the week
there may be few or no legs.

A leg qualifies when our chance is LEG_MIN_CHANCE-LEG_MAX_CHANCE and beats
the price's implied chance by LEG_MIN_EDGE (but not by more than
SUSPECT_EDGE -- usually news), the player isn't ruled out, and rushing
markets are for running backs only (as on the projections page).
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd

try:
    from app import nfl_projection_edges as E
    from app import nfl_projection_model as MM
    from app.nba_ladder import BOOK_LABEL, REAL_BOOKS_EXCLUDE, chance_ladders as ladders  # noqa: F401  (shared combiner)
except ImportError:                                   # pragma: no cover
    import nfl_projection_edges as E
    import nfl_projection_model as MM
    from nba_ladder import BOOK_LABEL, REAL_BOOKS_EXCLUDE, chance_ladders as ladders  # noqa: F401

LEG_MIN_CHANCE = 0.62
LEG_MAX_CHANCE = 0.93          # the top bucket ran ~2 points hot
LEG_MIN_EDGE = 0.03
SUSPECT_EDGE = 0.25
RULED_OUT = {"Out", "Doubtful", "IR", "Injured Reserve", "Suspended"}


def _implied(price: float) -> float:
    d = E.american_to_decimal(price)
    return 1 / d if d else np.nan


def overs(props: pd.DataFrame) -> pd.DataFrame:
    if props is None or props.empty:
        return pd.DataFrame()
    df = props.copy()
    df["base"] = df["market"].str.replace("_alternate", "", regex=False)
    df = df[df["base"].isin(E.MARKETS) & df["Over Price"].notna() & df["Line"].notna()]
    df = df[~df["bookmakers"].str.lower().isin(REAL_BOOKS_EXCLUDE)]
    df["_k"] = df["Player"].map(E.match_key)
    keep = ["_k", "Player", "base", "Line", "bookmakers", "Over Price", "commence_time"]
    if "Over Link" in df.columns:
        keep.append("Over Link")
    return df[keep].drop_duplicates(["_k", "base", "Line", "bookmakers"])


def legs(projections: dict, props: pd.DataFrame, cal: dict, prefer_book: Optional[str] = None,
         only_book: bool = False, exclude_books=frozenset()) -> List[dict]:
    ov = overs(props)
    if only_book and prefer_book and not ov.empty:
        ov = ov[ov["bookmakers"].str.lower() == prefer_book]
    if ov.empty:
        return []
    mains = E.main_lines(props, set(exclude_books) | REAL_BOOKS_EXCLUDE, E.MARKETS)
    games = {g["game_id"]: g for g in projections.get("games", [])}
    by_key = {k: g for k, g in ov.groupby("_k")}
    weights = cal.get("market_weight") or {}
    out = []
    for p in projections.get("players", []):
        if p.get("ruled_out") or p.get("status") in RULED_OUT:
            continue
        g = by_key.get(E.match_key(p["player"]))
        game = games.get(p["game_id"])
        if g is None or game is None:
            continue
        for (m, line), lg in g.groupby(["base", "Line"]):
            st = E.MARKETS[m]
            if m in E.RB_ONLY and p.get("position") not in (None, "RB"):
                continue
            proj = (p.get("projection") or {}).get(st)
            main = mains.get((E.match_key(p["player"]), m))
            if proj is None or not main or main.get("line") is None:
                continue                                  # no main line to anchor the blend
            w = weights.get(st, 0.0)
            blended = (1 - w) * proj + w * main["line"]
            chance = MM.prob_over(st, blended, float(line), cal)
            if chance is None or not (LEG_MIN_CHANCE <= chance <= LEG_MAX_CHANCE):
                continue
            best = lg.sort_values("Over Price", ascending=False).iloc[0]
            if prefer_book:
                pb = lg[lg["bookmakers"].str.lower() == prefer_book]
                if len(pb) and pb["Over Price"].iloc[0] >= best["Over Price"] - 5:
                    best = pb.iloc[0]
            price = float(best["Over Price"])
            imp = _implied(price)
            edge = chance - imp
            if edge < LEG_MIN_EDGE or edge > SUSPECT_EDGE:
                continue
            out.append({
                "player": p["player"], "team": p["team"], "position": p.get("position"), "game_id": p["game_id"],
                "game": f"{game['away']} @ {game['home']}", "start_utc": game.get("kickoff"),
                "market": m, "label": E.LABELS[m], "line": float(line), "threshold": int(np.floor(line)) + 1,
                "projection": round(float(proj), 1), "blended": round(float(blended), 1), "main_line": main["line"],
                "minutes": None, "price": int(price),
                "book": BOOK_LABEL.get(str(best["bookmakers"]).lower(), best["bookmakers"]),
                "link": best.get("Over Link") if isinstance(best.get("Over Link"), str) else None,
                "chance": round(float(chance), 3), "book_chance": round(float(imp), 3),
                "edge": round(float(edge), 3), "ev": round(float(chance * E.american_to_decimal(price) - 1), 3),
            })
    df = pd.DataFrame(out)
    if df.empty:
        return []
    keep = []
    for _, g in df.groupby(["player", "market"]):
        keep.append(g.sort_values("ev", ascending=False).iloc[0])
        safest = g.sort_values("chance", ascending=False).iloc[0]
        if safest["line"] != keep[-1]["line"]:
            keep.append(safest)
    return pd.DataFrame(keep).sort_values("ev", ascending=False).to_dict("records")
