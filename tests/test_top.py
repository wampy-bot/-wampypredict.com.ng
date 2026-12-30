"""Top 10 (spec 10.7, step 8b part 9): the most confident tested picks of the next 7 days."""

from fpred.evaluate.report import BEATS, NOT_YET
from fpred.predict import Card, Line, MatchPrediction
from fpred.settle import Result
from fpred.top import TOP_MARKETS, recent_record, top_picks


def prediction(home, chances: dict[str, float], verdict=BEATS) -> MatchPrediction:
    lines = tuple(Line(k, f"{home} {k}", c, verdict) for k, c in chances.items())
    return MatchPrediction(home, f"{home}-away", (Card("Any", lines, ()),), (), 1.0, 1.0, True)


def fixture(home):
    return {"competition": "E0", "match_date": "2026-06-06", "home_team": home,
            "away_team": f"{home}-away", "time": "15:00"}


GAMES = [
    (fixture("A"), prediction("A", {"home": 0.62, "draw": 0.2, "away": 0.18, "over_2.5": 0.7,
                                    "under_2.5": 0.3, "btts_yes": 0.55, "btts_no": 0.45})),
    (fixture("B"), prediction("B", {"home": 0.95, "draw": 0.03, "away": 0.02})),  # too short
    (fixture("C"), prediction("C", {"home": 0.25, "draw": 0.25, "away": 0.5, "over_2.5": 0.4,
                                    "under_2.5": 0.6})),
    (fixture("D"), prediction("D", {"home": 0.7, "draw": 0.2, "away": 0.1}, verdict=NOT_YET)),
]


def test_each_market_takes_the_best_tested_line_of_each_match_highest_first() -> None:
    result = top_picks(GAMES, "result")
    assert [(p.home, p.key) for p in result.picks] == [("A", "home"), ("C", "away")]
    assert result.too_short == 1 and result.untested == 1
    goals = top_picks(GAMES, "goals")
    assert [(p.home, p.key, p.chance) for p in goals.picks] == [
        ("A", "over_2.5", 0.7), ("C", "under_2.5", 0.6)]
    assert [p.key for p in top_picks(GAMES, "btts").picks] == ["btts_yes"]


def test_only_ten_are_kept_and_the_markets_are_named() -> None:
    many = [(fixture(f"T{n}"), prediction(f"T{n}", {"home": 0.4 + n / 100, "draw": 0.3,
                                                    "away": 0.3 - n / 100}))
            for n in range(15)]
    picks = top_picks(many, "result").picks
    assert len(picks) == 10 and picks[0].home == "T14"
    assert set(TOP_MARKETS) == {"result", "goals", "corners"}
    assert top_picks([], "goals").picks == ()


def test_the_days_best_takes_one_tested_pick_per_match_across_the_markets() -> None:
    from fpred.top import day_best
    best = day_best(GAMES)
    # A's best tested line over all three markets is over 2.5 (70%); C's is under 2.5 (60%).
    # B is above the cap in every market it has, D is not tested.
    assert [(p.home, p.key, p.chance) for p in best] == [("A", "over_2.5", 0.7),
                                                          ("C", "under_2.5", 0.6)]
    assert [p.home for p in day_best(GAMES, n=1)] == ["A"]
    assert day_best([]) == []


def test_corners_take_the_likeliest_tested_line_under_the_cap() -> None:
    games = [
        (fixture("A"), prediction("A", {"corners_over_7.5": 0.93, "corners_over_8.5": 0.8,
                                        "corners_over_9.5": 0.6, "corners_under_7.5": 0.07,
                                        "btts_yes": 0.88})),
        (fixture("B"), prediction("B", {"corners_over_3.5": 0.99, "corners_under_3.5": 0.01})),
        (fixture("C"), prediction("C", {"corners_under_11.5": 0.7}, verdict=NOT_YET)),
    ]
    result = top_picks(games, "corners")
    # C is "not reliable yet" but corners are still shown, marked and after the tested ones
    assert [(p.home, p.key, p.chance, p.tested) for p in result.picks] == [
        ("A", "corners_over_8.5", 0.8, True), ("C", "corners_under_11.5", 0.7, False)]
    assert result.too_short == 1 and result.untested == 1
    assert top_picks(games, "corners").picks[0].label == "A corners_over_8.5"


def test_other_markets_still_leave_out_untested_matches() -> None:
    assert [p.home for p in top_picks(GAMES, "result").picks] == ["A", "C"]


def test_the_record_counts_each_matchs_strongest_tested_pick_win_or_lose() -> None:
    def rows(home, key, chance, verdict=BEATS):
        return {"competition": "E0", "match_date": "2026-06-01", "home": home, "away": "Z",
                "key": key, "label": key, "chance": chance, "verdict": verdict}
    frozen = [rows("A", "home", 0.8), rows("A", "over_2.5", 0.6),   # only the 80% line counts
              rows("B", "home", 0.6), rows("C", "home", 0.7),       # B loses, C has no result
              rows("D", "home", 0.7, NOT_YET), rows("E", "home", 0.95)]
    results = {("E0", "2026-06-01", home, "Z"): Result(*score) for home, score in
               {"A": (1, 0), "B": (0, 2), "D": (1, 0), "E": (1, 0)}.items()}
    record = recent_record(frozen, results)
    assert (record.won, record.settled, round(record.said, 3)) == (1, 2, 0.7)
    assert recent_record(frozen, {}) is None
