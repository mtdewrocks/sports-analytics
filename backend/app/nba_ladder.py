"""NBA ladder builder: heavy-favorite alt-line Overs where our projection has
real cushion over the line AND the player has been clearing it lately,
combined into 3-5 leg ladders paying +100 to +250 (Shawn's ladder challenge).

Each leg is a REAL posted Over -- main line or a book's alternate ladder
("15+ points") -- at the book's own price, never an estimated one.

Rules (Dec 1 2026; replaced the chance/edge/EV filters, which picked
near-even toss-ups like LaRavia 6+ points at -135). A leg qualifies when ALL
hold:
  - price LEG_MIN_PRICE to LEG_MAX_PRICE (-500 to -170): a real favorite, but
    not a -1000 leg that adds nothing;
  - main stats only (points, rebounds, assists, PRA -- no threes), line
    MIN_LINE (3.5, i.e. "4+") or higher;
  - points legs only: he averages POINTS_SHOTS (8-16) shots a game;
  - CUSHION: projection - line beats both an absolute and a % minimum for the
    market (points 4 and 20%, rebounds/assists 2 and 25%, PRA 5 and 15%);
  - he cleared that exact line in L10_MIN_RATE (80%) of his last L10_GAMES
    games this season, with at least L10_MIN_GAMES played (8/10, or 80% of
    fewer);
  - he's projected for MIN_MINUTES+, isn't Out/Doubtful, isn't on a team
    favored by BLOWOUT_SPREAD+ (minutes assume a normal game), and the line
    is for THIS game.
Example: Austin Reaves projected 22, "15+ points" at -370, 9 of his last 10.

The blended chance (our outcome range 50/50 with the books' view of the
rung, as before) is still worked out, for display only.

Ladders: legs may come from the same game, even all from one game (Dec 6
2026: a 2-game Saturday, every leg hit) -- one leg per player, at least two
teams,
combined price +100 to +250, ranked by their weakest leg's cushion, then
the product of the legs' L10 rates.

Dec 7 2026 method (RULES_VERSION, see RULESETS): on top of the above, legs
need a starter (8 of his last 10 games) averaging 10+ points over his last
10, no 15+ ppg teammate returning tonight after playing in 0-1 of his last
10 (2-3: a warning on the leg), points lines 8+ and PRA 13+, and
cushion is measured in standard deviations (cushion / sqrt(line)) instead of
% -- the % ranking pushed tiny bench-player lines to the top. The previous
method (PREV_RULES) and candidate tweaks (TRACK_RULES) are logged alongside
for comparison.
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

LEG_MIN_PRICE = -500           # shorter than this adds almost nothing to the ladder
LEG_MAX_PRICE = -170           # longer than this is closer to a toss-up than a ladder leg
# market -> (minimum projection - line, minimum (projection - line) / line).
# Main stats only: threes were dropped Dec 1 2026 (Nov 30 replay: every
# ladder was built from "1+ threes" legs and one cold night sank them).
CUSHION = {
    "points": (4.0, 0.20),
    "rebounds": (2.0, 0.25),
    "assists": (2.0, 0.25),
    "points_rebounds_assists": (5.0, 0.15),
}
# Lowest line a leg can use (Dec 1 2026: "2+ assists" legs sank every losing
# Nov 30 ladder). 3.5 = "4+".
MIN_LINE = {"points": 3.5, "rebounds": 3.5, "assists": 3.5, "points_rebounds_assists": 3.5}   # 2026-12-06 rules; see RULESETS
# Points legs: shot volume (Dec 5 2026). Players taking 6-10 shots a game
# don't create their own looks -- a few lost minutes or a quiet night and
# the leg is gone (Dec 2-3 losers: LaRavia 6.3 shots/g, Sarr 7.9, Okoro 7.4
# got 3-5 shots). Stars taking 16+ have alt lines priced too tight for an off
# night. Qualifying points legs Nov 10 - Dec 4 (792) vs the price's implied
# chance: 6-8 shots -5.3 pts, 8-10 -3.1, 10-13 +4.6, 13-16 +2.5, 16+ -12.1.
# Rebounds, assists and PRA legs are unaffected.
POINTS_SHOTS = (8.0, 16.0)          # Shawn, Dec 5: 8+ (8-16 = 509 legs, about +2 pts vs price)
SHOTS_KEY = "_fga"
L10_GAMES = 10
L10_MIN_GAMES = 6              # games played this season before a hit rate counts
L10_MIN_RATE = 0.80            # 8 of 10 (or 80% of fewer)
MIN_MINUTES = 20.0
BLOWOUT_SPREAD = 10.0
# Tag on every logged ladder so results can be split by method. Bump it when
# the leg or ladder rules change. "2026-12-06": cushion + last-10 legs, 8-16
# shots for points, no threes, same-game legs allowed, ranked by cushion %.
# "2026-12-07" (Shawn, Dec 6): same, plus starters only (8 of his last 10),
# points lines 8+ and PRA 13+, and ranked by cushion in standard deviations
# (cushion / sqrt(line)) -- cushion % rewarded tiny lines (6.5 projected vs
# "5+ points" = 44%) and filled ladders with bench players. Walk-forward
# replay Nov 10 - Dec 5, every input pregame: top ladder 13-6 (+8.6 units)
# vs 7-12 (-5.0); best challenge streak 5 vs 2. Chosen on Nov 10-26; on the
# unseen Nov 27 - Dec 5 both went 4-3, so the edge isn't proven yet.
RULES_VERSION = "2026-12-07"
PREV_RULES = "2026-12-06"      # still logged alongside, for comparison
# Logged alongside too, never shown on the site: candidate tweaks proving
# themselves on live games before they replace the current method.
# "2026-12-07+line10": the current method plus points lines 10+ (best in
# the replay -- top ladder 14-5, all ladders 34-22 -- but chosen on the same
# weeks, and no better on the unseen Nov 27 - Dec 5 stretch).
TRACK_RULES = ("2026-12-07+line10",)
# Every leg (any market) also needs a player averaging MIN_PTS_AVG+ points over
# his last 10 this season (Shawn, Dec 7: weed out low-volume players; the
# starters rule already removes most of them -- replay 13-6 either way, all
# ladders 33-23 vs 32-24).
# Returning teammate (Shawn, Dec 7 -- Nembhard 20+ PRA scored 13 the night
# Haliburton returned): a teammate averaging RETURN_MIN_PPG+ this season (3+
# games), projected for RETURN_MIN_MINUTES+ tonight and not Out/Doubtful, who
# played in only a few of this player's last 10 games. That player's recent
# numbers came in a different role. 2025-26 box scores, starters averaging 10+,
# the line he'd cleared 8 of his last 10: 0 games together 63.5% (266), 1
# game 63.1% (431), 2-3 games 67.5% (1,461), no returning teammate 72.2%
# (18,991). 0-1 together: the leg is skipped ("return_skip"); 2-3: kept with a
# warning on the leg.
RETURN_MIN_PPG = 15.0
RETURN_MIN_MINUTES = 20.0
RETURN_WARN_TOGETHER = 3
DATES_KEY = "_dates"
SEASON_KEY = "_season"
RULESETS = {
    "2026-12-06": {"min_line": {"points": 3.5, "rebounds": 3.5, "assists": 3.5, "points_rebounds_assists": 3.5},
                   "starter_rate": None, "min_pts_avg": None, "return_skip": None, "rank": "cushion_pct"},
    "2026-12-07": {"min_line": {"points": 7.5, "rebounds": 3.5, "assists": 3.5, "points_rebounds_assists": 12.5},
                   "starter_rate": 0.8, "min_pts_avg": 10.0, "return_skip": 1, "rank": "cushion_z"},
    "2026-12-07+line10": {"min_line": {"points": 9.5, "rebounds": 3.5, "assists": 3.5, "points_rebounds_assists": 12.5},
                          "starter_rate": 0.8, "min_pts_avg": 10.0, "return_skip": 1, "rank": "cushion_z"},
}
STARTER_KEY = "_starter"
# "Top 10 legs" on the ladder page (Shawn, Dec 7): the night's best-ranked
# legs, so people can build their own ladder. Until the live log has
# TOP_LEGS_MIN_LIVE graded legs the page shows this walk-forward replay of the
# 2026-12-07 method (pregame inputs only). Ranks 1-3 hit far more often
# than ranks 7-10 -- the order matters.
TOP_LEGS = 10
TOP_LEGS_MIN_LIVE = 50
TOP_LEGS_REPLAY = {
    "any": {"source": "replay", "since": "2026-11-10", "through": "2026-12-05", "legs": 188, "hit_pct": 83.5,
            "implied_pct": 80.0, "by_rank": {"1-3": 91.2, "4-6": 86.0, "7-10": 75.7}},
    "fanduel": {"source": "replay", "since": "2026-11-10", "through": "2026-12-05", "legs": 185, "hit_pct": 81.6,
                "implied_pct": 80.2, "by_rank": {"1-3": 89.7, "4-6": 84.2, "7-10": 72.9}},
}
MIN_LEGS, MAX_LEGS = 3, 5      # four -370 legs only pay ~+86
MIN_GAMES = 1                  # Shawn, Dec 6: a ladder can come from one game
MIN_DECIMAL = 2.0              # +100
MAX_DECIMAL = 3.5              # +250
POOL = 25                      # top-ranked legs considered for combinations
CHANCE_POOL = 18               # NFL combiner (chance_ladders): best-value + safest legs
CHANCE_HAIRCUT = {"3PM": 0.06}  # NFL-style chance_ladders / display only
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


def recent_lines(history: pd.DataFrame, n: int = L10_GAMES) -> Dict[tuple, list]:
    """(match_key, market) -> his last n results THIS season, oldest first.
    Accepts the pipeline's columns (PLAYER, GAME DATE, Played, Season) or the
    site loader's lower-case ones."""
    if history is None or history.empty:
        return {}
    h = history.rename(columns={"player": "PLAYER", "game_date": "GAME DATE", "played": "Played", "season": "Season",
                                "pts": "PTS", "reb": "REB", "ast": "AST", "3pm": "3PM", "min": "MIN", "fga": "FGA",
                                "starter": "STARTER"})
    if "Season" in h.columns:
        h = h[pd.to_numeric(h["Season"], errors="coerce") == pd.to_numeric(h["Season"], errors="coerce").max()]
    if "Played" in h.columns:
        h = h[pd.to_numeric(h["Played"], errors="coerce") == 1]
    elif "MIN" in h.columns:
        h = h[pd.to_numeric(h["MIN"], errors="coerce") > 0]
    h = h.assign(_d=pd.to_datetime(h["GAME DATE"])).sort_values("_d")
    out: Dict[tuple, list] = {}
    for p, g in h.groupby("PLAYER"):                   # the whole season: who played when, and his scoring
        pts = pd.to_numeric(g["PTS"], errors="coerce") if "PTS" in g.columns else pd.Series(dtype=float)
        out[(E.match_key(p), SEASON_KEY)] = {"dates": {str(d.date()) for d in g["_d"]},
                                             "ppg": float(pts.mean()) if pts.notna().any() else None,
                                             "games": int(len(g))}
    h = h.groupby("PLAYER").tail(n)
    for p, g in h.groupby("PLAYER"):
        k = E.match_key(p)
        for m, parts in E.MARKETS.items():
            if m in CUSHION and all(c in g.columns for c in parts):
                out[(k, m)] = g[list(parts)].apply(pd.to_numeric, errors="coerce").fillna(0).sum(axis=1).tolist()
        out[(k, DATES_KEY)] = [str(d.date()) for d in g["_d"]]
        if "FGA" in g.columns:
            out[(k, SHOTS_KEY)] = pd.to_numeric(g["FGA"], errors="coerce").fillna(0).tolist()
        if "STARTER" in g.columns:
            out[(k, STARTER_KEY)] = [1.0 if str(x).strip().lower() in ("1", "1.0", "true", "yes", "y") else 0.0
                                     for x in g["STARTER"]]
    return out


