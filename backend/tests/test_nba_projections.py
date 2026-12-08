"""NBA Projections: feature port, default minutes, edges, live re-projection."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import nba_projection_edges as E  # noqa: E402
import nba_projection_features as F  # noqa: E402


def _history(n_days=30):
    rows, rng = [], np.random.default_rng(0)
    teams = [("NYK", "BOS"), ("BOS", "NYK")]
    for i, d in enumerate(pd.date_range("2026-10-01", periods=n_days, freq="2D")):
        for team, opp in teams:
            for j in range(8):
                rows.append({"PLAYER": f"{team} P{j}", "TEAM": team, "Opponent": opp, "GAME DATE": d,
                             "MIN": (mn := int(36 - 3 * j + rng.integers(-6, 7))), "PTS": int(0.6 * mn + rng.integers(-3, 4)), "AST": int(rng.integers(0, 8)),
                             "REB": int(rng.integers(0, 10)), "TOV": 2, "BLK": 1, "STL": 1, "3PM": 2,
                             "FGA": 12, "FTA": 4, "OREB": 1, "Location": "Home" if (team == "NYK") == (i % 2 == 0) else "Away",
                             "Played": 1})
    return pd.DataFrame(rows)


def test_feature_columns_match_shawns_saved_lists():
    cols = F.feature_columns(True)
    assert cols[:5] == ["MIN", "is_b2b", "is_3in4", "is_3plus_away", "PACE_rel"]
    assert cols[-2:] == ["USG_SHARE_roll5", "USG_SHARE_roll10"] and "Opponent_ATL" not in cols
    assert len(cols) == 72 and len(F.feature_columns(False)) == 70


def test_training_and_slate_features_use_prior_games_only():
    h = _history()
    X = F.build_features(h)
    assert not X.empty and X[F.feature_columns(True)].notna().all().all()
    last = h["GAME DATE"].max()
    slate = pd.DataFrame({"PLAYER": ["NYK P0"], "TEAM": ["NYK"], "Opponent": ["BOS"],
                          "GAME DATE": [last + pd.Timedelta(days=2)], "Location": ["Home"]})
    s = F.build_slate_features(h, slate)
    assert len(s) == 1 and np.isnan(s["MIN"].iloc[0])
    prev5 = h[h["PLAYER"] == "NYK P0"].sort_values("GAME DATE")["PTS"].tail(5).mean()
    assert s["PTS_roll5"].iloc[0] == prev5                  # tonight's row sees only past games


def test_default_minutes_shares_newly_out_and_fits_240():
    s = pd.DataFrame({"TEAM": ["LAL"] * 9, "PLAYER": list("ABCDEFGHI"),
                      "ew_min": [36, 32, 30, 28, 24, 20, 16, 12, 10],
                      "played_last": [True] * 9, "out": [True] + [False] * 8})
    m = F.default_minutes(s)
    assert m.iloc[0] == 0 and m.iloc[1] > 32                 # star out, teammates up
    assert m.sum() < 240                                     # under 240: nothing trimmed or inflated
    deep = pd.DataFrame({"TEAM": ["LAL"] * 13, "PLAYER": list("ABCDEFGHIJKLM"),
                         "ew_min": [34, 32, 30, 28, 26, 22, 18, 14, 12, 12, 10, 8, 6],
                         "played_last": [True] * 13, "out": [False] * 13})
    d = F.default_minutes(deep)
    assert abs(d.sum() - 240) < 0.5                          # bench trimmed to fit
    assert list(d.iloc[:7]) == [34, 32, 30, 28, 26, 22, 18]  # 15+ minute players left alone


def test_main_line_and_expected_value_edges():
    props = pd.DataFrame([
        {"Player": "Jalen Brunson", "market": "points", "Line": 25.5, "bookmakers": "fanduel", "Over Price": -115, "Under Price": -105, "fetched_at": "t"},
        {"Player": "Jalen Brunson", "market": "points", "Line": 25.5, "bookmakers": "draftkings", "Over Price": -105, "Under Price": -115, "fetched_at": "t"},
        {"Player": "Jalen Brunson", "market": "points", "Line": 26.5, "bookmakers": "betmgm", "Over Price": 105, "Under Price": -125, "fetched_at": "t"},
        {"Player": "Jalen Brunson", "market": "points_alternate", "Line": 30.5, "bookmakers": "fanduel", "Over Price": 250, "Under Price": None, "fetched_at": "t"},
    ])
    lines = E.main_lines(props, set())
    ln = lines[(E.match_key("Jalen Brunson"), "points")]
    assert ln["line"] == 25.5 and ln["over_price"] == -105 and ln["over_book"] == "draftkings"
    # results spread evenly from half to 1.5x the projection
    cal = {"PTS": {"edges": [], "ratios": [list(np.linspace(0.5, 1.5, 199))]}}
    e = E.edges_for("Jalen Brunson", {"PTS": 27.6}, lines, cal)["points"]
    assert abs(e["model_prob_over"] - 0.578) < 0.01 and e["market_prob_over"] == 0.5
    # shrunk toward 50% and averaged with the book: 57.8% -> ~53% -> not enough
    assert abs(e["prob_over"] - (0.5 * (0.5 + E.PROB_SHRINK * 0.078) + 0.25)) < 0.01 and e["side"] is None
    e = E.edges_for("Jalen Brunson", {"PTS": 30.0}, lines, cal)["points"]
    assert e["side"] == "over" and e["price"] == -105 and 0.07 < e["ev"] < 0.13 and not e["suspect"]
    # +5% on price alone isn't enough when the model barely disagrees with the book
    assert E.edges_for("Jalen Brunson", {"PTS": 26.5}, lines, cal)["points"]["side"] is None
    # no calibration -> no chance -> nothing flagged
    assert E.edges_for("Jalen Brunson", {"PTS": 27.6}, lines)["points"]["side"] is None


def _history_v2(n_days=40):
    h = _history(n_days)
    h["STARTER"] = (h["PLAYER"].str[-1].astype(int) < 5).astype(int)
    h["Season"] = 2027
    return h


def _v2_models(h, vegas=False, odds=None):
    import get_nba_projections as G
    X = F.build_features_v2(h, odds)
    models = {}
    for st in F.TARGETS:
        m, cols = G._fit(X, st, vegas)
        models[st] = (m, cols, True)
    return models, G._fit_minutes(F.build_minutes_training(h))


def _slate(h):
    last = h["GAME DATE"].max() + pd.Timedelta(days=2)
    base = pd.DataFrame([{"PLAYER": f"{t} P{j}", "TEAM": t, "Opponent": o, "GAME DATE": last, "Location": loc}
                         for t, o, loc in (("NYK", "BOS", "Home"), ("BOS", "NYK", "Away")) for j in range(8)])
    feats = F.build_slate_features(h, base)
    sl = F.slate_minutes_inputs(h, base.assign(played_last=True, out=False, status=None, injury=None,
                                              espn_game_id=1, start_utc="2026-12-01T00:00:00Z",
                                              home="NYK", away="BOS"))
    feats = feats.merge(sl, on=["PLAYER", "TEAM", "Opponent", "GAME DATE", "Location"], how="left")
    feats["start_rate5"] = feats["start5"]
    return feats


def test_minutes_model_and_per_minute_projection(monkeypatch):
    from app.data import nba_projections as NP
    h = _history_v2()
    models, mb = _v2_models(h)
    feats = _slate(h)
    mins = F.model_minutes(feats, mb)
    for t, g in feats.assign(m=mins).groupby("TEAM"):
        assert g["m"].sum() <= 240.5 and (g["m"] > 0).all()
    feats["default_min"] = mins
    monkeypatch.setattr(NP, "get_projection_slate", lambda: feats)
    monkeypatch.setattr(NP, "_cached_boosters", lambda: (models, {"trained_through": "x"}))
    NP._models["minutes"] = mb
    monkeypatch.setattr(NP, "get_props_data", lambda sport: pd.DataFrame())
    monkeypatch.setattr(NP, "get_injuries_data", lambda sport: pd.DataFrame(
        [{"player": "NYK P1", "status": "Out", "detail": "Knee"}]))
    out = NP.get_projections()
    nyk = [t for t in out["games"][0]["teams"] if t["team"] == "NYK"][0]
    p1 = [p for p in nyk["players"] if p["player"] == "NYK P1"][0]
    assert p1["minutes"] == 0 and p1["projection"]["PTS"] == 0 and p1["status"] == "Out"   # live injury applied
    lo = NP.get_projections(1, {"NYK P0": 20})
    hi = NP.get_projections(1, {"NYK P0": 36})
    pts = lambda o: [p for t in o["games"][0]["teams"] for p in t["players"] if p["player"] == "NYK P0"][0]["projection"]["PTS"]  # noqa: E731
    assert pts(hi) > pts(lo) * 1.5                     # per-minute: more minutes, proportionally more


def test_teammate_out_shifts_usage():
    h = _history_v2()
    models, _ = _v2_models(h)
    feats = _slate(h)
    base_min = pd.Series([30.0] * len(feats), index=feats.index)
    a = F.predict_stats(models, feats, base_min)
    m2 = base_min.copy()
    m2[feats["PLAYER"] == "NYK P0"] = 0
    b = F.predict_stats(models, feats, m2)
    ctx = F.slate_context(feats, m2)
    assert ctx.loc[feats["PLAYER"] == "NYK P1", "usg_newly_out"].iloc[0] > 0
    assert b.loc[feats["PLAYER"] == "NYK P0", "PTS"].iloc[0] == 0


def test_train_picks_vegas_only_when_it_helps():
    import get_nba_projections as G
    h = _history_v2(60)
    games = h[["GAME DATE", "TEAM", "Opponent", "Location"]].drop_duplicates()
    home = games[games["Location"] == "Home"]
    odds = pd.DataFrame({"espn_game_id": range(len(home)), "date": home["GAME DATE"].dt.date.astype(str),
                         "home": home["TEAM"], "away": home["Opponent"], "total": 220.0, "home_spread": -3.0})
    X = F.build_features_v2(h, odds)
    assert X["implied_pts"].notna().mean() > 0.9 and set(X.loc[X["TEAM"] == "NYK", "implied_pts"].dropna().unique()) <= {111.5, 108.5}
    b = G.train(h, odds)
    assert b["vegas_coverage"] > 0.9 and isinstance(b["uses_vegas"], bool) and b["minutes_model"]["model"]


def test_espn_odds_parse_and_history():
    import get_nba_data as N
    h, a = {"team": {"abbreviation": "NY"}}, {"team": {"abbreviation": "MIL"}}
    assert N.parse_odds({"odds": [{"details": "NY -4.5", "overUnder": 228.5}]}, h, a) == (228.5, -4.5)
    assert N.parse_odds({"odds": [{"details": "MIL -2", "overUnder": 230}]}, h, a) == (230.0, 2.0)
    assert N.parse_odds({}, h, a) == (None, None)


def test_short_history_gets_partial_windows_without_borrowing_other_players():
    """A player with fewer than 10 games (rookie, or back from a long injury)
    gets his long-window features from the games he has -- and never from
    the previous player's rows in the frame."""
    h = _history(n_days=30)
    new = h[h["PLAYER"] == "NYK P0"].tail(7).copy()
    new["PLAYER"] = "NYK Z9"                       # sorts after the others on his team
    new["PTS"] = 40
    X = F._engineer(F._clean(pd.concat([h, new], ignore_index=True)))
    z = X[X["PLAYER"] == "NYK Z9"].sort_values("GAME DATE")
    assert z["PTS_oly10"].isna().sum() == 5         # needs 5 prior games
    assert (z["PTS_oly10"].dropna() == 40).all()     # only his own games
    assert (z["PTS_roll5"].dropna() == 40).all() and z["USG_SHARE_roll10"].notna().sum() == 2


