import numpy as np
import pytest

from fpred.evaluate.report import BEATS, NOT_YET
from fpred.slip import Filters, Pick, side_of, sort_slip, slip_total


def pick(key="home", chance=0.7, *, item_id=1, home="Arsenal", away="Chelsea", pinned=False,
         book_odds=None, kicked_off=False, verdict=BEATS, little_data=False,
         match_date="2026-11-21") -> Pick:
    return Pick(item_id=item_id, competition="E0", match_date=match_date, home=home, away=away,
                key=key, label=f"{key} label", pinned=pinned, book_odds=book_odds, chance=chance,
                verdict=verdict, little_data=little_data, kicked_off=kicked_off)


def test_side_of_a_selection() -> None:
    for key in ("home", "1X", "home_over_0.5", "home_ah_-1.5", "ht_home", "home_any_half_over_2.5"):
        assert side_of(key) == "home", key
    for key in ("away", "X2", "away_over_0.5", "away_ah_+1.5", "ht_away"):
        assert side_of(key) == "away", key
    for key in ("draw", "12", "over_2.5", "btts_yes", "ht_draw", "score_2-1", "h1_over_1.5"):
        assert side_of(key) is None, key


def test_filters_are_cleaned_from_what_was_typed() -> None:
    assert Filters.clean("75", "1.4", "3", "home") == Filters(75, 1.4, 3.0, "home")
    assert Filters.clean("70", "abc", "", "sideways") == Filters()        # nonsense = no filter
    assert Filters.clean("0", "3", "1.4", "all") == Filters(0, 1.4, 3.0)  # swapped range is fixed
    assert Filters.clean("60", "0.5", "-2", "away") == Filters(60, None, None, "away")


def test_with_no_filters_everything_stays() -> None:
    slip = sort_slip([pick(item_id=1), pick("over_2.5", 0.4, item_id=2)], Filters())
    assert [p.item_id for p, _ in slip.kept] == [1, 2] and slip.removed == []


def test_a_selection_below_the_confidence_level_is_removed_with_the_reason() -> None:
    slip = sort_slip([pick(chance=0.68, item_id=1), pick(chance=0.75, item_id=2)], Filters(level=75))
    assert [p.item_id for p, _ in slip.kept] == [2]
    assert [(p.item_id, why) for p, why in slip.removed] == [(1, "below your 75% level (68%)")]


def test_odds_range_uses_typed_odds_and_falls_back_to_fair_odds() -> None:
    filters = Filters(odds_min=1.4, odds_max=3.0)
    slip = sort_slip([pick(chance=0.8, item_id=1),                  # fair odds 1.25: out
                      pick(chance=0.8, item_id=2, book_odds=1.5),   # typed 1.50: in
                      pick(chance=0.5, item_id=3, book_odds=3.4),   # typed 3.40: out
                      pick(chance=0.5, item_id=4)], filters)        # fair odds 2.00: in
    assert [p.item_id for p, _ in slip.kept] == [2, 4]
    assert dict((p.item_id, why) for p, why in slip.removed) == {
        1: "odds 1.25 outside 1.40 to 3.00 (fair odds: no bookmaker odds typed)",
        3: "odds 3.40 outside 1.40 to 3.00"}


def test_a_one_sided_odds_range() -> None:
    low = sort_slip([pick(chance=0.8)], Filters(odds_min=1.4)).removed[0][1]
    high = sort_slip([pick(chance=0.2, book_odds=5.0)], Filters(odds_max=3.0)).removed[0][1]
    assert low == "odds 1.25 below your minimum 1.40 (fair odds: no bookmaker odds typed)"
    assert high == "odds 5.00 above your maximum 3.00"


def test_home_or_away_only() -> None:
    picks = [pick("home", item_id=1), pick("away", item_id=2), pick("over_2.5", item_id=3)]
    home_only = sort_slip(picks, Filters(side="home"))
    assert [p.item_id for p, _ in home_only.kept] == [1]
    assert dict((p.item_id, why) for p, why in home_only.removed) == {
        2: "away side, and you chose home only",
        3: "no home or away side, and you chose home only"}
    assert [p.item_id for p, _ in sort_slip(picks, Filters(side="away")).kept] == [2]


def test_a_pinned_selection_survives_every_filter_and_shows_what_it_failed() -> None:
    slip = sort_slip([pick("away", 0.3, pinned=True)], Filters(level=80, odds_max=2.0, side="home"))
    assert slip.removed == []
    (kept, failed), = slip.kept
    assert kept.pinned and failed == ["below your 80% level (30%)",
                                      "odds 3.33 above your maximum 2.00 "
                                      "(fair odds: no bookmaker odds typed)",
                                      "away side, and you chose home only"]


def test_a_match_that_has_kicked_off_is_removed_even_if_pinned() -> None:
    slip = sort_slip([pick(pinned=True, kicked_off=True)], Filters())
    assert slip.kept == [] and slip.removed[0][1] == "the match has kicked off"


def test_a_selection_without_a_prediction_is_removed() -> None:
    slip = sort_slip([pick(chance=None, pinned=True)], Filters())
    assert slip.removed[0][1] == "no prediction for this match right now"


def test_the_slip_counts_its_warnings() -> None:
    slip = sort_slip([pick(item_id=1, verdict=NOT_YET), pick(item_id=2, little_data=True),
                      pick(item_id=3, verdict=NOT_YET, little_data=True)], Filters())
    assert (slip.not_reliable, slip.little_data) == (2, 2)