def starter_ok(starts: Optional[list], rate: Optional[float]) -> bool:
    """Started at least `rate` of his last L10_GAMES this season (None = no rule)."""
    if rate is None:
        return True
    v = (starts or [])[-L10_GAMES:]
    return len(v) >= L10_MIN_GAMES and float(np.mean(v)) >= rate


def returning_teammates(key: str, players: list, recent: Dict[tuple, list]) -> List[tuple]:
    """Teammates tonight who score RETURN_MIN_PPG+ a game, are projected for
    RETURN_MIN_MINUTES+ and not Out/Doubtful, and played in at most
    RETURN_WARN_TOGETHER of this player's last L10_GAMES: [(name, games together)]."""
    mine = (recent.get((key, DATES_KEY)) or [])[-L10_GAMES:]
    if len(mine) < L10_MIN_GAMES:
        return []
    out = []
    for t in players:
        tk = E.match_key(t["player"])
        if tk == key or t.get("status") in ("Out", "Doubtful") or (t.get("minutes") or 0) < RETURN_MIN_MINUTES:
            continue
        season = recent.get((tk, SEASON_KEY)) or {}
        if (season.get("games") or 0) < 3 or (season.get("ppg") or 0) < RETURN_MIN_PPG:
            continue
        together = len(set(mine) & season.get("dates", set()))
        if together <= RETURN_WARN_TOGETHER:
            out.append((t["player"], together))
    return out