def test_odds_history_consensus_line():
    import get_nba_odds_history as OH
    ev = {"home_team": "Boston Celtics", "bookmakers": [
        {"markets": [{"key": "spreads", "outcomes": [{"name": "Boston Celtics", "point": -6.5}, {"name": "Miami Heat", "point": 6.5}]},
                     {"key": "totals", "outcomes": [{"name": "Over", "point": 221.5}, {"name": "Under", "point": 221.5}]}]},
        {"markets": [{"key": "spreads", "outcomes": [{"name": "Boston Celtics", "point": -7.5}]},
                     {"key": "totals", "outcomes": [{"name": "Over", "point": 222.5}]}]},
        {"markets": [{"key": "spreads", "outcomes": [{"name": "Boston Celtics", "point": -6.5}]}]}]}
    assert OH.consensus(ev) == {"home_spread": -6.5, "total": 222.0}
    assert OH.TEAMS["LA Clippers"] == "LAC"



def test_newly_out_usage_goes_to_teammates_by_their_own_share():
    s = pd.DataFrame({"PLAYER": ["Star", "Second", "Role"], "TEAM": "AAA", "MIN": [0.0, 34.0, 20.0],
                      "usg_newly_out": 0.33, "USG_SHARE_roll10": [0.33, 0.25, 0.10], "USG_SHARE_roll5": np.nan})
    out = pd.DataFrame({"PLAYER": s.PLAYER, "TEAM": s.TEAM, "PTS": [0.0, 25.0, 8.0], "REB": [0.0, 4.0, 5.0]})
    r = F._redistribute_usage(out.copy(), s)
    assert r.PTS[0] == 0 and r.REB.tolist() == [0.0, 4.0, 5.0]           # rebounds untouched
    second, role = r.PTS[1] / 25 - 1, r.PTS[2] / 8 - 1
    assert 0.10 < second < 0.15 and 0.03 < role < 0.07 and second > 2 * role


