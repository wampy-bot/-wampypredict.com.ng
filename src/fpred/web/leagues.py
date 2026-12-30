"""The league pages (spec 10.7, step 8a): the list of leagues and one page per league with its
table, fixtures, results, stats and streaks.

Every table comes from ``fpred.research`` through the day's cache, so it is worked out once and
reused. ``add_routes`` hangs the pages on the app; ``ctx`` carries the helpers ``create_app``
already has.
"""

from __future__ import annotations

from datetime import date, timedelta
from math import prod
from types import SimpleNamespace
from typing import NamedTuple
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import Response

from fpred.db import owner as store
from fpred.leagues import LEAGUES
from fpred.predict import MatchPrediction
from fpred.report_card import FEW
from fpred.research.cache import Research
from fpred.research.data import VENUES, WINDOW_NAMES
from fpred.research.form import GOALS_GAP, LAST, POINTS_GAP, form_checks, window_start
from fpred.research.ratings import team_ratings
from fpred.research.referees import REFEREE_LEAGUES
from fpred.research.streaks import STREAKS, Streak
from fpred.research.tables import sort_stats
from fpred.sources.base import SourceError
from fpred.top import TOP_MARKETS, day_best, recent_record, top_picks

TABS: dict[str, str] = {"table": "Table", "fixtures": "Fixtures", "results": "Results",
                        "stats": "Stats", "streaks": "Streaks"}
STREAK_VENUES: dict[str, str] = {"all": "Overall", "home": "Home only", "away": "Away only"}
STREAK_LENGTHS: tuple[int, ...] = (2, 3, 4, 5, 6, 8, 10)
MAX_STREAK_ROWS = 300
RECENT_RESULTS = 30
_RESULT_KEYS = ("home", "draw", "away")
# (field, header, kind): kind "share" shows a whole-number percent, "rate" one decimal
STAT_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("games", "P", "int"), ("goals_for", "GF", "rate"), ("goals_against", "GA", "rate"),
    ("btts", "BTTS", "share"), ("over25", "Over 2.5", "share"),
    ("corners_for", "Corners for", "rate"), ("corners_against", "Corners against", "rate"),
    ("yellows_for", "Yellows", "rate"), ("fouls_for", "Fouls", "rate"),
    ("clean_sheets", "Clean sheets", "share"), ("failed_to_score", "Failed to score", "share"),
)
# research tables: name -> (title, default sort, columns)
RESEARCH_TABLES: dict[str, tuple[str, str, tuple[tuple[str, str, str], ...]]] = {
    "btts": ("Both teams to score", "btts", (
        ("games", "P", "int"), ("btts", "BTTS", "share"),
        ("failed_to_score", "Failed to score", "share"),
        ("clean_sheets", "Clean sheets", "share"), ("goals_for", "GF", "rate"),
        ("goals_against", "GA", "rate"))),
    "goals": ("Goals", "over25", (
        ("games", "P", "int"), ("avg_goals", "Goals a game", "rate"),
        ("over15", "Over 1.5", "share"), ("over25", "Over 2.5", "share"),
        ("over35", "Over 3.5", "share"))),
    "corners": ("Corners", "corners_total", (
        ("games", "P", "int"), ("corners_for", "Corners for", "rate"),
        ("corners_against", "Corners against", "rate"), ("corners_total", "Total", "rate"),
        ("corners_over95", "Over 9.5", "share"))),
    "cards": ("Cards", "cards_total", (
        ("games", "P", "int"), ("yellows_for", "Yellows", "rate"),
        ("reds_for", "Reds", "rate2"), ("fouls_for", "Fouls", "rate"),
        ("cards_total", "Cards in game", "rate"))),
}
REFEREE_WINDOWS: dict[str, str] = {"3y": "Last 3 seasons", "season": "This season"}
REFEREE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("games", "Games", "int"), ("yellows", "Yellows", "rate"), ("reds", "Reds", "rate2"),
    ("fouls", "Fouls", "rate"), ("home_wins", "Home wins", "share"))
RATING_WEEKS = 4
_NO_DATA = ("This needs the results database on the PC, and it was not found or has no matches "
            "for this league. Run: uv run fpred load-history")