def pts_avg_ok(pts: Optional[list], min_avg: Optional[float]) -> bool:
    """Averages min_avg+ points over his last L10_GAMES this season (None = no rule)."""
    if min_avg is None:
        return True
    v = [x for x in (pts or [])[-L10_GAMES:] if x is not None]
    return len(v) >= L10_MIN_GAMES and float(np.mean(v)) >= min_avg


def cushion_z(cushion: float, line: float) -> float:
    """Cushion in rough standard deviations: counts stats spread about like
    sqrt(the line), so 4 points of room on a 20-point line is less than on 8."""
    return cushion / np.sqrt(line) if line > 0 else 0.0


def shots_ok(market: str, shots: Optional[list]) -> bool:
    """Points legs only: he must average POINTS_SHOTS shots a game over his
    last L10_GAMES this season. Other markets always pass."""
    if market != "points":
        return True
    v = [x for x in (shots or [])[-L10_GAMES:] if x is not None]
    if len(v) < L10_MIN_GAMES:
        return False
    lo, hi = POINTS_SHOTS
    return lo <= float(np.mean(v)) <= hi


def cushion_ok(market: str, projection: float, line: float) -> bool:
    need_abs, need_pct = CUSHION[market]
    c = projection - line
    return c >= need_abs and line > 0 and c / line >= need_pct