def test_flag_must_survive_recent_minutes():
    props = pd.DataFrame([{"Player": "Pat Guard", "market": "points", "Line": 20.5, "bookmakers": "fanduel",
                           "Over Price": -110, "Under Price": -110, "fetched_at": "x"}])
    lines = E.main_lines(props, set())
    cal = {"PTS": {"edges": [], "ratios": [list(np.linspace(0.5, 1.5, 201))]}}
    e = E.edges_for("Pat Guard", {"PTS": 15.0}, lines, cal)["points"]
    assert e["side"] == "under"
    # at his usual minutes he'd project 21 -- the under only came from a low minutes guess
    e = E.edges_for("Pat Guard", {"PTS": 15.0}, lines, cal, alt_proj={"PTS": 21.0})["points"]
    assert e["side"] is None and e["minutes_sensitive"]


def test_uncertain_players_count_partly_in_the_rotation():
    d = pd.DataFrame({"PLAYER": list("ABCDEFGH"), "TEAM": "T", "ew": [34, 32, 30, 28, 26, 20, 18, 30.0],
                      "played_last": [True] * 7 + [False], "out": False,
                      "status": [None] * 7 + ["Day-To-Day"]})
    full = F.team_minutes_context(d.assign(status=[None] * 8, played_last=True))
    part = F.team_minutes_context(d)
    assert part.share[0] > full.share[0]


def test_odds_history_keeps_backfilled_lines(tmp_path):
    import get_nba_data as G
    p = tmp_path / "odds.parquet"
    pd.DataFrame([{"espn_game_id": None, "date": f"2025-11-{d:02d}", "home": "BOS", "away": "MIA", "total": 220.0,
                   "home_spread": -5.0, "captured_at": "x", "state": "odds_api_history"} for d in range(1, 21)]).to_parquet(p)
    sched = pd.DataFrame([{"espn_game_id": 9, "date": "2026-11-12", "home": "NYK", "away": "CHI", "total": 225.5,
                           "home_spread": -4.5, "state": "pre"}])
    out = G.update_odds_history(sched, p)
    assert (out["state"] == "odds_api_history").sum() >= 20 and (out["state"] == "pre").sum() == 1


def test_tier_tracking_logs_both_rules_and_grades(tmp_path):
    import nba_play_tiers as T
    assert T.stars(0.06, 0.3, 1, "Questionable") == 3
    assert T.stars(0.09, 0.7, 1, "Questionable") == 4
    assert T.stars(0.15, 0.7, 4, None) == 5
    assert T.hist_rate([10, 20, 30, 5], 15.5, "under") == 0.5 and T.hist_rate([], 1, "over") is None

    props = pd.DataFrame([{"Player": "Jalen Brunson", "market": "points", "Line": 25.5, "bookmakers": b,
                           "Over Price": -110, "Under Price": -110, "fetched_at": "t"}
                          for b in ("fanduel", "draftkings", "betmgm")])
    lines = E.main_lines(props, set())
    # skewed calibration: median ratio 0.8, so the two rules disagree
    cal = {"PTS": {"edges": [], "ratios": [list(np.linspace(0.4, 1.2, 199))]}}
    rows = pd.DataFrame([{"PLAYER": "Jalen Brunson", "TEAM": "NYK", "GAME DATE": pd.Timestamp("2026-11-13"),
                          "start_utc": None, "PTS": 26.0, "default_min": 35, "status": None, "logged_at": "t"}])
    hist = {(E.match_key("Jalen Brunson"), "points"): [20, 22, 30, 31, 32]}
    was = E.CENTER_ON_TYPICAL
    new = T.flag_rows("centered", rows, lines, cal, lambda r: None, hist, center=True, edges=E)
    old = T.flag_rows("old", rows, lines, cal, lambda r: None, hist, center=False, edges=E)
    assert E.CENTER_ON_TYPICAL == was                       # switch restored
    assert [p["side"] for p in old] == ["under"] and new == []  # the old under lean

    p = tmp_path / "plays.parquet"
    ran = {(pd.Timestamp("2026-11-13"), "NYK")}
    T.update_log(p, old, ran)
    T.update_log(p, old, ran)                               # rerun replaces, doesn't double
    logged = pd.read_parquet(p)
    assert len(logged) == 1 and logged["stars"].iloc[0] in (3, 4, 5) and logged["books"].iloc[0] == 3

    box = pd.DataFrame([{"PLAYER": "Jalen Brunson", "GAME DATE": "2026-11-13", "PTS": 21, "Played": 1}])
    g = T.grade(logged, box)
    assert g["outcome"].tolist() == ["win"] and abs(g["units"].iloc[0] - 100 / 110) < 1e-9
    rep = T.report(g)
    assert rep["old"]["overall"]["wins"] == 1 and "by_stars" in rep["old"] and "by_ev_band" in rep["old"]
    assert rep["old"]["by_price_band"]["-120 to -100"]["plays"] == 1


def test_threes_capped_by_attempts_make_rate_and_defense():
    s = pd.DataFrame({"MIN": [27.0, 34.0, 30.0], "3PA_pm10": [0.0159, 0.30, np.nan],
                      "3P_pct_est": [0.40, 0.38, 0.36], "Opp_3PM_rel": [1.12, 1.0, 1.0]})
    cap = F.three_cap(s)
    assert abs(cap[0] - 1.25 * 0.0159 * 27 * 0.40 * 1.12) < 1e-9      # a big: ~0.24 threes at most
    assert cap[1] > 4 and np.isnan(cap[2])                                # a shooter isn't held back; no data, no cap