def team_path(competition: str, team: str) -> str:
    return f"/team/{quote(competition, safe='')}/{quote(team, safe='')}"


class MainPick(NamedTuple):
    label: str
    chance: float
    key: str            # "home", "draw" or "away"
    verdict: str = ""

    @property
    def side(self) -> str:
        return {"home": "Home", "draw": "Draw", "away": "Away"}[self.key]


def _result_lines(prediction: MatchPrediction | None) -> list:
    if prediction is None:
        return []
    return [line for card in prediction.cards if card.title == "Match result"
            for line in card.lines if line.key in _RESULT_KEYS]


def main_pick(prediction: MatchPrediction | None) -> MainPick | None:
    """The likeliest of home win, draw and away win."""
    lines = _result_lines(prediction)
    if not lines:
        return None
    best = max(lines, key=lambda line: line.chance)
    return MainPick(best.label, best.chance, best.key, best.verdict)


def result_chances(prediction: MatchPrediction | None) -> dict[str, float] | None:
    """Home win, draw and away win chances, for the bar on each game; None if any is missing."""
    chances = {line.key: line.chance for line in _result_lines(prediction)}
    return chances if set(chances) == set(_RESULT_KEYS) else None


def cached_prediction(found: Research | None, predictors, code: str, home: str, away: str,
                      today: date) -> MatchPrediction | None:
    """Today's prediction for a match, kept with the day's tables so lists stay fast."""
    def work() -> MatchPrediction | None:
        try:
            return predictors[code].predict(home, away, today)
        except (ValueError, KeyError):
            return None
    return work() if found is None else found.memo(("prediction", code, home, away), work)


def annotate_fixtures(found: Research | None, predictors, rows: list[dict],
                      today: date) -> list[tuple[dict, MatchPrediction]]:
    """Add each fixture's form boxes (this season, newest first), our main pick and the
    home, draw and away chances. Returns the games still to start that have a prediction."""
    forms: dict[str, dict[str, tuple[str, ...]]] = {}
    predicted = []
    for r in rows:
        code = r["competition"]
        if found is not None and code not in forms:
            forms[code] = {line.team: line.form for line in found.table(code)}
        r["home_form"] = forms.get(code, {}).get(r["home_team"], ())
        r["away_form"] = forms.get(code, {}).get(r["away_team"], ())
        prediction = None if r["started"] else cached_prediction(
            found, predictors, code, r["home_team"], r["away_team"], today)
        r["pick"] = main_pick(prediction)
        r["chances"] = result_chances(prediction)
        if prediction is not None:
            predicted.append((r, prediction))
    return predicted


def link_maker(base: str, current: dict[str, str]):
    """``link(**changes)``: this page's address with some query values changed."""
    def link(**changes: str) -> str:
        values = {**current, **changes}
        query = urlencode({k: v for k, v in values.items() if v})
        return f"{base}?{query}" if query else base
    return link


