"""Quick slip (spec 10.6): which lines the app picks for each style."""

from fpred.evaluate.report import BEATS, NOT_YET
from fpred.quick import TOO_SHORT, Candidate, quick_slip


def cand(home: str, key: str, chance: float, odds: float | None = None,
         verdict: str = BEATS) -> Candidate:
    return Candidate("E0", "2026-06-06", None, home, f"{home}-away", "Match result", key,
                     f"{key} label", chance, verdict, False, odds)


POOL = [
    cand("A", "home", 0.70), cand("A", "1X", 0.85),
    cand("B", "home", 0.55, odds=2.40),            # +32%: value
    cand("C", "home", 0.62), cand("C", "1X", 0.95),  # 95% is too short to be worth typing in
    cand("D", "home", 0.45, odds=2.60),            # +17%: value
    cand("E", "home", 0.58, odds=1.80),            # +4%: inside the margin, not value
]


def names(slip) -> list[tuple[str, str]]:
    return [(p.home, p.key) for p in slip.picks]


def test_most_confident_takes_one_line_a_match_highest_chance_first() -> None:
    slip = quick_slip(POOL, 3, "confident")
    assert names(slip) == [("A", "1X"), ("C", "home"), ("E", "home")]
    assert all(p.chance <= TOO_SHORT for p in slip.picks)
    assert not slip.notes


def test_best_value_takes_only_flagged_lines_and_says_when_it_runs_short() -> None:
    slip = quick_slip(POOL, 3, "value")
    assert names(slip) == [("B", "home"), ("D", "home")]
    assert any("2 of the 3" in note for note in slip.notes)


def test_value_needs_a_tested_market() -> None:
    untested = [cand("B", "home", 0.55, odds=2.40, verdict=NOT_YET)]
    slip = quick_slip(untested, 1, "value")
    assert slip.picks == () and slip.notes


def test_mix_takes_turns_between_value_and_confidence() -> None:
    slip = quick_slip(POOL, 4, "mix")
    assert names(slip) == [("B", "home"), ("A", "1X"), ("D", "home"), ("C", "home")]


def test_bankers_are_kept_and_the_rest_is_filled_from_other_matches() -> None:
    banker = cand("C", "away", 0.20)
    slip = quick_slip(POOL, 3, "bankers", bankers=[banker])
    assert names(slip) == [("C", "away"), ("A", "1X"), ("E", "home")]
    none = quick_slip(POOL, 2, "bankers")
    assert names(none) == [("A", "1X"), ("C", "home")]
    assert any("pinned" in note for note in none.notes)


def test_an_unknown_style_and_a_silly_number_fall_back_to_something_sensible() -> None:
    assert names(quick_slip(POOL, 2, "nonsense")) == [("A", "1X"), ("C", "home")]
    assert len(quick_slip(POOL, 0, "confident").picks) == 1
    assert quick_slip([], 3, "confident").picks == ()