def test_team_trim_takes_more_from_fringe_and_doubtful_players():
    d = pd.DataFrame({"TEAM": ["IND"] * 4, "status": [None, None, None, "Questionable"],
                      "play_rate5": [1.0, 1.0, 0.4, 1.0]})
    pred = pd.Series([36.0, 34.0, 10.0, 12.0] + [0.0] * 0)
    pred = pd.concat([pred, pd.Series([30.0, 28.0, 26.0, 24.0, 22.0, 20.0, 18.0])], ignore_index=True)
    d = pd.concat([d, pd.DataFrame({"TEAM": ["IND"] * 7, "status": [None] * 7, "play_rate5": [1.0] * 7})],
                  ignore_index=True)
    out = F.trim_to_team_minutes(pred, d)
    assert abs((out * F.play_chance(d)).sum() - F.TEAM_LIST_CAP) < 0.1       # expected minutes = 240
    cut = (pred - out) / pred
    assert cut[2] > cut[1] * 3 and cut[3] > cut[1] * 3        # fringe (played 2 of 5) and Questionable lose most
    under = F.trim_to_team_minutes(pred.head(3), d.head(3))
    assert (under == pred.head(3)).all()                       # under the cap: untouched


def test_rotation_weighted_by_recent_participation():
    base = {"TEAM": ["IND"] * 3, "ew": [32.0, 30.0, 15.0], "played_last": [True, True, False],
            "out": [False] * 3, "status": [None] * 3}
    a = F.team_minutes_context(pd.DataFrame({**base, "play_rate5": [1.0, 1.0, 1.0]}))
    b = F.team_minutes_context(pd.DataFrame({**base, "play_rate5": [1.0, 1.0, 0.2]}))
    assert b["share"].iloc[0] > a["share"].iloc[0]            # a rarely-used player shrinks the rotation less


def test_rotation_rate_counts_a_starter_back_from_injury_fully():
    d = pd.DataFrame({"play_rate5": [0.6, 0.6, 0.2], "played_last": [True, True, False], "last": [32.0, 1.0, 0.0],
                      "status": [None, None, None]})
    r = F.rotation_rate(d)
    assert r.tolist() == [1.0, 0.6, 0.2]          # 32 min last game = fully in; 1 min = still fringe
    assert F.play_chance(d.assign(status=["Day-To-Day", None, None])).iloc[0] == 0.5


def test_evening_run_keeps_the_early_games(tmp_path):
    import nba_play_tiers as T
    p = tmp_path / "plays.parquet"
    day = pd.Timestamp("2026-11-23")
    early = [{"PLAYER": "a", "TEAM": "IND", "GAME DATE": day, "ev": 0.1},
             {"PLAYER": "b", "TEAM": "OKC", "GAME DATE": day, "ev": 0.1},
             {"PLAYER": "c", "TEAM": "LAL", "GAME DATE": day, "ev": 0.1}]
    T.update_log(p, early, {(day, "IND"), (day, "OKC"), (day, "LAL"), (day, "UTA")})
    # 9:30 PM: IND-OKC has tipped, only LAL-UTA is re-projected
    late = [{"PLAYER": "d", "TEAM": "UTA", "GAME DATE": day, "ev": 0.2}]
    out = T.update_log(p, late, T.run_keys(pd.DataFrame({"GAME DATE": [day, day], "TEAM": ["LAL", "UTA"]})))
    assert sorted(out["PLAYER"]) == ["a", "b", "d"]          # early games kept; LAL's stale pick replaced


def test_blocks_tracking_only_and_no_zero_block_unders():
    props = pd.DataFrame([{"Player": "Joel Embiid", "market": m, "Line": ln, "bookmakers": "fanduel",
                           "Over Price": -110, "Under Price": -110, "fetched_at": "t"}
                          for m, ln in (("blocks", 0.5), ("rebounds", 10.5))])
    lines = E.main_lines(props, set())
    low = E.edges_for("Joel Embiid", {"BLK": 0.05, "REB": 6.0}, lines)
    assert low["blocks"]["side"] is None                      # under 0.5 blocks: never flagged
    assert low["blocks"]["tracking"] and not low["rebounds"]["tracking"]
    assert ("blocks", "over", 0.5) not in E.NEVER_FLAG             # overs can still flag (tracking only)


def test_rate_shadow_pulls_low_and_high_scorers_only():
    import nba_play_tiers as T
    hist = pd.DataFrame({"PLAYER": ["low"] * 10 + ["mid"] * 10 + ["star"] * 10, "GAME DATE": list(pd.date_range("2026-11-01", periods=10)) * 3,
                         "MIN": [28] * 30, "PTS": [7] * 10 + [13] * 10 + [22] * 10, "REB": [4] * 30, "AST": [3] * 30, "Played": [1] * 30})
    rows = pd.DataFrame({"PLAYER": ["low", "mid", "star"], "default_min": [30.0] * 3, "PTS": [10.0, 14.0, 22.0],
                         "REB": [4.0] * 3, "AST": [3.0] * 3})
    out = T.rate_adjusted(rows, hist)
    assert abs(out.loc[0, "PTS"] - (10 + 0.5 * (7 / 28 * 30 - 10))) < 1e-9     # low scorer pulled down toward 7.5
    assert out.loc[1, "PTS"] == 14.0                                          # middle untouched
    assert out.loc[2, "PTS"] > 22.0                                           # star (0.79/min) pulled up toward 23.6


def _ladder_slate(n_games=4, pts=22.0, minutes=32.0):
    def player(name):
        return {"player": name, "status": None, "minutes": minutes,
                "projection": {"PTS": pts, "REB": 5.0, "AST": 4.0, "3PM": 1.0, "PRA": pts + 9}}
    return {"games": [{"game_id": i, "away": f"A{i}", "home": f"H{i}", "start_utc": "2026-12-01T00:00:00Z",
                       "teams": [{"team": f"A{i}", "players": [player(f"p{i}")]},
                                 {"team": f"H{i}", "players": [player(f"q{i}")]}]} for i in range(n_games)]}


def _alt(name, line, price, book="fanduel", market="points_alternate"):
    return {"Player": name, "market": market, "Line": line, "bookmakers": book, "Over Price": price,
            "Under Price": None, "commence_time": "2026-12-01T00:10:00Z"}


