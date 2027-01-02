"""Quick slip, booking codes, the Tools page and the same-match builder (spec 10.6).

``add_routes`` hangs these pages on the app; ``ctx`` carries the helpers ``create_app`` already
has (PIN check, this week's fixtures, the owner's database, today's chances for slip lines).
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from fpred import calc
from fpred.booking import SITES, BookingError, market_of
from fpred.db import owner as store
from fpred.db.connection import connect
from fpred.evaluate.report import BEATS
from fpred.facts import compare_teams, league_teams, league_trends
from fpred.leagues import LEAGUES
from fpred.quick import (
    DEFAULT_GAMES,
    DEFAULT_MARKETS,
    MARKETS,
    MAX_GAMES,
    STYLES,
    Candidate,
    quick_slip,
)
from fpred.slip import Pick, match_slip_text, slip_total, sort_slip, split_slip
from fpred.sources.base import SourceError
from fpred.top import day_best
from fpred.value import judge_value
from fpred.web import guests

MAX_PARTS = 4
CODE_ODDS = ("2", "5", "10", "20")   # the total odds a visitor can ask for
CODE_LIST = 20                       # strongest picks offered for a code
MAX_JOIN_TEXT = 8000
TOOLS = (
    ("Slips", (
        ("split", "Split", "One slip into two or more smaller ones"),
        ("join", "Join", "Paste copied slips into one"))),
    ("Calculators", (
        ("odds", "Odds converter", "Decimal, fractional, American, chance"),
        ("returns", "Returns", "What a stake pays back"),
        ("hedge", "Hedge", "Cover the other side of a bet"),
        ("dutching", "Dutching", "Split a stake over several outcomes"),
        ("stake", "Stake size", "Quarter-Kelly, capped, tested markets only"))),
    ("Analysis", (
        ("compare", "Compare two teams", "Recent numbers side by side"),
        ("trends", "Trends by league", "This season so far, as facts"))),
)
CALCULATORS = {"odds": "Odds converter", "returns": "Returns", "hedge": "Hedge",
               "dutching": "Dutching"}


def _as_pick(c: Candidate, item_id: int, pinned: bool = False) -> Pick:
    return Pick(item_id=item_id, competition=c.competition, match_date=c.match_date, home=c.home,
                away=c.away, key=c.key, label=c.label, pinned=pinned, book_odds=c.odds,
                chance=c.chance, verdict=c.verdict, little_data=c.little_data, kicked_off=False)


def _one_in(total) -> int | None:
    if total.chance and not total.impossible and total.chance <= 0.5:
        return round(1 / total.chance)
    return None


def add_routes(app: FastAPI, ctx: SimpleNamespace) -> None:
    page, go, message = ctx.page, ctx.go, ctx.message

    async def lists_of(request: Request) -> dict[str, list[str]]:
        return parse_qs((await request.body()).decode("utf-8", "replace"),
                        keep_blank_values=True)

    def grid_for(pick: Pick):
        return ctx.predictors[pick.competition].grid(pick.home, pick.away, ctx.today())

    def kept_picks() -> list[Pick]:
        with ctx.slip_db() as conn:
            rows, filters = store.picks(conn), store.load_filters(conn)
        return [p for p, _ in sort_slip(ctx.todays_picks(rows), filters).kept]

    @contextmanager
    def football() -> Iterator[sqlite3.Connection | None]:
        if ctx.football_db is None or not ctx.football_db.exists():
            yield None
            return
        conn = connect(ctx.football_db)
        try:
            yield conn
        finally:
            conn.close()

    # --- Quick slip ----------------------------------------------------------------------

    def quick_choices(get, get_list, rows: list[dict]) -> dict:
        """What the owner asked for, cleaned. ``get`` reads one value, ``get_list`` many."""
        tabs, tab, day_rows = ctx.select_day(rows, get("day"))
        codes = [c for c in ctx.predictors if any(r["competition"] == c for r in rows)]
        leagues = [c for c in get_list("league") if c in codes] or codes
        markets = [m for m in get_list("market") if m in MARKETS] or list(DEFAULT_MARKETS)
        try:
            games = max(1, min(int(get("games") or DEFAULT_GAMES), MAX_GAMES))
        except ValueError:
            games = DEFAULT_GAMES
        style = get("style") if get("style") in STYLES else "confident"
        return {"tabs": tabs, "tab": tab, "rows": day_rows, "codes": codes, "leagues": leagues,
                "markets": markets, "games": games, "style": style}

    def build_quick(choice: dict, tested_only: bool) -> dict:
        prices = ctx.book_odds()
        candidates, left_out, no_prediction = [], 0, 0
        open_matches = set()
        for r in choice["rows"]:
            if r["started"] or r["competition"] not in choice["leagues"]:
                continue
            code, home, away, day = (r["competition"], r["home_team"], r["away_team"],
                                     r["match_date"])
            open_matches.add((code, day, home, away))
            try:
                prediction = ctx.predictors[code].predict(home, away, ctx.today())
            except ValueError:
                no_prediction += 1
                continue
            odds = prices.get((code, day, home, away), {})
            for card in prediction.cards:
                if card.title not in choice["markets"]:
                    continue
                for line in card.lines:
                    if tested_only and line.verdict != BEATS:
                        left_out += 1
                        continue
                    candidates.append(Candidate(
                        code, day, r["kickoff_utc"], home, away, card.title, line.key,
                        line.label, line.chance, line.verdict, bool(prediction.little_data),
                        odds.get(line.key)))
        bankers = []
        if choice["style"] == "bankers":
            with ctx.slip_db() as conn:
                pinned = [r for r in store.picks(conn) if r["pinned"]]
            for p, row in zip(ctx.todays_picks(pinned), pinned):
                if p.chance is not None and not p.kicked_off and p.match in open_matches:
                    bankers.append(Candidate(
                        p.competition, p.match_date, row["kickoff_utc"], p.home, p.away, "",
                        p.key, p.label, p.chance, p.verdict, p.little_data, p.book_odds))
        slip = quick_slip(candidates, choice["games"], choice["style"], bankers)
        banker_keys = {(c.match, c.key) for c in bankers}
        picks = [_as_pick(c, n, (c.match, c.key) in banker_keys)
                 for n, c in enumerate(slip.picks)]
        total = slip_total(picks, grid_for)
        return {"slip": slip, "picks": picks, "total": total, "one_in": _one_in(total),
                "left_out": left_out, "no_prediction": no_prediction,
                "values": {p.item_id: judge_value(p.chance, p.book_odds, p.verdict)
                           for p in picks if p.book_odds is not None},
                "not_reliable": sum(1 for p in picks if p.verdict != BEATS)}

    @app.get("/quick")
    def quick(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        try:
            rows, _ = ctx.week()
        except SourceError:
            return message(200, "Quick slip", ctx.no_fixtures)
        q = request.query_params
        choice = quick_choices(q.get, q.getlist, rows)
        asked = "go" in q
        tested = q.get("tested") == "1" if asked else True
        return page("quick.html", nav="quick", choice=choice, tested=tested, styles=STYLES,
                    all_markets=MARKETS, leagues=LEAGUES, max_games=MAX_GAMES,
                    built=build_quick(choice, tested) if asked else None)

    @app.post("/quick/save")
    async def quick_save(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        form = await lists_of(request)
        try:
            rows, _ = ctx.week()
        except SourceError:
            return message(503, "Quick slip", ctx.no_fixtures)
        choice = quick_choices(lambda name: form.get(name, [""])[0],
                               lambda name: form.get(name, []), rows)
        built = build_quick(choice, form.get("tested", [""])[0] == "1")
        with ctx.slip_db() as conn:
            for c in built["slip"].picks:
                store.add_pick(conn, c.competition, c.match_date, c.kickoff_utc, c.home, c.away,
                               c.key, c.label)
        return go("/slip")

    # --- Booking code --------------------------------------------------------------------

    def code_options(rows: list[dict]) -> tuple[list[Candidate], list[Candidate], list[Candidate]]:
        """What can be ticked: the slip's selections and the strongest picks of ``rows``; then the
        slip's selections that no code can be made for."""
        prices = ctx.book_odds()
        with ctx.slip_db() as conn:
            stored, filters = store.picks(conn), store.load_filters(conn)
        kickoffs = {r["item_id"]: r["kickoff_utc"] for r in stored}
        slip = [Candidate(p.competition, p.match_date, kickoffs[p.item_id], p.home, p.away, "",
                          p.key, p.label, p.chance, p.verdict, p.little_data,
                          p.book_odds or prices.get((p.competition, p.match_date, p.home, p.away),
                                                    {}).get(p.key))
                for p, _ in sort_slip(ctx.todays_picks(stored), filters).kept
                if p.chance is not None]
        games = []
        for r in rows:
            if r["started"]:
                continue
            try:
                games.append((r, ctx.predictors[r["competition"]].predict(
                    r["home_team"], r["away_team"], ctx.today())))
            except ValueError:
                continue
        starts = {(r["competition"], r["match_date"], r["home_team"], r["away_team"]):
                  r["kickoff_utc"] for r, _ in games}
        best = []
        for p in day_best(games, n=CODE_LIST):
            match = (p.competition, p.match_date, p.home, p.away)
            best.append(Candidate(p.competition, p.match_date, starts[match], p.home, p.away, "",
                                  p.key, p.label, p.chance, BEATS,
                                  odds=prices.get(match, {}).get(p.key)))
        on_slip = {(c.match, c.key) for c in slip}
        return ([c for c in slip if market_of(c.key)],
                [c for c in best if (c.match, c.key) not in on_slip],
                [c for c in slip if not market_of(c.key)])

    def tick_id(c: Candidate) -> str:
        return "|".join((*c.match, c.key))

    def code_page(rows: list[dict], get, ticked: list[str] | None = None) -> Response:
        """``ticked`` is None until the visitor asks for a code."""
        tabs, tab, day_rows = ctx.select_day(rows, get("day"))
        if not get("day") and not tab["open"]:
            tabs, tab, day_rows = ctx.select_day(rows, "week")
        odds = get("odds") if get("odds") in CODE_ODDS else ""
        site = get("site") if get("site") in SITES else next(iter(SITES))
        slip, best, never = code_options(day_rows)
        booked, error, note, chosen = None, None, None, []
        if ticked is not None:
            chosen = [c for c in (*slip, *best) if tick_id(c) in ticked]
            try:
                if len(chosen) < len(set(ticked)):
                    raise BookingError("A game you ticked has started or changed. Check your "
                                       "ticks, then tap the button again.")
                viewer, _ = guests.seen.get()
                booked = ctx.booker.make(chosen, site, viewer.visitor if viewer else "",
                                         ctx.today().isoformat())
            except BookingError as exc:
                error = str(exc)
                chosen = [c for c in chosen if c not in exc.missing]
        elif odds:
            total = 1.0
            for c in best:
                if total >= float(odds):
                    break
                chosen.append(c)
                total *= c.odds or 1 / c.chance
            if total < float(odds):
                note = f"These games only reach about {total:.1f} odds. Try the whole week."
        else:
            seen = set()
            for c in slip:                      # a code takes one selection from each match
                if c.match not in seen:
                    seen.add(c.match)
                    chosen.append(c)
        times = {(r["competition"], r["match_date"], r["home_team"], r["away_team"]): r["time"]
                 for r in rows}
        return page("code.html", nav="code", tabs=tabs, tab=tab, odds=odds, all_odds=CODE_ODDS,
                    site=site, sites=SITES, slip=slip, best=best, never=never, tick_id=tick_id,
                    ticks={tick_id(c) for c in chosen}, count=len(chosen), times=times,
                    chance=math.prod(c.chance for c in chosen), booked=booked, error=error,
                    note=note)

    @app.get("/code")
    def code(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        if ctx.booker is None:
            return message(404, "Booking code", "Booking codes are not switched on.")
        try:
            rows, _ = ctx.week()
        except SourceError:
            return message(200, "Booking code", ctx.no_fixtures)
        return code_page(rows, request.query_params.get)

    @app.post("/code")
    async def code_make(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        if ctx.booker is None:
            return message(404, "Booking code", "Booking codes are not switched on.")
        form = await lists_of(request)
        try:
            rows, _ = await run_in_threadpool(ctx.week)
        except SourceError:
            return message(503, "Booking code", ctx.no_fixtures)
        # in a thread: making a code waits for another site
        return await run_in_threadpool(code_page, rows, lambda name: form.get(name, [""])[0],
                                       form.get("pick", []))

    # --- Tools ---------------------------------------------------------------------------

    @app.get("/tools")
    def tools(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        return page("tools.html", nav="tools", groups=TOOLS)

    @app.get("/tools/split")
    def split(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        picks = kept_picks()
        wanted = request.query_params.get("parts", "2")
        parts = max(2, min(int(wanted), MAX_PARTS)) if wanted.isdigit() else 2
        pieces = [{"picks": piece, "total": slip_total(piece, grid_for)}
                  for piece in split_slip(picks, parts)]
        return page("split.html", nav="tools", picks=picks, parts=parts, pieces=pieces,
                    max_parts=MAX_PARTS, whole=slip_total(picks, grid_for))

    def join_page(result: dict | None = None) -> Response:
        picks = kept_picks()
        total = slip_total(picks, grid_for)
        return page("join.html", nav="tools", result=result, total=total, lines=len(picks),
                    one_in=_one_in(total))

    @app.get("/tools/join")
    def join_form(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        return join_page()

    @app.post("/tools/join")
    async def join(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        text = (await lists_of(request)).get("text", [""])[0][:MAX_JOIN_TEXT]
        try:
            rows, _ = ctx.week()
        except SourceError:
            return message(503, "Join", ctx.no_fixtures)
        open_rows = [r for r in rows if not r["started"]]
        found, unknown = match_slip_text(text, open_rows)
        matched = 0
        with ctx.slip_db() as conn:
            before = len(store.picks(conn))
            for fixture, label in found:
                code, home, away = (fixture["competition"], fixture["home_team"],
                                    fixture["away_team"])
                try:
                    prediction = ctx.predictors[code].predict(home, away, ctx.today())
                except ValueError:
                    prediction = None
                line = next((line for card in (prediction.cards if prediction else ())
                             for line in card.lines
                             if line.label.casefold() == label.casefold()), None)
                if line is None:
                    unknown.append(f"{home} v {away}: {label}")
                    continue
                matched += 1
                store.add_pick(conn, code, fixture["match_date"], fixture["kickoff_utc"], home,
                               away, line.key, line.label)
            added = len(store.picks(conn)) - before
        return join_page({"added": added, "already": matched - added, "unknown": unknown})

    def calculator(request: Request, tool: str) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        q = request.query_params
        typed = {name: q.get(name, "") for name in ("value", "kind", "stake", "odds", "hedge")}
        asked = any(typed[name] for name in ("value", "stake", "odds", "hedge"))
        stake, prices = calc.parse_number(typed["stake"]), calc.parse_odds_list(typed["odds"])
        if tool == "odds":
            result = calc.convert_odds(typed["value"], typed["kind"] or "decimal")
        elif tool == "returns":
            result = calc.returns(stake, prices)
        elif tool == "hedge":
            hedge_odds = calc.parse_odds_list(typed["hedge"])
            result = calc.hedge(stake, prices[0] if prices else None,
                                hedge_odds[0] if hedge_odds else None)
        else:
            result = calc.dutch(stake, prices)
        return page("calc.html", nav="tools", tool=tool, title=CALCULATORS[tool], typed=typed,
                    asked=asked, result=result, kinds=calc.ODDS_KINDS)

    def calculator_view(tool: str):
        def view(request: Request) -> Response:
            return calculator(request, tool)
        return view

    for name in CALCULATORS:
        app.add_api_route(f"/tools/{name}", calculator_view(name), methods=["GET"])

    @app.get("/tools/stake")
    def stake_page(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        with ctx.slip_db() as conn:
            bank = calc.parse_number(store.get_setting(conn, "bank") or "")
        lines = [(p, calc.kelly_stake(bank, p.chance, p.book_odds, p.verdict))
                 for p in kept_picks() if p.book_odds is not None and p.chance is not None]
        return page("stake.html", nav="tools", bank=bank, lines=lines,
                    cap=calc.STAKE_CAP, total=sum(s.amount for _, s in lines))

    @app.post("/tools/stake")
    async def stake_save(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        bank = calc.parse_number((await lists_of(request)).get("bank", [""])[0])
        with ctx.slip_db() as conn:
            store.set_setting(conn, "bank", f"{bank:g}" if bank and bank > 0 else "")
        return go("/tools/stake")

    @app.get("/tools/compare")
    def compare(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        q = request.query_params
        codes = list(ctx.predictors)
        league = q.get("league") if q.get("league") in codes else codes[0]
        a, b = q.get("a", ""), q.get("b", "")
        with football() as conn:
            if conn is None:
                return page("compare.html", nav="tools", ready=False)
            teams = league_teams(conn, league, ctx.today())
            result = compare_teams(conn, league, a, b, ctx.today()) if a and b else None
        return page("compare.html", nav="tools", ready=True, codes=codes, leagues=LEAGUES,
                    league=league, teams=teams, a=a, b=b, result=result, asked=bool(a and b))

    @app.get("/tools/trends")
    def trends(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        with football() as conn:
            if conn is None:
                return page("trends.html", nav="tools", ready=False)
            found = league_trends(conn, list(ctx.predictors), ctx.today())
        return page("trends.html", nav="tools", ready=True, trends=found)

    # --- same-match builder --------------------------------------------------------------

    def open_match(competition: str, home: str, away: str, match_date: str):
        """(fixture, prediction) for a match in this week's list that has not kicked off."""
        try:
            rows, _ = ctx.week()
        except SourceError:
            return None
        fixture = ctx.find_fixture(rows, competition, home, away, match_date)
        if fixture is None or fixture["started"]:
            return None
        try:
            return fixture, ctx.predictors[competition].predict(home, away, ctx.today())
        except ValueError:
            return None

    _CLOSED = ("That match is not open: it is not in the next 7 days of fixtures, it has "
               "kicked off, or there is no prediction for it yet.")

    @app.get("/match/{competition}/{home}/{away}/{match_date}/builder")
    def builder(request: Request, competition: str, home: str, away: str,
                match_date: str) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        found = open_match(competition, home, away, match_date)
        if found is None:
            return message(404, "Same-match builder", _CLOSED)
        fixture, prediction = found
        chosen = set(request.query_params.getlist("key"))
        picks = [Pick(item_id=n, competition=competition, match_date=match_date, home=home,
                      away=away, key=line.key, label=line.label, pinned=False, book_odds=None,
                      chance=line.chance, verdict=line.verdict,
                      little_data=bool(prediction.little_data), kicked_off=False)
                 for n, line in enumerate(line for card in prediction.cards
                                          for line in card.lines) if line.key in chosen]
        total = slip_total(picks, grid_for)
        return page("builder.html", p=prediction, m=fixture, league=fixture["league"],
                    here=ctx.match_path(competition, home, away, match_date),
                    chosen={p.key for p in picks}, picks=picks, total=total,
                    one_in=_one_in(total),
                    not_reliable=sum(1 for p in picks if p.verdict != BEATS))

    @app.post("/builder/add")
    async def builder_add(request: Request) -> Response:
        if not ctx.signed_in(request):
            return go("/login")
        form = await lists_of(request)
        competition, home, away, match_date = (form.get(name, [""])[0] for name in (
            "competition", "home", "away", "date"))
        found = open_match(competition, home, away, match_date)
        if found is None:
            return message(404, "Same-match builder", _CLOSED)
        fixture, prediction = found
        wanted = set(form.get("key", []))
        with ctx.slip_db() as conn:
            for card in prediction.cards:
                for line in card.lines:
                    if line.key in wanted:
                        store.add_pick(conn, competition, match_date, fixture["kickoff_utc"],
                                       home, away, line.key, line.label)
        return go("/slip")