def l10(vals: Optional[list], line: float):
    """(hits, games) over his last L10_GAMES this season at this line."""
    v = [x for x in (vals or [])[-L10_GAMES:] if x is not None]
    return sum(1 for x in v if x > line), len(v)


def l10_ok(hits: int, games: int) -> bool:
    return games >= L10_MIN_GAMES and hits / games >= L10_MIN_RATE


def price_ok(price: float) -> bool:
    return LEG_MIN_PRICE <= price <= LEG_MAX_PRICE


def legs(projections: dict, props: pd.DataFrame, calibration: dict, spreads: Optional[Dict[str, float]] = None,
         prefer_book: Optional[str] = None, only_book: bool = False, recent: Optional[Dict[tuple, list]] = None,
         rules: str = RULES_VERSION) -> List[dict]:
    """Qualifying alt-line Overs for tonight (rules in the module docstring),
    best price per line -- or the preferred book's when it's within 5 cents
    and still in the price band. only_book: that book's lines only (Shawn
    places ladders on FanDuel). recent: recent_lines(history). rules: a
    RULESETS key (default the current method)."""
    rs = RULESETS[rules]
    rank_key = rs["rank"]
    ov = alt_overs(props)
    if only_book and prefer_book and not ov.empty:
        ov = ov[ov["bookmakers"].str.lower() == prefer_book]
    if ov.empty:
        return []
    ov = ov[ov["base"].isin(CUSHION) & ov["Over Price"].between(LEG_MIN_PRICE, LEG_MAX_PRICE)]
    ov = ov[ov["Line"] >= ov["base"].map(rs["min_line"]).fillna(0)]
    spreads, recent = spreads or {}, recent or {}
    mains = E.main_lines(props, REAL_BOOKS_EXCLUDE)
    out = []
    by_key = {k: g for k, g in ov.groupby("_k")}
    for game in projections.get("games", []):
        for t in game["teams"]:
            fav = spreads.get(t["team"])                 # team's spread: negative = favored
            if fav is not None and fav <= -BLOWOUT_SPREAD:
                continue
            for p in t["players"]:
                if p.get("status") in ("Out", "Doubtful") or (p.get("minutes") or 0) < MIN_MINUTES:
                    continue
                key = E.match_key(p["player"])
                g = by_key.get(key)
                if (g is None or not starter_ok(recent.get((key, STARTER_KEY)), rs["starter_rate"])
                        or not pts_avg_ok(recent.get((key, "points")), rs.get("min_pts_avg"))):
                    continue
                back = returning_teammates(key, t["players"], recent) if rs.get("return_skip") is not None else []
                if any(n <= rs["return_skip"] for _, n in back):
                    continue                                    # a key teammate is back: his last 10 was a different role
                note = "; ".join(f"{nm} back: played together {n} of his last {L10_GAMES}" for nm, n in back) or None
                g = _same_game(g, game.get("start_utc"))       # his line for THIS game, not his next one
                if g.empty:
                    continue
                proj = p["projection"]
                for (m, line), lg in g.groupby(["base", "Line"]):
                    line = float(line)
                    pv = sum(proj.get(s, 0) for s in E.MARKETS[m]) if m != "points_rebounds_assists" else proj.get("PRA")
                    if pv is None or not cushion_ok(m, float(pv), line):
                        continue
                    if not shots_ok(m, recent.get((key, SHOTS_KEY))):
                        continue
                    hits, n = l10(recent.get((key, m)), line)
                    if not l10_ok(hits, n):
                        continue
                    best = lg.sort_values("Over Price", ascending=False).iloc[0]
                    if prefer_book:
                        pb = lg[lg["bookmakers"].str.lower() == prefer_book]
                        if len(pb) and pb["Over Price"].iloc[0] >= best["Over Price"] - 5:
                            best = pb.iloc[0]
                    price = float(best["Over Price"])
                    # display only: our range blended with the books' view of the rung
                    stat = E.CAL_KEY.get(m)
                    ours = E.prob_over(stat, pv, line, calibration) if calibration else None
                    chance = None
                    if ours is not None:
                        ours -= CHANCE_HAIRCUT.get(stat, 0.0)
                        bv = _book_view(mains.get((key, m)), stat, line, calibration, pv)
                        chance = ours if bv is None else (1 - E.MARKET_WEIGHT) * ours + E.MARKET_WEIGHT * bv
                    imp = _implied(price)
                    out.append({
                        "player": p["player"], "team": t["team"], "game_id": game["game_id"],
                        "game": f"{game['away']} @ {game['home']}", "start_utc": game.get("start_utc"),
                        "market": m, "label": E.LABELS[m], "line": line, "threshold": int(np.floor(line)) + 1,
                        "projection": round(float(pv), 1), "minutes": p.get("minutes"),
                        "cushion": round(float(pv) - line, 1), "cushion_pct": round((float(pv) - line) / line, 3),
                        "cushion_z": round(float(cushion_z(float(pv) - line, line)), 3), "rules": rules,
                        "teammate_note": note,
                        "l10_hits": int(hits), "l10_games": int(n), "l10_rate": round(hits / n, 3),
                        "price": int(price), "book": BOOK_LABEL.get(str(best["bookmakers"]).lower(), best["bookmakers"]),
                        "link": best.get("Over Link") if isinstance(best.get("Over Link"), str) else None,
                        "chance": None if chance is None else round(float(chance), 3),
                        "book_chance": round(float(imp), 3), "spread": fav,
                    })
    df = pd.DataFrame(out)
    if df.empty:
        return []
    # per player-market at most 2 rungs: the deepest cushion and the best price
    keep = []
    for _, g in df.groupby(["player", "market"]):
        deep = g.sort_values([rank_key, "l10_rate", "price"], ascending=[False, False, True]).iloc[0]
        keep.append(deep)
        priced = g.sort_values(["price", rank_key], ascending=[False, False]).iloc[0]
        if priced["line"] != deep["line"]:
            keep.append(priced)
    ranked = pd.DataFrame(keep).sort_values([rank_key, "l10_rate", "price"], ascending=[False, False, True])
    return [{k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in r.items()} for r in ranked.to_dict("records")]