def _recent(names, vals, market="points", shots=12, starts=1.0, pts=20):
    import nba_ladder as LD
    out = {(LD.E.match_key(n), market): list(vals) for n in names}
    if market != "points" and pts is not None:           # his scoring (the 10-point-average rule)
        out.update({(LD.E.match_key(n), "points"): [pts] * len(vals) for n in names})
    if shots is not None:
        out.update({(LD.E.match_key(n), LD.SHOTS_KEY): [shots] * len(vals) for n in names})
    if starts is not None:
        out.update({(LD.E.match_key(n), LD.STARTER_KEY): [starts] * len(vals) for n in names})
    return out


def test_ladder_rejects_toss_up_price_even_with_big_cushion():
    import nba_ladder as LD
    g = _ladder_slate(1)
    props = pd.DataFrame([_alt("p0", 14.5, -135), _alt("q0", 14.5, -135)])
    legs = LD.legs(g, props, {}, recent=_recent(["p0", "q0"], [20] * 10))
    assert legs == []                                             # -135 is outside -500..-170


def test_ladder_accepts_reaves_style_leg():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=22.0)
    props = pd.DataFrame([_alt("p0", 14.5, -370)])
    legs = LD.legs(g, props, {}, recent=_recent(["p0"], [20] * 9 + [12]))
    assert len(legs) == 1
    l = legs[0]
    assert l["threshold"] == 15 and l["price"] == -370 and l["book"] == "FanDuel"
    assert l["cushion"] == 7.5 and abs(l["cushion_pct"] - 7.5 / 14.5) < 1e-3
    assert (l["l10_hits"], l["l10_games"]) == (9, 10)


def test_ladder_leg_rules():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=22.0)
    ok = [20] * 10
    # cushion: 22 vs 19.5 is +2.5 (< 4 points)
    assert LD.legs(g, pd.DataFrame([_alt("p0", 19.5, -300)]), {}, recent=_recent(["p0"], ok)) == []
    # last 10: 7/10 isn't enough, 8/10 is
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -300)]), {}, recent=_recent(["p0"], [20] * 7 + [10] * 3)) == []
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -300)]), {}, recent=_recent(["p0"], [20] * 8 + [10] * 2))
    # fewer than 6 games this season: no leg; 6 of 6 is fine
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -300)]), {}, recent=_recent(["p0"], [20] * 5)) == []
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -300)]), {}, recent=_recent(["p0"], [20] * 6))
    # too short a price (-600) and DFS apps are never used
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -600)]), {}, recent=_recent(["p0"], ok)) == []
    assert LD.legs(g, pd.DataFrame([_alt("p0", 14.5, -300, book="prizepicks")]), {}, recent=_recent(["p0"], ok)) == []
    # under 20 projected minutes
    short = _ladder_slate(1, pts=22.0, minutes=18.0)
    assert LD.legs(short, pd.DataFrame([_alt("p0", 14.5, -300)]), {}, recent=_recent(["p0"], ok)) == []
    # lines below 3.5 are never used: "2+ assists" is out, "4+ assists" is fine
    g["games"][0]["teams"][0]["players"][0]["projection"]["AST"] = 8.0
    assert LD.legs(g, pd.DataFrame([_alt("p0", 1.5, -300, market="assists_alternate")]), {},
                   recent=_recent(["p0"], [8] * 10, market="assists")) == []
    assert LD.legs(g, pd.DataFrame([_alt("p0", 3.5, -300, market="assists_alternate")]), {},
                   recent=_recent(["p0"], [8] * 10, market="assists"))
    # threes are never ladder legs (main stats only)
    g3 = _ladder_slate(1)
    g3["games"][0]["teams"][0]["players"][0]["projection"]["3PM"] = 3.0
    thr = pd.DataFrame([_alt("p0", 0.5, -400, market="threes_alternate")])
    assert LD.legs(g3, thr, {}, recent=_recent(["p0"], [4] * 10, market="threes")) == []


def test_ladder_keeps_two_rungs_and_ranks_by_cushion():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=22.0)
    props = pd.DataFrame([_alt("p0", 12.5, -480), _alt("p0", 14.5, -370), _alt("p0", 15.5, -300),
                          _alt("q0", 16.5, -250)])
    legs = LD.legs(g, props, {}, recent=_recent(["p0", "q0"], [20] * 10))
    p0 = [l["line"] for l in legs if l["player"] == "p0"]
    assert sorted(p0) == [12.5, 15.5]                             # deepest cushion + best price
    assert [l["cushion_pct"] for l in legs] == sorted([l["cushion_pct"] for l in legs], reverse=True)


def test_ladder_combinations():
    import nba_ladder as LD
    g = _ladder_slate(5, pts=22.0)
    names = [f"{x}{i}" for i in range(5) for x in "pq"]
    props = pd.DataFrame([_alt(n, 14.5, -300) for n in names])
    legs = LD.legs(g, props, {}, recent=_recent(names, [20] * 10))
    lads = LD.ladders(legs)
    assert lads
    for x in lads:
        assert LD.MIN_LEGS <= len(x["legs"]) <= LD.MAX_LEGS
        assert 2.0 <= x["decimal"] <= 3.5                         # +100 to +250
        assert len({l["player"] for l in x["legs"]}) == len(x["legs"])
        assert len({l["team"] for l in x["legs"]}) >= 2
        assert x["same_game"] == sum(1 for l in x["legs"] if [m["game_id"] for m in x["legs"]].count(l["game_id"]) > 1)
    # -300 legs: 3 pay +137, 4 pay +216, 5 pay +321 (too long)
    assert {len(x["legs"]) for x in lads} <= {3, 4}
    for a_, b_ in zip(lads, lads[1:]):
        assert len({(l["player"], l["market"]) for l in a_["legs"]} & {(l["player"], l["market"]) for l in b_["legs"]}) < 2


def test_recent_lines_uses_this_season_only():
    import nba_ladder as LD
    h = pd.DataFrame({"PLAYER": ["x"] * 12, "GAME DATE": pd.date_range("2026-04-01", periods=12),
                      "Season": [2026] * 6 + [2027] * 6, "Played": [1] * 12, "PTS": [5] * 6 + [20] * 6,
                      "REB": [1] * 12, "AST": [1] * 12, "3PM": [0] * 12})
    v = LD.recent_lines(h)[(LD.E.match_key("x"), "points")]
    assert v == [20] * 6


