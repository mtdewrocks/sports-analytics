"""NBA ladder builder: alt-line Overs our projections like, combined into
3-4 leg parlays that pay +100 or better (Shawn's ladder challenge rules).

Each leg is a REAL posted Over -- main line or a book's alternate ladder
("25+ points") -- at the book's own price, never an estimated one. Our chance
comes straight from the projection's range of outcomes (prob_over). On the
main lines those chances are shrunk toward 50/50 and blended with the book,
but at the tails the raw ones hold up: Nov 10-29 2026, 14,600 player-lines,
model 75% -> actual 75%, 85% -> 87%, 95% -> 96%. Threes run a few points
hot (65% -> 49% at the low end), so they get a haircut.

Our chance is then blended 50/50 with the BOOKS' view of the same rung (as
on the main lines, MARKET_WEIGHT): find the projection at which our range of
outcomes matches the main line's no-vig price, and read the rung off that.
Without the blend, a projection well above the market (Jamal Murray 27.2 vs a
22.5 line, Nov 30) turned "25+" into a 62% leg at +154 -- the main-line
record says those disagreements are where the model is most often wrong.

A leg qualifies when:
  - our chance >= LEG_MIN_CHANCE and beats the book's implied chance by
    LEG_MIN_EDGE (we're more confident than the price);
  - he's projected for MIN_MINUTES+, isn't Out/Doubtful, and the price
    isn't a "check before betting" gap (edges too big to be real);
  - not on a team favored by BLOWOUT_SPREAD+ (minutes assume a normal game).
Ladders: legs from different games (separate-game legs multiply; same-game
ones need the book's SGP price), one leg per player, at least two teams,
combined price >= +100. Ranked by chance of the whole ladder hitting.
"""
from __future__ import annotations

from itertools import combinations
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

try:
    from app import nba_projection_edges as E
except ImportError:                                   # pragma: no cover
    import nba_projection_edges as E

LEG_MIN_CHANCE = 0.62
LEG_MAX_CHANCE = 0.97          # a -3000 leg adds nothing
LEG_MIN_EDGE = 0.03            # our chance - book's implied chance (vig included)
SUSPECT_EDGE = 0.25            # bigger gaps usually mean news the model doesn't know
MIN_MINUTES = 20.0
BLOWOUT_SPREAD = 10.0
MIN_DECIMAL = 2.0              # +100
MAX_DECIMAL = 3.5              # keep ladders ladders, not long shots
POOL = 18                      # best-value + safest legs considered for combinations
CHANCE_HAIRCUT = {"3PM": 0.06}
REAL_BOOKS_EXCLUDE = {"prizepicks", "underdog", "pick6", "dabble_us_dfs", "sleeper", "betr_us_dfs"}
BOOK_LABEL = {"fanduel": "FanDuel", "draftkings": "DraftKings", "betmgm": "BetMGM", "fanatics": "Fanatics",
              "espnbet": "ESPN Bet", "pinnacle": "Pinnacle", "caesars": "Caesars"}


def _implied(price: float) -> float:
    d = E.american_to_decimal(price)
    return 1 / d if d else np.nan


def _american(dec: float) -> int:
    return int(round((dec - 1) * 100)) if dec >= 2 else int(round(-100 / (dec - 1)))


def _market_projection(stat: str, line: float, p_over: float, calibration: dict, guess: float) -> Optional[float]:
    """The projection at which our outcome range gives the main line the
    books' no-vig over chance (bisection)."""
    lo, hi = max(0.05, guess * 0.2), guess * 3 + 2
    if E.prob_over(stat, lo, line, calibration) is None:
        return None
    for _ in range(40):
        mid = (lo + hi) / 2
        if E.prob_over(stat, mid, line, calibration) < p_over:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _book_view(main: Optional[dict], stat: str, line: float, calibration: dict, guess: float) -> Optional[float]:
    """The books' chance of this rung: their no-vig main-line price carried
    along our outcome range to the alt line."""
    if not main or main.get("over_price") is None or main.get("under_price") is None:
        return None
    do, du = E.american_to_decimal(main["over_price"]), E.american_to_decimal(main["under_price"])
    if not do or not du:
        return None
    p_over = (1 / do) / (1 / do + 1 / du)
    pm = _market_projection(stat, main["line"], p_over, calibration, guess)
    return None if pm is None else E.prob_over(stat, pm, line, calibration)


def _same_game(g: pd.DataFrame, start_utc) -> pd.DataFrame:
    """Lines for the game starting at start_utc (within 3 hours)."""
    if not start_utc or "commence_time" not in g.columns:
        return g
    t0 = pd.to_datetime(start_utc, utc=True, errors="coerce")
    if pd.isna(t0):
        return g
    ct = pd.to_datetime(g["commence_time"], utc=True, errors="coerce")
    return g[(ct - t0).abs() <= pd.Timedelta(hours=3)]


def alt_overs(props: pd.DataFrame) -> pd.DataFrame:
    """Every posted Over (main + alternate) at real books: one row per player,
    market, line and book, with the market name mapped to the base market."""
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