# --- the chance that the whole slip wins ------------------------------------------------

def grid() -> np.ndarray:
    """A 3x3 score grid (0, 1, 2+ goals each) with easy numbers."""
    g = np.array([[0.10, 0.10, 0.05], [0.15, 0.20, 0.05], [0.20, 0.10, 0.05]])
    return g / g.sum()


def test_selections_from_different_matches_multiply() -> None:
    picks = [pick(chance=0.5, item_id=1), pick(chance=0.4, item_id=2, home="Leeds", away="Hull")]
    total = slip_total(picks, lambda p: grid())
    assert total.chance == pytest.approx(0.2)
    assert not total.approximate and not total.impossible


def test_goal_selections_in_the_same_match_are_priced_together() -> None:
    g = grid()
    picks = [pick("home", 0.45, item_id=1), pick("btts_yes", 0.4, item_id=2)]
    total = slip_total(picks, lambda p: g)
    assert total.chance == pytest.approx(g[2, 1])  # home win with both scoring: only 2+ v 1
    assert total.chance != pytest.approx(0.45 * 0.4)
    assert not total.approximate


def test_selections_that_cannot_both_win_make_the_slip_impossible() -> None:
    total = slip_total([pick("home", 0.45, item_id=1), pick("away", 0.25, item_id=2)],
                       lambda p: grid())
    assert total.impossible and total.chance == 0


def test_a_half_market_with_a_goal_market_in_the_same_match_is_multiplied_and_approximate() -> None:
    g = grid()
    picks = [pick("home", 0.45, item_id=1), pick("ht_draw", 0.4, item_id=2)]
    total = slip_total(picks, lambda p: g)
    assert total.approximate
    assert total.chance == pytest.approx(float(g[np.tril_indices(3, -1)].sum()) * 0.4)


def test_an_empty_slip_has_no_chance_to_show() -> None:
    assert slip_total([], lambda p: grid()).chance is None


# --- count markets on the slip (step 4) ---------------------------------------------------

def test_two_lines_on_the_same_count_in_one_match_are_priced_exactly() -> None:
    between = slip_total([pick("corners_over_8.5", 0.8, item_id=1),
                          pick("corners_under_12.5", 0.7, item_id=2)], lambda p: grid())
    assert between.chance == pytest.approx(0.5)       # over 8.5 and under 12.5 = 9 to 12
    assert not between.approximate and not between.impossible
    both_over = slip_total([pick("corners_over_8.5", 0.8, item_id=1),
                            pick("corners_over_10.5", 0.55, item_id=2)], lambda p: grid())
    assert both_over.chance == pytest.approx(0.55)    # the higher line decides


def test_count_lines_that_cannot_both_win_make_the_slip_impossible() -> None:
    total = slip_total([pick("corners_over_10.5", 0.45, item_id=1),
                        pick("corners_under_10.5", 0.55, item_id=2)], lambda p: grid())
    assert total.impossible and total.chance == 0


def test_different_counts_or_a_count_with_goals_are_multiplied_and_approximate() -> None:
    mixed = slip_total([pick("corners_over_8.5", 0.8, item_id=1),
                        pick("cards_over_3.5", 0.6, item_id=2)], lambda p: grid())
    assert mixed.chance == pytest.approx(0.48) and mixed.approximate
    with_goals = slip_total([pick("home", 0.45, item_id=1),
                             pick("shots_under_27.5", 0.6, item_id=2)], lambda p: grid())
    assert with_goals.chance == pytest.approx(0.27) and with_goals.approximate


def test_count_lines_have_no_home_or_away_side() -> None:
    for key in ("corners_over_8.5", "sot_under_9.5", "reds_over_0.5", "saves_over_5.5"):
        assert side_of(key) is None, key


# --- split and join (spec 10.6) ------------------------------------------------------------

def test_split_deals_matches_into_parts_and_keeps_one_match_together() -> None:
    from fpred.slip import split_slip
    picks = [pick(chance=0.9, item_id=1, home="A"), pick(chance=0.8, item_id=2, home="B"),
             pick(chance=0.7, item_id=3, home="C"), pick(chance=0.6, item_id=4, home="D"),
             pick("over_2.5", 0.5, item_id=5, home="D")]
    parts = split_slip(picks, 2)
    ids = [sorted(p.item_id for p in part) for part in parts]
    assert ids == [[1, 4, 5], [2, 3]]          # strongest first, dealt out and back (1, 2 | 2, 1)
    assert split_slip(picks, 9) == [[p] if p.item_id < 4 else [picks[3], picks[4]]
                                    for p in picks[:4]]      # never more parts than matches
    assert split_slip([], 2) == [] and len(split_slip(picks, 0)) == 1


def test_pasted_slip_text_is_matched_to_open_fixtures() -> None:
    from fpred.slip import match_slip_text
    fixtures = [{"home_team": "Arsenal", "away_team": "Chelsea"},
                {"home_team": "Leeds", "away_team": "Hull"}]
    text = ("Arsenal v Chelsea: Both teams score: yes\n\n"
            "  leeds v hull: Leeds win  \n"
            "Nowhere v Noclub: Draw\nnot a slip line\n")
    found, unknown = match_slip_text(text, fixtures)
    assert found == [(fixtures[0], "Both teams score: yes"), (fixtures[1], "Leeds win")]
    assert unknown == ["Nowhere v Noclub: Draw", "not a slip line"]