def test_role_change_minutes_raises_only():
    import nba_projection_features as F
    d = pd.DataFrame({"l3": [24.7, 15.0, 30.0, 26.0], "ngames": [20, 20, 2, 20], "out": [False, False, False, True]})
    pred = pd.Series([21.4, 22.0, 20.0, 20.0])
    got = F.role_change_minutes(pred, d)
    assert abs(got[0] - (21.4 + 0.5 * 3.3)) < 1e-9      # Bones: 3.3 above -> halfway
    assert got[1] == 22.0                                # last 3 BELOW: never lowered
    assert got[2] == 20.0                                # under 3 games of history
    assert got[3] == 20.0                                # out


def test_shot_check_raises_low_scorers_only():
    import nba_projection_features as F
    g = pd.DataFrame({"MIN": [17, 28, 24, 22, 20] * 4, "FGA": [10, 11, 12, 13, 10] * 4, "PTS": [16] * 20})
    r = F.shot_rates(g)
    assert r["shot_games"] == 20 and abs(r["fga_pm5"] - 56 / 111) < 1e-9
    s = pd.DataFrame([{**r, "MIN": 21.4}, {**r, "MIN": 21.4}, {**r, "MIN": 0.0}])
    shot = F.shot_points(s)[0]
    out = F.shot_check(np.array([10.3, 13.0, 0.0]), s)
    assert abs(out[0] - shot) < 1e-9 and shot > 10.3 * 1.25   # model far below his shots: use them
    assert out[1] == 13.0                                       # within 25%: model kept
    assert out[2] == 0.0                                        # not playing
    few = pd.DataFrame([{**r, "shot_games": 3, "MIN": 21.4}])
    assert F.shot_check(np.array([5.0]), few)[0] == 5.0         # too little history


def test_b2b_minutes_bump_whole_team():
    import nba_projection_features as F
    d = pd.DataFrame({"TEAM": ["A", "A", "A", "B"], "rest": [1, 3, 1, 2]})
    pred = pd.Series([30.0, 12.0, 0.0, 30.0])
    got = F.b2b_minutes(pred, d)
    assert list(got) == [31.0, 13.0, 0.0, 30.0]      # team A on night 2 (even the guy who sat last night); out stays 0


def test_pick_signals_best_and_low_history():
    import nba_play_tiers as T
    s = T.pick_signals("over", "assists", 4.5, 5.5, 0.12, 0.5, [4, 5, 4, 5, 6, 3, 4, 5, 4, 5])
    assert s["best"] and not s["low_history"] and abs(s["gap"] - 1 / 4.5) < 1e-3
    assert not T.pick_signals("over", "rebounds", 4.5, 5.5, 0.12, 0.5, None)["best"]       # rebound overs out
    assert not T.pick_signals("under", "assists", 4.5, 3.5, 0.12, 0.5, None)["best"]       # unders out
    assert not T.pick_signals("over", "points", 10.5, 15.0, 0.12, 0.5, None)["best"]       # 43% gap: too far
    assert not T.pick_signals("over", "points", 10.5, 12.0, 0.25, 0.5, None)["best"]       # EV 25%: suspect
    simons = T.pick_signals("over", "assists", 2.5, 2.47, 0.11, 0.1, [2, 0, 2, 2, 1, 0, 1, 3, 0, 1])
    assert simons["low_history"]


def test_ladder_points_legs_need_8_to_16_shots():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=22.0)
    props = pd.DataFrame([_alt("p0", 14.5, -370)])
    ok = [20] * 10
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, shots=12))          # 12 shots a game: fine
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, shots=8))          # 8 shots: in
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, shots=7)) == []     # 7 shots: out
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, shots=18)) == []    # star, 18 shots: out
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, shots=None)) == []  # unknown volume: out
    # other markets don't care about shots
    g["games"][0]["teams"][0]["players"][0]["projection"]["AST"] = 8.0
    ast = pd.DataFrame([_alt("p0", 3.5, -300, market="assists_alternate")])
    assert LD.legs(g, ast, {}, recent=_recent(["p0"], [8] * 10, market="assists", shots=4))


def test_recent_lines_keeps_shots():
    import nba_ladder as LD
    h = pd.DataFrame({"player": ["x"] * 8, "game_date": pd.date_range("2026-11-01", periods=8), "season": [2027] * 8,
                      "played": [1] * 8, "pts": [12] * 8, "reb": [3] * 8, "ast": [2] * 8, "3pm": [1] * 8, "fga": [11] * 8})
    r = LD.recent_lines(h)
    assert r[(LD.E.match_key("x"), LD.SHOTS_KEY)] == [11] * 8



def test_ladder_same_game_legs_allowed():
    import nba_ladder as LD
    one = _ladder_slate(1, pts=22.0)                    # one game, both teams
    names = ["p0", "q0", "p1"]
    one["games"][0]["teams"][0]["players"].append({**one["games"][0]["teams"][0]["players"][0], "player": "p1"})
    props = pd.DataFrame([_alt(n, 14.5, -300) for n in names])
    lads = LD.ladders(LD.legs(one, props, {}, recent=_recent(names, [20] * 10)))
    assert lads and all(len({l["game_id"] for l in x["legs"]}) == 1 for x in lads)
    assert all(x["same_game"] == len(x["legs"]) for x in lads)
    # still 2+ teams: three players from ONE team never make a ladder
    solo = _ladder_slate(1, pts=22.0); t = solo["games"][0]["teams"]
    t[0]["players"] += [{**t[0]["players"][0], "player": "p1"}, {**t[0]["players"][0], "player": "p2"}]; t[1]["players"] = []
    names2 = ["p0", "p1", "p2"]
    assert LD.ladders(LD.legs(solo, pd.DataFrame([_alt(n, 14.5, -300) for n in names2]), {}, recent=_recent(names2, [20] * 10))) == []


