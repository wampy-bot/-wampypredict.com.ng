from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

import fpred.predict as predict_module
from fpred.config import get_paths
from fpred.db.connection import connect, init_db
from fpred.db.matches import upsert_matches
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.evaluate.tuning import GoalsSettings, model_fingerprint, save_settings
from fpred.models.calibration import Platt
from fpred.predict import Predictor, last_results, venue_stats
from tests.synthetic import simulate_league

TODAY = date(2026, 6, 1)  # after both simulated seasons (2024-25 and 2025-26)


def lines(prediction) -> dict:
    return {line.key: line for card in prediction.cards for line in card.lines}


def write_settings(paths, calibrations=None, verdicts=None) -> None:
    save_settings(GoalsSettings(
        competition="E0", prior_strength=1.0, calibrations=calibrations or {},
        verdicts=verdicts or {}, tuning_seasons=["2020-21"], test_seasons=["2023-24"],
        created_utc="2026-11-09T00:00:00Z", model=model_fingerprint()), paths.goals_settings("E0"))


@pytest.fixture(scope="module")
def league() -> pd.DataFrame:
    return simulate_league(seasons=2, start_year=2024)[0]


@pytest.fixture
def paths(tmp_path, league):
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    upsert_matches(conn, league, "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    return paths


def make(paths) -> Predictor:
    return Predictor(paths.db, paths.goals_settings("E0"), "E0")


def test_every_chance_is_strictly_between_0_and_1_and_1x2_adds_up(paths) -> None:
    by_key = lines(make(paths).predict("T19", "T00", TODAY))
    assert all(0 < line.chance < 1 for line in by_key.values())
    assert by_key["home"].chance + by_key["draw"].chance + by_key["away"].chance == pytest.approx(1)
    assert by_key["home"].chance > by_key["away"].chance  # T19 is the strongest team, at home


def test_the_cards_are_the_five_from_the_mockup_plus_scores(paths) -> None:
    prediction = make(paths).predict("T19", "T00", TODAY)
    assert [card.title for card in prediction.cards] == [
        "Match result", "Goals", "Halves", "Each team to score", "Handicap",
        "Most likely scores", "Not recorded", "Woodwork"]   # the toy files have no counts
    assert all(card.why for card in prediction.cards)


def test_without_tuned_settings_every_market_is_not_reliable_yet(paths) -> None:
    prediction = make(paths).predict("T19", "T00", TODAY)
    assert {line.verdict for line in lines(prediction).values()} == {NOT_YET}


def test_labels_come_from_the_tuned_settings_and_untested_markets_stay_unreliable(paths) -> None:
    write_settings(paths, verdicts={"1X2": BEATS, "over_2.5": NOT_YET, "home_over_0.5": BEATS})
    by_key = lines(make(paths).predict("T19", "T00", TODAY))
    assert by_key["home"].verdict == by_key["draw"].verdict == BEATS
    assert by_key["home_over_0.5"].verdict == BEATS
    assert by_key["over_2.5"].verdict == by_key["under_2.5"].verdict == NOT_YET
    assert by_key["home_ah_-1.5"].verdict == NOT_YET  # never tested
    assert by_key["1X"].verdict == NOT_YET            # double chance was never tested either


def test_calibrations_from_the_settings_are_applied(paths) -> None:
    raw = lines(make(paths).predict("T19", "T00", TODAY))["over_2.5"].chance
    write_settings(paths, calibrations={"over_2.5": Platt(a=-1.0, b=1.0, n=500, deviance_drop=9.0)})
    by_key = lines(make(paths).predict("T19", "T00", TODAY))
    assert by_key["over_2.5"].chance < raw - 0.05
    assert by_key["under_2.5"].chance == pytest.approx(1 - by_key["over_2.5"].chance)


def test_only_matches_before_the_day_are_used(paths) -> None:
    saturday = date(2026, 1, 3)  # a match day: that day's own results must not be used either
    before = make(paths).predict("T19", "T00", saturday)
    later_before = make(paths).predict("T19", "T00", TODAY)
    conn = connect(paths.db)
    changed = conn.execute("UPDATE matches SET home_goals = 9, away_goals = 0 "
                           "WHERE match_date >= ?", (saturday.isoformat(),)).rowcount
    conn.commit()
    conn.close()
    assert changed > 100
    after = make(paths).predict("T19", "T00", saturday)
    assert after.lam == pytest.approx(before.lam) and after.mu == pytest.approx(before.mu)
    assert [card.why for card in after.cards] == [card.why for card in before.cards]
    # the rewritten results do reach a prediction made after them
    assert make(paths).predict("T19", "T00", TODAY).lam != pytest.approx(later_before.lam)


def test_an_unknown_team_still_gets_a_prediction_with_a_little_data_note(paths) -> None:
    prediction = make(paths).predict("Promoted FC", "T00", TODAY)
    assert prediction.little_data == ("Promoted FC",)
    assert all(0 < line.chance < 1 for line in lines(prediction).values())
    assert make(paths).predict("T19", "T00", TODAY).little_data == ()


def test_the_days_fit_is_cached(paths, monkeypatch) -> None:
    calls = []
    real = predict_module.fit_goals

    def counting(*args, **kwargs):
        calls.append(args[1])
        return real(*args, **kwargs)

    monkeypatch.setattr(predict_module, "fit_goals", counting)
    predictor = make(paths)
    predictor.predict("T19", "T00", TODAY)
    predictor.predict("T05", "T06", TODAY)
    assert calls == [TODAY]
    predictor.predict("T19", "T00", date(2026, 6, 2))
    assert calls == [TODAY, date(2026, 6, 2)]


def test_new_results_in_the_database_mean_a_new_fit_the_same_day(paths, monkeypatch) -> None:
    import os
    calls = []
    real = predict_module.fit_goals

    def counting(*args, **kwargs):
        calls.append(args[1])
        return real(*args, **kwargs)

    monkeypatch.setattr(predict_module, "fit_goals", counting)
    predictor = make(paths)
    predictor.predict("T19", "T00", TODAY)
    stamp = os.stat(paths.db).st_mtime_ns + 5_000_000_000    # the daily job wrote new results
    os.utime(paths.db, ns=(stamp, stamp))
    predictor.predict("T19", "T00", TODAY)
    predictor.predict("T05", "T06", TODAY)
    assert calls == [TODAY, TODAY]


def test_too_little_history_is_refused(tmp_path, league) -> None:
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    upsert_matches(conn, league.head(40), "football_data_uk",
                   datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    with pytest.raises(ValueError, match="load-history"):
        make(paths).predict("T19", "T00", TODAY)


GAMES = pd.DataFrame(
    [("2026-01-03", "A", "B", 2, 0), ("2026-01-10", "C", "A", 1, 1), ("2026-01-17", "A", "C", 0, 3),
     ("2026-01-24", "B", "A", 0, 1), ("2026-01-31", "A", "B", 4, 4), ("2026-02-07", "C", "A", 2, 0)],
    columns=["match_date", "home_team", "away_team", "home_goals", "away_goals"])


def test_last_results_are_newest_first() -> None:
    assert last_results(GAMES, "A", 5) == ["L", "D", "W", "L", "D"]
    assert last_results(GAMES, "Nobody", 5) == []


def test_venue_stats_use_only_that_venue() -> None:
    home = venue_stats(GAMES, "A", home=True, n=10)
    assert (home.games, home.scored, home.conceded, home.scored_in) == (3, 2.0, pytest.approx(7 / 3), 2)
    away = venue_stats(GAMES, "A", home=False, n=2)  # the two most recent away games
    assert (away.games, away.scored, away.conceded, away.scored_in) == (2, 0.5, 1.0, 1)
    assert venue_stats(GAMES, "Nobody", home=True, n=10).games == 0


def test_why_lines_quote_the_real_numbers(paths) -> None:
    prediction = make(paths).predict("T19", "T00", TODAY)
    reasons = [reason for card in prediction.cards for reason in card.why]
    assert any(f"{prediction.lam:.1f}" in r and f"{prediction.mu:.1f}" in r for r in reasons)
    assert any("T19 last 5" in r for r in reasons)
    assert any("before half-time" in r for r in reasons)


def test_top_three_scores_come_from_the_same_grid_and_are_never_called_tested(paths) -> None:
    write_settings(paths, verdicts={"1X2": BEATS, "over_2.5": BEATS})
    predictor = make(paths)
    prediction = predictor.predict("T19", "T00", TODAY)
    grid = predictor.grid("T19", "T00", TODAY)
    assert grid.sum() == pytest.approx(1)
    scores = next(c for c in prediction.cards if c.title == "Most likely scores").lines
    assert len(scores) == 3
    assert [s.chance for s in scores] == sorted((s.chance for s in scores), reverse=True)
    assert scores[0].chance == pytest.approx(grid[:-1, :-1].max())
    for line in scores:
        home_goals, away_goals = line.key.removeprefix("score_").split("-")
        assert line.chance == pytest.approx(grid[int(home_goals), int(away_goals)])
        assert line.label == f"T19 {home_goals}-{away_goals} T00"
        assert line.verdict == NOT_YET
    assert any("exact score" in reason for reason in next(c for c in prediction.cards if c.title == "Most likely scores").why)


def test_head_to_head_lists_past_meetings_newest_first(paths, league) -> None:
    h2h = make(paths).predict("T19", "T00", TODAY).h2h
    met = league[league["home_team"].isin(["T19", "T00"]) & league["away_team"].isin(["T19", "T00"])]
    met = met.sort_values("match_date", ascending=False)
    assert len(met) == 4  # two seasons, home and away
    assert [(m.match_date, m.home, m.away, m.home_goals, m.away_goals) for m in h2h.meetings] == [
        (r.match_date, r.home_team, r.away_team, r.home_goals, r.away_goals)
        for r in met.itertuples()]
    t19 = sum((m.home == "T19" and m.home_goals > m.away_goals)
              or (m.away == "T19" and m.away_goals > m.home_goals) for m in h2h.meetings)
    draws = sum(m.home_goals == m.away_goals for m in h2h.meetings)
    assert (h2h.home_wins, h2h.draws, h2h.away_wins) == (t19, draws, 4 - t19 - draws)
    assert not h2h.few
    assert h2h.summary.startswith(f"T19 {t19} win") and h2h.summary.endswith(f"T00 {4 - t19 - draws}")


def test_head_to_head_only_knows_meetings_before_the_day(paths) -> None:
    h2h = make(paths).predict("T19", "T00", date(2025, 8, 1)).h2h  # after season one only
    assert len(h2h.meetings) == 2 and h2h.few
    assert all(m.match_date < "2025-08-01" for m in h2h.meetings)


def test_head_to_head_shows_at_most_six_meetings() -> None:
    from fpred.predict import HeadToHead, Meeting
    assert predict_module.H2H_MEETINGS == 6
    one = Meeting("2026-01-01", "A", "B", 1, 0, "E0")
    assert HeadToHead("A", "B", (one,)).summary == "A 1 win, 0 draws, B 0"
    assert HeadToHead("B", "A", (one, one)).summary == "B 0 wins, 0 draws, A 2"


def test_head_to_head_for_teams_that_never_met_is_empty(paths) -> None:
    h2h = make(paths).predict("Promoted FC", "T00", TODAY).h2h
    assert h2h.meetings == () and h2h.few


# --- count markets (step 4) ---------------------------------------------------------------

@pytest.fixture
def stat_paths(tmp_path, league):
    from tests.synthetic import add_stats
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    upsert_matches(conn, add_stats(league), "football_data_uk",
                   datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    return paths


def make_counts(paths) -> Predictor:
    return Predictor(paths.db, paths.goals_settings("E0"), "E0", paths.count_settings("E0"))


def card(prediction, title):
    return next(c for c in prediction.cards if c.title == title)


def test_count_cards_follow_the_goal_cards(stat_paths) -> None:
    titles = [c.title for c in make_counts(stat_paths).predict("T19", "T00", TODAY).cards]
    assert titles[6:] == ["Corners", "Cards", "Shots", "Shots on target", "Goalkeeper saves",
                          "Fouls", "Red cards", "Woodwork"]


def test_ladder_lines_sit_near_60_75_and_80_and_say_what_they_mean(stat_paths) -> None:
    corners = card(make_counts(stat_paths).predict("T10", "T09", TODAY), "Corners")
    overs = [l for l in corners.lines if "_over_" in l.key]
    unders = [l for l in corners.lines if "_under_" in l.key]
    assert 1 <= len(overs) <= 3 and 1 <= len(unders) <= 3
    for line in corners.lines:
        assert 0.5 <= line.chance <= 0.9
        number = line.key.rsplit("_", 1)[1]
        assert line.label == (f"Over {number} corners" if "_over_" in line.key
                              else f"Under {number} corners")
        assert line.verdict == NOT_YET            # no count settings saved
    assert [l.chance for l in overs] == sorted(l.chance for l in overs)
    assert any(text.startswith("The model expects about") for text in corners.why)
    assert any("T10" in text for text in corners.why)


def test_a_team_that_shoots_a_lot_gets_higher_shot_lines(stat_paths) -> None:
    predictor = make_counts(stat_paths)

    def top_over(home, away) -> float:
        shots = card(predictor.predict(home, away, TODAY), "Shots")
        return max(float(l.key.rsplit("_", 1)[1]) for l in shots.lines if "_over_" in l.key)

    assert top_over("T19", "T18") > top_over("T01", "T00")


def test_red_cards_are_a_yes_and_a_no_that_add_up(stat_paths) -> None:
    reds = card(make_counts(stat_paths).predict("T10", "T09", TODAY), "Red cards")
    assert [l.key for l in reds.lines] == ["reds_over_0.5", "reds_under_0.5"]
    assert reds.lines[0].label == "A red card in the match: yes"
    assert reds.lines[0].chance + reds.lines[1].chance == pytest.approx(1)
    assert 0.02 < reds.lines[0].chance < 0.4


def test_woodwork_has_no_number_and_says_why(stat_paths) -> None:
    woodwork = card(make_counts(stat_paths).predict("T10", "T09", TODAY), "Woodwork")
    assert woodwork.lines == ()
    assert "No number" in woodwork.why[0]


def test_count_labels_come_from_the_saved_count_settings(stat_paths) -> None:
    from fpred.evaluate.counts import CountSettings, count_fingerprint, save_count_settings
    save_count_settings(CountSettings(
        competition="E0", shrinks={"corners": 20.0}, verdicts={"corners": BEATS, "cards": NOT_YET},
        tuning_seasons=["2020-21"], test_seasons=["2023-24"], created_utc="2026-11-11T00:00:00Z",
        model=count_fingerprint()), stat_paths.count_settings("E0"))
    prediction = make_counts(stat_paths).predict("T10", "T09", TODAY)
    assert {l.verdict for l in card(prediction, "Corners").lines} == {BEATS}
    assert {l.verdict for l in card(prediction, "Cards").lines} == {NOT_YET}
    assert {l.verdict for l in card(prediction, "Shots").lines} == {NOT_YET}   # not in the file


def test_counts_use_only_matches_before_today(stat_paths) -> None:
    before = card(make_counts(stat_paths).predict("T10", "T09", TODAY), "Corners")
    conn = connect(stat_paths.db)
    conn.execute(
        "INSERT INTO matches (competition, season, match_date, home_team_id, away_team_id, "
        "home_goals, away_goals, home_corners, away_corners, source, loaded_at_utc) "
        "SELECT competition, season, ?, home_team_id, away_team_id, 1, 1, 90, 90, source, "
        "loaded_at_utc FROM matches ORDER BY match_id DESC LIMIT 1", (TODAY.isoformat(),))
    conn.commit()
    conn.close()
    after = card(make_counts(stat_paths).predict("T10", "T09", TODAY), "Corners")
    assert after == before      # a match played today is not known before today


def test_no_count_cards_without_count_data(paths) -> None:
    cards = make(paths).predict("T19", "T00", TODAY).cards
    assert [c.title for c in cards][6:] == ["Not recorded", "Woodwork"]
    missing = cards[6]
    assert missing.lines == () and "corners" in missing.why[0] and "do not record" in missing.why[0]


def test_a_count_the_files_mostly_lack_is_hidden_and_the_page_says_so(tmp_path, league) -> None:
    from tests.synthetic import add_stats
    paths = get_paths(tmp_path)
    paths.ensure()
    conn = connect(paths.db)
    init_db(conn)
    patchy = add_stats(league)
    patchy.loc[patchy.index % 3 != 0, ["home_corners", "away_corners"]] = pd.NA   # 1 in 3 kept
    upsert_matches(conn, patchy, "football_data_uk", datetime(2026, 6, 1, tzinfo=timezone.utc))
    conn.close()
    cards = make_counts(paths).predict("T19", "T00", TODAY).cards
    titles = [c.title for c in cards]
    assert "Corners" in titles and "Cards" in titles and "Shots" in titles
    corners = card(make_counts(paths).predict("T19", "T00", TODAY), "Corners")
    assert corners.lines == () and "33%" in corners.why[0] and "too few" in corners.why[0]


def test_the_count_table_gives_the_same_chances_as_the_distribution_one_line_at_a_time() -> None:
    from fpred.models.counts import CountDist, ladder
    from fpred.predict import _Table
    for dist in (CountDist(10.4, None), CountDist(3.7, 6.0), CountDist(0.12, None)):
        table = _Table(dist)
        assert table.mean == dist.mean
        for line in (0.5, 2.5, 9.5, 30.5, 79.5):
            assert table.over(line) == pytest.approx(dist.over(line), abs=1e-12)
            assert table.under(line) == pytest.approx(dist.under(line), abs=1e-12)
        for direction in ("over", "under"):
            fast, slow = ladder(table, direction), ladder(dist, direction)
            assert len(fast) == len(slow)
            for a, b in zip(fast, slow):
                assert a == pytest.approx(b)


def test_count_over_gives_the_chance_at_any_line_and_matches_the_card(stat_paths) -> None:
    predictor = make_counts(stat_paths)
    corners = card(predictor.predict("T10", "T09", TODAY), "Corners")
    shown = next(l for l in corners.lines if "_over_" in l.key)
    number = float(shown.key.rsplit("_", 1)[1])
    chance, verdict = predictor.count_over("T10", "T09", "corners", number, TODAY)
    assert chance == pytest.approx(shown.chance) and verdict == shown.verdict
    lower, _ = predictor.count_over("T10", "T09", "corners", number - 2, TODAY)
    assert lower > chance                                   # a lower line is easier to beat
    assert predictor.count_over("T10", "T09", "corners", 500.5, TODAY) is None
    assert predictor.count_over("T10", "T09", "woodwork", 0.5, TODAY) is None


def test_goals_params_can_be_had_for_an_earlier_day_and_are_kept(paths) -> None:
    predictor = make(paths)
    now = predictor.goals_params(TODAY)
    before = predictor.goals_params(date(2026, 5, 4))
    assert now.as_of == TODAY and before.as_of == date(2026, 5, 4)
    assert now.attack != before.attack
    assert predictor.goals_params(date(2026, 5, 4)) is before            # kept, not refitted


# --- chances from bookmakers' prices ---------------------------------------------------------

PRICES = {"home": 1.95, "draw": 3.6, "away": 3.9, "over_2.5": 1.85, "under_2.5": 1.95}


def priced(paths, day="2026-06-03", prices=PRICES, code="E0") -> Predictor:
    return Predictor(paths.db, paths.goals_settings("E0"), "E0",
                     prices=lambda: {(code, day, "T19", "T00"): prices})


def test_a_match_with_prices_uses_them_for_every_goals_market(paths) -> None:
    write_settings(paths, calibrations={"over_2.5": Platt(a=-1.0, b=1.0, n=500, deviance_drop=9.0)})
    predictor = priced(paths)
    prediction = predictor.predict("T19", "T00", TODAY)
    by_key = lines(prediction)
    margin = 1 / 1.95 + 1 / 3.6 + 1 / 3.9
    assert by_key["home"].chance == pytest.approx(1 / 1.95 / margin, abs=0.02)
    assert by_key["over_2.5"].chance == pytest.approx(1.95 / 3.8, abs=0.02)   # not calibrated
    assert by_key["btts_yes"].verdict == BEATS and by_key["home_ah_-1.5"].verdict == BEATS
    assert all(line.verdict == NOT_YET for key, line in by_key.items() if key.startswith("score_"))
    assert "average prices point to" in prediction.cards[0].why[-1]
    grid = predictor.grid("T19", "T00", TODAY)
    assert np.tril(grid, -1).sum() == pytest.approx(by_key["home"].chance)   # the slip agrees


@pytest.mark.parametrize("other", [
    {"day": "2026-05-30"}, {"code": "E1"}, {"prices": {"home": 1.95}}, {"prices": {}},
])
def test_without_usable_prices_the_model_is_used(paths, other) -> None:
    write_settings(paths)
    plain, unusable = (p.predict("T19", "T00", TODAY) for p in (make(paths), priced(paths, **other)))
    assert lines(unusable) == lines(plain)
    assert "The model expects" in unusable.cards[0].why[-1]