def add_routes(app: FastAPI, ctx: SimpleNamespace) -> None:
    page, go, message = ctx.page, ctx.go, ctx.message

    def research() -> Research | None:
        return ctx.research.get(ctx.today()) if ctx.research is not None else None

    def week_rows() -> list[dict]:
        try:
            rows, _ = ctx.week()
        except SourceError:
            return []
        return rows

    def predict(code: str, home: str, away: str) -> MatchPrediction | None:
        return cached_prediction(research(), ctx.predictors, code, home, away, ctx.today())

    def next_matches() -> dict[tuple[str, str], dict]:
        """Each team's next game that has not started, from the fixture list."""
        out: dict[tuple[str, str], dict] = {}
        for r in week_rows():
            if r["started"]:
                continue
            path = ctx.match_path(r["competition"], r["home_team"], r["away_team"],
                                  r["match_date"])
            for team, opponent, where in ((r["home_team"], r["away_team"], "home"),
                                          (r["away_team"], r["home_team"], "away")):
                out.setdefault((r["competition"], team), {
                    "opponent": opponent, "where": where, "date": r["match_date"],
                    "time": r["time"], "path": path})
        return out

    def streak_rows(found: Research, codes: list[str], venue: str, minimum: int,
                    kind: str = "all") -> list[tuple[Streak, dict | None]]:
        upcoming = next_matches()
        kept = [s for s in found.streaks(codes, venue)
                if s.length >= minimum and (kind == "all" or s.kind == kind)]
        return [(s, upcoming.get((s.competition, s.team))) for s in kept[:MAX_STREAK_ROWS]]

    @app.get("/streaks")
    def streaks(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        q = request.query_params
        league_code = q.get("league") if q.get("league") in LEAGUES else "all"
        kind = q.get("kind") if q.get("kind") in STREAKS else "all"
        venue = q.get("venue") if q.get("venue") in STREAK_VENUES else "all"
        minimum = int(q["min"]) if q.get("min", "").isdigit() else 3
        minimum = max(1, min(minimum, 38))
        current = {"league": league_code, "kind": kind, "venue": venue, "min": str(minimum)}
        found = research()
        rows = []
        if found is not None:
            codes = list(LEAGUES) if league_code == "all" else [league_code]
            rows = streak_rows(found, codes, venue, minimum, kind)
        return page("streaks.html", nav="leagues", ready=found is not None, rows=rows,
                    league=league_code, leagues=LEAGUES, kind=kind,
                    kinds={k: v[0] for k, v in STREAKS.items()}, venue=venue,
                    venues=STREAK_VENUES, minimum=minimum, lengths=STREAK_LENGTHS,
                    link=link_maker("/streaks", current), no_data=_NO_DATA,
                    capped=len(rows) >= MAX_STREAK_ROWS)

    @app.get("/referees")
    def referees(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        q = request.query_params
        league_code = q.get("league") if q.get("league") in REFEREE_LEAGUES else "all"
        window = q.get("window") if q.get("window") in REFEREE_WINDOWS else "3y"
        fields = {field for field, _, _ in REFEREE_COLUMNS}
        sort = q.get("sort") if q.get("sort") in fields else "games"
        order = "asc" if q.get("order") == "asc" else "desc"
        current = {"league": league_code, "window": window, "sort": sort, "order": order}
        found = research()
        rows = []
        if found is not None:
            codes = REFEREE_LEAGUES if league_code == "all" else (league_code,)
            rows = sorted(found.referees(codes, window), key=lambda r: r.name)
            rows.sort(key=lambda r: getattr(r, sort) if getattr(r, sort) is not None else -1,
                      reverse=order == "desc")
        return page("referees.html", nav="leagues", ready=found is not None, rows=rows,
                    league=league_code, leagues={c: LEAGUES[c] for c in REFEREE_LEAGUES},
                    window=window, windows=REFEREE_WINDOWS, columns=REFEREE_COLUMNS, sort=sort,
                    order=order, link=link_maker("/referees", current), no_data=_NO_DATA)

    @app.get("/team/{code}/{team}")
    def team_page(request: Request, code: str, team: str) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        found = research()
        summary = found.team(code, team) if found is not None and code in LEAGUES else None
        if summary is None:
            return message(404, "Team", f"No results stored this season for {team} in that "
                                        "league.")
        upcoming = [r for r in week_rows() if r["competition"] == code and not r["started"]
                    and team in (r["home_team"], r["away_team"])][:3]
        for r in upcoming:
            r["pick"] = main_pick(predict(code, r["home_team"], r["away_team"]))
            r["path"] = ctx.match_path(code, r["home_team"], r["away_team"], r["match_date"])
        return page("team.html", nav="leagues", s=summary, code=code,
                    league_name=LEAGUES[code], upcoming=upcoming,
                    venues={"all": "", "home": " (home only)", "away": " (away only)"})

    @app.get("/ratings")
    def ratings(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        code = request.query_params.get("league")
        code = code if code in LEAGUES else next(iter(LEAGUES))
        found = research()
        rows, problem = [], None
        predictor = ctx.predictors.get(code)
        if found is None or found.season(code) is None:
            problem = _NO_DATA
        elif predictor is None or not hasattr(predictor, "goals_params"):
            problem = "No ratings for this league: the model is not set up for it."
        else:
            teams = [line.team for line in found.table(code)]

            def work() -> list:
                today = ctx.today()
                now = predictor.goals_params(today)
                try:
                    before = predictor.goals_params(today - timedelta(weeks=RATING_WEEKS))
                except ValueError:
                    before = None
                return team_ratings(now, before, teams)
            try:
                rows = found.memo(("ratings", code), work)
            except ValueError as exc:
                problem = f"No ratings yet: {exc}."
        return page("ratings.html", nav="leagues", code=code, leagues=LEAGUES, rows=rows,
                    problem=problem, weeks=RATING_WEEKS)

    @app.get("/top")
    def top(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        found = research()
        games = []
        for r in week_rows():
            if r["started"]:
                continue
            prediction = cached_prediction(found, ctx.predictors, r["competition"],
                                           r["home_team"], r["away_team"], ctx.today())
            if prediction is not None:
                games.append((r, prediction))
        lists = {market: top_picks(games, market) for market in TOP_MARKETS}
        best = day_best(games, n=len(games))
        # the first day with a pick: bookmakers' prices, our better source, only list near match day
        first = min((p.match_date for p in best), default="")
        best = [p for p in best if p.match_date == first]
        week_ago, yesterday = ((ctx.today() - timedelta(days=n)).isoformat() for n in (7, 1))
        with ctx.owner() as conn:
            frozen = store.frozen(conn, week_ago, yesterday)
        return page("top.html", nav="leagues", lists=lists, titles=TOP_MARKETS,
                    games=len(games), match_path=ctx.match_path, best=best,
                    is_today=first == ctx.today().isoformat(), few=FEW,
                    combos=[(name, best[:n], prod(p.chance for p in best[:n]))
                            for name, n in (("Double", 2), ("Treble", 3)) if len(best) >= n],
                    record=recent_record(frozen, ctx.results(week_ago, yesterday)))

    @app.get("/hotcold")
    def hot_and_cold(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        league_code = request.query_params.get("league")
        league_code = league_code if league_code in LEAGUES else "all"
        found = research()
        checks, missing = [], []
        for code in (list(LEAGUES) if league_code == "all" else [league_code]):
            predictor = ctx.predictors.get(code)
            if found is None or found.season(code) is None or predictor is None \
                    or not hasattr(predictor, "goals_params"):
                missing.append(code)
                continue

            def work(code: str = code, predictor=predictor) -> list:
                rows = found.season_rows(code)
                start = window_start(rows)
                return [] if start is None else form_checks(rows, predictor.goals_params(start))
            try:
                checks.extend(found.memo(("form", code), work))
            except ValueError:
                missing.append(code)
        hot = sorted((c for c in checks if c.heat == "hot"), key=lambda c: -c.points_gap)
        cold = sorted((c for c in checks if c.heat == "cold"), key=lambda c: c.points_gap)
        return page("hotcold.html", nav="leagues", hot=hot, cold=cold, league=league_code,
                    leagues=LEAGUES, missing=[LEAGUES[c] for c in missing], last=LAST,
                    points_gap=POINTS_GAP, goals_gap=GOALS_GAP, checked=len(checks))

    @app.get("/leagues")
    def leagues(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        found = research()
        if found is None or found.matches.empty:
            return page("leagues.html", nav="leagues", ready=False, message_text=_NO_DATA)
        upcoming = week_rows()
        items = []
        for code in LEAGUES:
            table = found.table(code)
            items.append({
                "code": code, "league_name": LEAGUES[code], "season": found.season(code),
                "leader": table[0] if table else None,
                "open": sum(1 for r in upcoming if r["competition"] == code and not r["started"])})
        return page("leagues.html", nav="leagues", ready=True, items=items)

    @app.get("/league/{code}")
    def league(request: Request, code: str) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        if code not in LEAGUES:
            return message(404, "League", "This app does not cover that league.")
        found = research()
        q = request.query_params
        tab = q.get("tab") if q.get("tab") in TABS else "table"
        venue = q.get("venue") if q.get("venue") in VENUES else "all"
        window = q.get("window") if q.get("window") in WINDOW_NAMES else "season"
        sort, order = q.get("sort", ""), "asc" if q.get("order") == "asc" else "desc"
        current = {"tab": tab, "venue": venue, "window": window, "sort": sort, "order": order}
        context: dict[str, object] = {
            "code": code, "league_name": LEAGUES[code], "tab": tab, "tabs": TABS,
            "venue": venue, "venues": VENUES, "window": window, "windows": WINDOW_NAMES,
            "link": link_maker(f"/league/{quote(code)}", current), "team_path": team_path,
            "ready": found is not None and found.season(code) is not None,
            "season": found.season(code) if found is not None else None, "no_data": _NO_DATA}
        if context["ready"] and found is not None:
            if tab == "table":
                context["table"] = found.table(code, venue)
            elif tab == "stats":
                stats = found.stats([code], venue, window)
                context.update(stats=sort_stats(stats, sort or "team", order == "desc"),
                               columns=STAT_COLUMNS, sort=sort, order=order)
            elif tab == "results":
                context["results"] = recent_results(found, code)
            elif tab == "streaks":
                context["rows"] = streak_rows(found, [code], "all", 3)
        if tab == "fixtures":
            fixtures = [r for r in week_rows() if r["competition"] == code]
            for r in fixtures:
                r["pick"] = None if r["started"] else main_pick(
                    predict(code, r["home_team"], r["away_team"]))
                r["path"] = ctx.match_path(code, r["home_team"], r["away_team"],
                                           r["match_date"])
            context["fixtures"] = fixtures
        return page("league.html", nav="leagues", **context)

    @app.get("/research")
    def research_tables(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        q = request.query_params
        table = q.get("table") if q.get("table") in RESEARCH_TABLES else "btts"
        league_code = q.get("league") if q.get("league") in LEAGUES else "all"
        window = q.get("window") if q.get("window") in WINDOW_NAMES else "season"
        title, default_sort, columns = RESEARCH_TABLES[table]
        fields = {field for field, _, _ in columns}
        sort = q.get("sort") if q.get("sort") in fields else default_sort
        order = "asc" if q.get("order") == "asc" else "desc"
        current = {"table": table, "league": league_code, "window": window, "sort": sort,
                   "order": order}
        found = research()
        context: dict[str, object] = {
            "tables": {k: v[0] for k, v in RESEARCH_TABLES.items()}, "table": table,
            "title": title, "columns": columns, "league": league_code, "leagues": LEAGUES,
            "window": window, "windows": WINDOW_NAMES, "sort": sort, "order": order,
            "link": link_maker("/research", current), "ready": found is not None,
            "no_data": _NO_DATA}
        if found is not None:
            codes = list(LEAGUES) if league_code == "all" else [league_code]
            context["stats"] = sort_stats(found.stats(codes, "all", window), sort,
                                          order == "desc")
        return page("research.html", nav="leagues", **context)

    def recent_results(found: Research, code: str) -> list[dict]:
        """The season's newest results, with our frozen pick where there was one."""
        matches = found.season_matches(code).iloc[::-1][:RECENT_RESULTS]
        with ctx.owner() as conn:
            frozen = [r for r in store.frozen(conn)
                      if r["competition"] == code and r["key"] in _RESULT_KEYS]
        picks: dict[tuple[str, str, str], tuple[str, str, float]] = {}
        for r in frozen:
            match = (r["match_date"], r["home"], r["away"])
            if match not in picks or r["chance"] > picks[match][2]:
                picks[match] = (r["key"], r["label"], float(r["chance"]))
        out = []
        for m in matches.itertuples():
            hg, ag = int(m.home_goals), int(m.away_goals)
            outcome = "home" if hg > ag else "draw" if hg == ag else "away"
            pick = picks.get((m.match_date, m.home_team, m.away_team))
            out.append({"date": m.match_date, "home": m.home_team, "away": m.away_team,
                        "score": f"{hg}-{ag}",
                        "pick": None if pick is None else {
                            "label": pick[1], "chance": pick[2], "hit": pick[0] == outcome}})
        return out