def test_ladder_challenge_doubles_and_resets():
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from app import log_ladders as LL
    G = pd.DataFrame([
        {"slate": "2026-12-07", "variant": "fanduel", "rank": 1, "rules": "2026-12-06", "result": "win", "decimal": 2.0, "price": 100},
        {"slate": "2026-12-08", "variant": "fanduel", "rank": 1, "rules": "2026-12-06", "result": "win", "decimal": 2.5, "price": 150},
        {"slate": "2026-12-09", "variant": "fanduel", "rank": 1, "rules": "2026-12-06", "result": "loss", "decimal": 2.1, "price": 110},
        {"slate": "2026-12-10", "variant": "fanduel", "rank": 1, "rules": "2026-12-06", "result": "win", "decimal": 2.0, "price": 100},
        {"slate": "2026-12-10", "variant": "fanduel", "rank": 2, "rules": "2026-12-06", "result": "loss", "decimal": 2.0, "price": 100},
        {"slate": "2026-12-05", "variant": "fanduel", "rank": 1, "rules": None, "result": "loss", "decimal": 2.0, "price": 100},
    ])
    c = LL.challenge(G, "fanduel")
    d = c["days"]
    assert [x["bet"] for x in d] == [100, 200, 400, 100]              # doubles after wins, $100 after the loss
    assert d[1]["set_aside"] == 100.0                                  # $200 at +150 pays $500: $400 rolls, $100 kept
    assert c["net_finished_runs"] == 0.0                               # lost the $100 start, kept $100
    assert c["current_streak"] == 1 and c["next_bet"] == 200 and c["best_streak"] == 2
    assert len(d) == 4                                                 # old-rules day and rank 2 not counted


def test_ladder_challenge_completes_at_ten():
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from app import log_ladders as LL
    G = pd.DataFrame([{"slate": f"2026-12-{i:02d}", "variant": "any", "rank": 1, "rules": "v", "result": "win",
                       "decimal": 2.0, "price": 100} for i in range(1, 12)])
    c = LL.challenge(G, "any")
    assert c["completed"] == 1 and c["days"][9]["bet"] == 100 * 2 ** 9      # day 10 bet $51,200
    assert c["net_finished_runs"] == 100 * 2 ** 10 - 100                    # cashed out $102,400 on a $100 start
    assert c["current_streak"] == 1                                          # day 11 starts a new run


def test_ladder_dec7_starters_only():
    import nba_ladder as LD
    g = _ladder_slate(1)
    props = pd.DataFrame([_alt("p0", 14.5, -300)])
    ok = [20] * 10
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, starts=1.0))
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, starts=0.0)) == []          # bench player: out
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, starts=None)) == []         # unknown: out
    assert LD.legs(g, props, {}, recent=_recent(["p0"], ok, starts=0.0), rules=LD.PREV_RULES)   # old method: in


def test_ladder_dec7_min_lines():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=12.0)
    low = pd.DataFrame([_alt("p0", 6.5, -300)])                                         # "7+ points"
    assert LD.legs(g, low, {}, recent=_recent(["p0"], [12] * 10)) == []
    assert LD.legs(g, low, {}, recent=_recent(["p0"], [12] * 10), rules=LD.PREV_RULES)
    assert LD.legs(g, pd.DataFrame([_alt("p0", 7.5, -300)]), {}, recent=_recent(["p0"], [12] * 10))   # 8+: in
    pra = pd.DataFrame([_alt("p0", 11.5, -300, market="points_rebounds_assists_alternate")])     # "12+ PRA"
    assert LD.legs(g, pra, {}, recent=_recent(["p0"], [25] * 10, market="points_rebounds_assists")) == []


def test_ladder_dec7_ranks_by_cushion_in_sds():
    import nba_ladder as LD
    g = _ladder_slate(2)
    g["games"][1]["teams"][0]["players"][0]["projection"]["PTS"] = 13.0
    props = pd.DataFrame([_alt("p0", 14.5, -300), _alt("p1", 7.5, -300)])
    rec = _recent(["p0", "p1"], [25] * 10)
    new = LD.legs(g, props, {}, recent=rec)                          # p0: +7.5 on 14.5 = 1.97 SD; p1: +5.5 on 7.5 = 2.01 SD
    old = LD.legs(g, props, {}, recent=rec, rules=LD.PREV_RULES)     # p0: 52%; p1: 73%
    assert [l["player"] for l in old] == ["p1", "p0"]
    assert abs(new[0]["cushion_z"] - LD.cushion_z(new[0]["cushion"], new[0]["line"])) < 1e-3
    assert [l["cushion_z"] for l in new] == sorted([l["cushion_z"] for l in new], reverse=True)
    assert all(l["rules"] == LD.RULES_VERSION for l in new)
    # a bigger line with the same % cushion ranks higher in SDs
    assert LD.cushion_z(6.0, 20.0) > LD.cushion_z(1.5, 5.0)


def test_ladder_dec7_ladders_rank_by_weakest_sd():
    import nba_ladder as LD
    names = [f"p{i}" for i in range(4)] + [f"q{i}" for i in range(4)]
    g = _ladder_slate(4)
    props = pd.DataFrame([_alt(n, 14.5, -300) for n in names])
    lads = LD.ladders(LD.legs(g, props, {}, recent=_recent(names, [25] * 10)))
    assert lads and all(l["rules"] == LD.RULES_VERSION and l["min_cushion_z"] > 0 for l in lads)


def test_recent_lines_keeps_starts():
    import nba_ladder as LD
    h = pd.DataFrame({"player": ["x"] * 3, "game_date": pd.date_range("2026-11-01", periods=3), "season": [2027] * 3,
                      "played": [1] * 3, "pts": [10, 12, 14], "reb": [1] * 3, "ast": [1] * 3, "fga": [9] * 3,
                      "starter": [1, 0, 1]})
    assert LD.recent_lines(h)[(LD.E.match_key("x"), LD.STARTER_KEY)] == [1.0, 0.0, 1.0]


def test_ladder_challenge_by_rules():
    import log_ladders as LL
    G = pd.DataFrame({"slate": ["2026-12-06", "2026-12-07", "2026-12-07"], "variant": ["any"] * 3, "rank": [1] * 3,
                      "price": [110, 120, 130], "result": ["win", "loss", "win"], "decimal": [2.1, 2.2, 2.3],
                      "rules": ["2026-12-06", "2026-12-06", "2026-12-07"]})
    assert LL.challenge(G, "any")["record"] == "1-0"                   # current (latest) method only
    assert LL.challenge(G, "any", "2026-12-06")["record"] == "1-1"     # the previous method, tracked alongside