def _combo_ok(combo, size: int) -> bool:
    """One leg per player, 2+ teams; legs may share a game."""
    return (len({c["player"] for c in combo}) == size and len({c["team"] for c in combo}) >= 2
            and len({c["game_id"] for c in combo}) >= MIN_GAMES)


def _same_game_legs(combo) -> int:
    """Legs that share a game with another leg -- the book prices those as a
    same-game parlay, usually below the multiplied price."""
    ids = [c["game_id"] for c in combo]
    return sum(1 for g in ids if ids.count(g) > 1)


def ladders(all_legs: List[dict], n: int = 3, rules: str = RULES_VERSION) -> List[dict]:
    """Up to n 3-5 leg ladders at +100 to +250, ranked by their weakest leg's
    cushion (in standard deviations under the current rules, % under
    2026-12-06), then the product of the legs' L10 rates. all_legs comes
    ranked from legs()."""
    rank_key = RULESETS[rules]["rank"]
    pool = all_legs[:POOL]
    found = []
    for size in range(MIN_LEGS, MAX_LEGS + 1):
        for combo in combinations(pool, size):
            if not _combo_ok(combo, size):
                continue
            dec = float(np.prod([E.american_to_decimal(c["price"]) for c in combo]))
            if not (MIN_DECIMAL <= dec <= MAX_DECIMAL):
                continue
            ch = [c.get("chance") for c in combo]
            chance = float(np.prod(ch)) if all(x is not None for x in ch) else None
            found.append({"legs": list(combo), "price": _american(dec), "decimal": round(dec, 2),
                          "chance": None if chance is None else round(chance, 3), "book_chance": round(1 / dec, 3),
                          "ev": None if chance is None else round(chance * dec - 1, 3),
                          "same_game": _same_game_legs(combo),
                          "min_cushion_pct": round(min(c["cushion_pct"] for c in combo), 3),
                          "min_cushion_z": round(min(c.get("cushion_z", 0.0) for c in combo), 3),
                          "rules": rules,
                          "l10_product": round(float(np.prod([c["l10_rate"] for c in combo])), 3)})
    weakest = "min_cushion_z" if rank_key == "cushion_z" else "min_cushion_pct"
    found.sort(key=lambda x: (-x[weakest], -x["l10_product"], len(x["legs"])))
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


def chance_ladders(all_legs: List[dict], n: int = 3) -> List[dict]:
    """The n 3-4 leg ladders at +100 to +250 most likely to hit, by our
    chance (the NFL builder's combiner)."""
    # the best-value legs AND the safest ones -- a ladder near +100 needs some
    # heavy favorites (a -360 "15+ points" rung), which never rank high on value
    by_ev = sorted(all_legs, key=lambda x: (-x["ev"], -x["chance"]))[:CHANCE_POOL]
    by_chance = sorted([x for x in all_legs if x["ev"] >= 0.03], key=lambda x: -x["chance"])[:CHANCE_POOL]
    pool = list({(x["player"], x["market"], x["line"]): x for x in by_ev + by_chance}.values())
    found = []
    for size in (3, 4):
        for combo in combinations(pool, size):
            if not _combo_ok(combo, size):
                continue
            dec = float(np.prod([E.american_to_decimal(c["price"]) for c in combo]))
            if not (MIN_DECIMAL <= dec <= MAX_DECIMAL):
                continue
            chance = float(np.prod([c["chance"] for c in combo]))
            found.append({"legs": list(combo), "same_game": _same_game_legs(combo), "price": _american(dec), "decimal": round(dec, 2),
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
