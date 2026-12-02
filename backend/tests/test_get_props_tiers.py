"""get_props.py: a run that refreshes one tier keeps the other tier's lines."""
import pandas as pd

from app import get_props as G
from app import props_config as C


def _rows():
    return pd.DataFrame([
        {"event_id": "e1", "market": "points", "Line": 22.5, "Player": "A"},
        {"event_id": "e1", "market": "points_alternate", "Line": 14.5, "Player": "A"},
        {"event_id": "e2", "market": "points", "Line": 10.5, "Player": "B"},
        {"event_id": "e2", "market": "points_alternate", "Line": 4.5, "Player": "B"},
    ])


def test_core_refresh_keeps_ladders():
    prev = _rows()
    kept = G.other_tier_rows(prev, {"e1"}, core_ids={"e1"}, alt_ids=set(), cfg=C.NBA)
    assert kept[["event_id", "market"]].values.tolist() == [["e1", "points_alternate"]]


def test_alt_refresh_keeps_main_lines():
    kept = G.other_tier_rows(_rows(), {"e1"}, core_ids=set(), alt_ids={"e1"}, cfg=C.NBA)
    assert kept[["event_id", "market"]].values.tolist() == [["e1", "points"]]


def test_both_tiers_refreshed_keeps_nothing():
    assert G.other_tier_rows(_rows(), {"e1"}, core_ids={"e1"}, alt_ids={"e1"}, cfg=C.NBA).empty
    assert G.other_tier_rows(_rows(), set(), set(), set(), C.NBA).empty


def test_alt_market_names_match_output():
    names = {G._out_market(m, C.NBA) for m in C.NBA.alt_markets}
    assert "points_rebounds_assists_alternate" in names and "alternate_totals" in names