def legs(projections: dict, props: pd.DataFrame, calibration: dict, spreads: Optional[Dict[str, float]] = None,
         prefer_book: Optional[str] = None, only_book: bool = False) -> List[dict]:
    """Qualifying alt-line Overs for tonight, best price per line (or the
    preferred book's price when it's within 5 cents of the best). only_book:
    that book's lines only (Shawn places ladders on FanDuel)."""
    ov = alt_overs(props)
    if only_book and prefer_book and not ov.empty:
        ov = ov[ov["bookmakers"].str.lower() == prefer_book]
    if ov.empty:
        return []
    spreads = spreads or {}
    mains = E.main_lines(props, REAL_BOOKS_EXCLUDE)
    out = []
    by_key = {k: g for k, g in ov.groupby("_k")}
    for game in projections.get("games", []):
        for t in game["teams"]:
            fav = spreads.get(t["team"])                 # team's spread: negative = favored
            for p in t["players"]:
                if p.get("status") in ("Out", "Doubtful") or p["minutes"] < MIN_MINUTES:
                    continue
                g = by_key.get(E.match_key(p["player"]))
                if g is None:
                    continue
                g = _same_game(g, game.get("start_utc"))       # his line for THIS game, not his next one
                if g.empty:
                    continue
                proj = p["projection"]
                for (m, line), lg in g.groupby(["base", "Line"]):
                    stat = E.CAL_KEY.get(m)
                    if m in getattr(E, "TRACK_ONLY", set()) or m in ("turnovers",) or stat is None:
                        continue
                    pv = sum(proj.get(s, 0) for s in E.MARKETS[m]) if m != "points_rebounds_assists" else proj.get("PRA")
                    ours = E.prob_over(stat, pv, float(line), calibration)
                    if ours is None:
                        continue
                    ours = ours - CHANCE_HAIRCUT.get(stat, 0.0)
                    book_view = _book_view(mains.get((E.match_key(p["player"]), m)), stat, float(line), calibration, pv)
                    if book_view is None:
                        continue                                    # no two-way main line to anchor the books' view
                    chance = (1 - E.MARKET_WEIGHT) * ours + E.MARKET_WEIGHT * book_view
                    if not (LEG_MIN_CHANCE <= chance <= LEG_MAX_CHANCE):
                        continue
                    if fav is not None and fav <= -BLOWOUT_SPREAD:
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
                        "player": p["player"], "team": t["team"], "game_id": game["game_id"],
                        "game": f"{game['away']} @ {game['home']}", "start_utc": game.get("start_utc"),
                        "market": m, "label": E.LABELS[m], "line": float(line), "threshold": int(np.floor(line)) + 1,
                        "projection": round(float(pv), 1), "minutes": p["minutes"],
                        "price": int(price), "book": BOOK_LABEL.get(str(best["bookmakers"]).lower(), best["bookmakers"]),
                        "link": best.get("Over Link") if isinstance(best.get("Over Link"), str) else None,
                        "chance": round(float(chance), 3), "model_chance": round(float(ours), 3),
                        "market_chance": round(float(book_view), 3), "book_chance": round(float(imp), 3),
                        "edge": round(float(edge), 3), "ev": round(float(chance * E.american_to_decimal(price) - 1), 3),
                        "spread": fav,
                    })
    # per player-market, keep the most useful rungs: the best EV line and the
    # safest qualifying line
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


def ladders(all_legs: List[dict], n: int = 3) -> List[dict]:
    """The n 3-4 leg ladders at +100 or better most likely to hit."""
    # the best-value legs AND the safest ones -- a ladder near +100 needs some
    # heavy favorites (a -360 "15+ points" rung), which never rank high on value
    by_ev = sorted(all_legs, key=lambda x: (-x["ev"], -x["chance"]))[:POOL]
    by_chance = sorted([x for x in all_legs if x["ev"] >= 0.03], key=lambda x: -x["chance"])[:POOL]
    pool = list({(x["player"], x["market"], x["line"]): x for x in by_ev + by_chance}.values())
    found = []
    for size in (3, 4):
        for combo in combinations(pool, size):
            if len({c["game_id"] for c in combo}) < size or len({c["player"] for c in combo}) < size:
                continue
            if len({c["team"] for c in combo}) < 2:
                continue
            dec = float(np.prod([E.american_to_decimal(c["price"]) for c in combo]))
            if not (MIN_DECIMAL <= dec <= MAX_DECIMAL):
                continue
            chance = float(np.prod([c["chance"] for c in combo]))
            found.append({"legs": list(combo), "price": _american(dec), "decimal": round(dec, 2),
                          "chance": round(chance, 3), "book_chance": round(1 / dec, 3),
                          "ev": round(chance * dec - 1, 3)})
    found.sort(key=lambda x: (-x["chance"], -x["ev"]))
    picked, used = [], set()
    for f in found:                                    # different ladders, not one leg swapped
        sig = {(c["player"], c["market"]) for c in f["legs"]}
        if len(sig & used) >= 2:
            continue
        picked.append(f)
        used |= sig
        if len(picked) >= n:
            break
    return picked