def test_top_legs_record_grades_each_leg():
    import log_ladders as LL
    E = LL.NE
    base = {"row_type": "top_leg", "sport": "nba", "slate": "2026-12-07", "variant": "any", "rules": "2026-12-07",
            "team": "A", "game": "A @ B", "start_utc": "2026-12-08T01:00:00+00:00", "market": "points", "label": "Points",
            "book": "FanDuel", "book_chance": 0.8, "price": -400}
    rows = [
        {**base, "leg_rank": 1, "player": "Win Guy", "line": 9.5, "logged_at": "2026-12-07T20:00:00+00:00"},
        {**base, "leg_rank": 2, "player": "Loss Guy", "line": 9.5, "logged_at": "2026-12-07T20:00:00+00:00"},
        {**base, "leg_rank": 3, "player": "DNP Guy", "line": 9.5, "logged_at": "2026-12-07T20:00:00+00:00"},
        {**base, "leg_rank": 1, "player": "Late Guy", "line": 9.5, "logged_at": "2026-12-08T02:00:00+00:00"},  # after tip: ignored
    ]
    res = {(E.match_key("Win Guy"), "2026-12-07", "points"): 12.0, (E.match_key("Loss Guy"), "2026-12-07", "points"): 4.0}
    r = LL.top_legs_record(pd.DataFrame(rows), res)["2026-12-07"]["any"]
    assert (r["legs"], r["won"], r["hit_pct"]) == (2, 1, 50.0)
    assert r["units"] == -0.75 and r["by_rank"] == {"1-3": 50.0}


def test_top_legs_replay_shown_until_enough_live():
    import nba_ladder as LD
    assert set(LD.TOP_LEGS_REPLAY) == {"any", "fanduel"} and LD.TOP_LEGS == 10
    assert all(v["source"] == "replay" and v["legs"] > 0 for v in LD.TOP_LEGS_REPLAY.values())


def test_ladder_dec7_needs_10_point_scorer():
    import nba_ladder as LD
    g = _ladder_slate(1, pts=12.0)
    g["games"][0]["teams"][0]["players"][0]["projection"]["REB"] = 7.0
    reb = pd.DataFrame([_alt("p0", 3.5, -300, market="rebounds_alternate")])
    rec = _recent(["p0"], [8] * 10, market="rebounds")
    rec[(LD.E.match_key("p0"), "points")] = [6] * 10                      # 6 points a game: out, any market
    assert LD.legs(g, reb, {}, recent=rec) == []
    assert LD.legs(g, reb, {}, recent=rec, rules=LD.PREV_RULES)            # the old method had no such rule
    rec[(LD.E.match_key("p0"), "points")] = [11] * 10                     # 11 a game: in
    assert LD.legs(g, reb, {}, recent=rec)


def test_ladder_tracking_method_lines_10():
    import nba_ladder as LD
    assert LD.TRACK_RULES and all(r in LD.RULESETS for r in LD.TRACK_RULES)
    g = _ladder_slate(1, pts=16.0)
    eight = pd.DataFrame([_alt("p0", 8.5, -300)])                           # "9+ points"
    rec = _recent(["p0"], [15] * 10)
    assert LD.legs(g, eight, {}, recent=rec)                                 # current: 8+ lines
    assert LD.legs(g, eight, {}, recent=rec, rules="2026-12-07+line10") == []   # candidate: 10+ only


def test_challenge_follows_site_method_not_candidates():
    import log_ladders as LL
    import nba_ladder as LD
    G = pd.DataFrame({"slate": ["2026-12-08"] * 2, "variant": ["any"] * 2, "rank": [1] * 2, "price": [110, 120],
                      "result": ["loss", "win"], "decimal": [2.1, 2.2], "rules": [LD.RULES_VERSION, LD.TRACK_RULES[0]]})
    assert LL.challenge(G, "any")["record"] == "0-1"
    assert LL.challenge(G, "any", LD.TRACK_RULES[0])["record"] == "1-0"


def _with_mate(mate_minutes=27.5, status=None):
    g = _ladder_slate(1)
    g["games"][0]["teams"][0]["players"].append({"player": "Star", "status": status, "minutes": mate_minutes,
                                                  "projection": {"PTS": 20.0, "REB": 4.0, "AST": 6.0, "3PM": 2.0, "PRA": 30.0}})
    return g


def _dated(rec, name, dates):
    import nba_ladder as LD
    rec[(LD.E.match_key(name), LD.DATES_KEY)] = list(dates)
    return rec


def test_ladder_skips_leg_when_key_teammate_returns():
    import nba_ladder as LD
    days = [f"2026-11-{d:02d}" for d in range(10, 20)]
    props = pd.DataFrame([_alt("p0", 14.5, -300)])

    def rec(together, ppg=21.0, games=5):
        r = _dated(_recent(["p0"], [20] * 10), "p0", days)
        r[(LD.E.match_key("Star"), LD.SEASON_KEY)] = {"dates": set(days[:together]) | {"2026-10-25"}, "ppg": ppg, "games": games}
        return r

    assert LD.legs(_with_mate(), props, {}, recent=rec(0)) == []            # back after missing all 10: skipped
    assert LD.legs(_with_mate(), props, {}, recent=rec(1)) == []            # 1 of 10 (Nembhard / Haliburton): skipped
    warned = LD.legs(_with_mate(), props, {}, recent=rec(3))                # 3 of 10: kept, with a warning
    assert warned and "Star back: played together 3 of his last 10" in warned[0]["teammate_note"]
    ok = LD.legs(_with_mate(), props, {}, recent=rec(8))                    # they've been playing together
    assert ok and ok[0]["teammate_note"] is None
    assert LD.legs(_with_mate(), props, {}, recent=rec(0, ppg=9.0))         # a role player coming back doesn't count
    assert LD.legs(_with_mate(status="Out"), props, {}, recent=rec(0))      # still out: no effect
    assert LD.legs(_with_mate(mate_minutes=12), props, {}, recent=rec(0))   # on a minutes limit: no effect
    assert LD.legs(_with_mate(), props, {}, recent=rec(0), rules=LD.PREV_RULES)   # the old method had no such rule


def test_recent_lines_keeps_dates_and_season():
    import nba_ladder as LD
    h = pd.DataFrame({"player": ["x"] * 12, "game_date": pd.date_range("2026-11-01", periods=12), "season": [2027] * 12,
                      "played": [1] * 12, "pts": [10] * 6 + [20] * 6, "reb": [1] * 12, "ast": [1] * 12})
    r = LD.recent_lines(h)
    k = LD.E.match_key("x")
    assert r[(k, LD.DATES_KEY)][0] == "2026-11-03" and len(r[(k, LD.DATES_KEY)]) == 10
    assert r[(k, LD.SEASON_KEY)]["games"] == 12 and r[(k, LD.SEASON_KEY)]["ppg"] == 15.0
