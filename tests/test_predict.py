from datetime import date, datetime, timezone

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
        "Most likely scores"]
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
    scores = prediction.cards[-1].lines
    assert len(scores) == 3
    assert [s.chance for s in scores] == sorted((s.chance for s in scores), reverse=True)
    assert scores[0].chance == pytest.approx(grid[:-1, :-1].max())
    for line in scores:
        home_goals, away_goals = line.key.removeprefix("score_").split("-")
        assert line.chance == pytest.approx(grid[int(home_goals), int(away_goals)])
        assert line.label == f"T19 {home_goals}-{away_goals} T00"
        assert line.verdict == NOT_YET
    assert any("exact score" in reason for reason in prediction.cards[-1].why)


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
