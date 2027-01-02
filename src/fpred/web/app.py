"""The phone pages: a PIN form, the games by day and league, one page of market cards per
match, the slip and the report card. Quick slip, the Tools page and the same-match builder are
added by ``fpred.web.extra``.

Server-rendered HTML (Jinja2 with autoescape on). Every page except the PIN form needs a signed
cookie: the owner's, or a tester pass's (``fpred.web.guests``), which can look but not save. Chances are never shown as 0% or 100%: the model can't be certain, so the page can't be.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol
from urllib.parse import parse_qs, quote

import numpy as np
import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from fpred.booking import SITE_NAME, Booker, BookingError
from fpred.db import owner as store
from fpred.evaluate.report import BEATS, NOT_YET
from fpred.heartbeat import last_good_run, missed_run
from fpred.leagues import ALL_LEAGUES, LEAGUES
from fpred.predict import Line, MatchPrediction
from fpred.report_card import (
    calibration,
    disagree_score,
    pretend_profit,
    versus_forebet,
    versus_markets,
)
from fpred.settle import MatchKey, Result
from fpred.slip import (
    LEVELS,
    LIKELY_TO_LOSE,
    Filters,
    Pick,
    parse_odds,
    slip_total,
    slip_warnings,
    sort_slip,
)
from fpred.sources.base import SourceError
from fpred.timing import kicked_off as _kicked_off
from fpred.timing import parse_utc as _parse_utc
from fpred.value import Value, judge_value
from fpred.research.cache import ResearchCache
from fpred.web import extra, guests, leagues
from fpred.web.flags import flag
from fpred.web.icon import icon_png, manifest_json

FONT_FILE = Path(__file__).parent / "fonts" / "anton.woff2"  # Anton, SIL Open Font License
from fpred.top import day_best
from fpred.web.leagues import annotate_fixtures, main_pick

log = logging.getLogger(__name__)

COOKIE = "fpred_session"
COOKIE_DAYS = 30
DAYS_AHEAD = 7
PAST_DAYS = 2           # day tiles for the last two days, with results and our picks
WHEN: dict[str, tuple[str, str, str]] = {     # kick-off filter: label, from, before (local time)
    "early": ("Before 2pm", "00:00", "14:00"),
    "afternoon": ("2pm to 6pm", "14:00", "18:00"),
    "evening": ("6pm and later", "18:00", "24:00"),
}
_RESULT_KEYS = ("home", "draw", "away")
MAX_WRONG_PINS = 5
LOCK_SECONDS = 60
MAX_TEAM_NAME = 80
_TEMPLATES = Path(__file__).parent / "templates"
MATCH_TABS: dict[str, str] = {"preview": "Preview", "stats": "Stats",
                              "projections": "Projections", "bets": "Bets"}
_NO_FIXTURES = ("Couldn't get the fixtures. Check the internet connection on the PC and reload "
                "this page.")


class PredictsMatches(Protocol):
    def predict(self, home: str, away: str, today: date) -> MatchPrediction: ...

    def grid(self, home: str, away: str, today: date) -> np.ndarray: ...


def percent(chance: float) -> str:
    """A chance as a whole percentage, never "0%" or "100%"."""
    whole = round(chance * 100)
    if whole >= 100 or chance >= 0.995:
        return "over 99%"
    if whole <= 0:
        return "under 1%"
    return f"{whole}%"


def fair_odds(chance: float) -> str:
    """Decimal odds with no bookmaker margin (1 / chance), never the "certain" price 1.00."""
    if chance <= 0.001:
        return "1000+"
    return f"{max(1 / chance, 1.01):.2f}"


def _sign(secret: str, expires: int) -> str:
    return hmac.new(secret.encode(), str(expires).encode(), hashlib.sha256).hexdigest()


def _cookie_ok(secret: str, value: str | None) -> bool:
    expires, _, signature = (value or "").partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(signature, _sign(secret, int(expires)))


def _day_heading(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d:%A} {d.day} {d:%B}"


def _short_date(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {d:%b} {d.year}"


def _local_time(kickoff_utc: object, tz: tzinfo | None) -> str:
    utc = _parse_utc(kickoff_utc)
    return utc.astimezone(tz).strftime("%H:%M") if utc else ""


def _local_path(target: str | None, default: str = "/") -> str:
    """``target`` if it is a path inside this app, else ``default`` (never another site)."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return default
    return target


def _match_path(competition: str, home: str, away: str, match_date: str) -> str:
    return "/match/" + "/".join(quote(part, safe="") for part in (competition, home, away,
                                                                    match_date))


def icon(name: str) -> Markup:
    """One of the app's own line icons (drawn in ``base.html``)."""
    return Markup('<svg class="ic" aria-hidden="true"><use href="#i-%s"/></svg>') % escape(name)


def _no_odds() -> dict:
    return {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _no_results(first: str, last: str) -> dict[MatchKey, Result]:
    return {}


def forebet_chances(home: str, draw: str, away: str) -> tuple[float, float, float] | None:
    """Three typed percentages as chances, or None unless all three are numbers from 0 to 100
    that add up to something."""
    try:
        values = tuple(float(text.strip().rstrip("%")) for text in (home, draw, away))
    except ValueError:
        return None
    if any(not 0 <= v <= 100 for v in values) or sum(values) <= 0:
        return None
    return tuple(v / 100 for v in values)  # type: ignore[return-value]


def corners_line(text: str) -> float | None:
    """A typed corners line, or None unless it is a half line (such as 9.5) from 0.5 to 30.5."""
    try:
        value = float(text.strip())
    except ValueError:
        return None
    return value if 0 < value <= 30.5 and value * 2 % 2 == 1 else None


def create_app(*, predictors: Mapping[str, PredictsMatches],
               fixtures: Callable[[], pd.DataFrame], pin: str, secret: str, owner_db: Path,
               today: Callable[[], date] = date.today, tz: tzinfo | None = None,
               clock: Callable[[], float] = time.monotonic,
               now: Callable[[], datetime] = _utc_now,
               results: Callable[[str, str], Mapping[MatchKey, Result]] = _no_results,
               book_odds: Callable[[], Mapping] = _no_odds,
               football_db: Path | None = None,
               referees: Callable[[], Mapping] = _no_odds,
               heartbeat: Path | None = None,
               booking: Callable[[str, dict, str], dict] | None = None) -> FastAPI:
    """One predictor per league code. ``fixtures`` returns upcoming matches
    (``FIXTURE_COLUMNS``); ``owner_db`` holds favourites, the slip, frozen predictions and what
    the owner typed; ``results(first, last)`` gives the stored results between two dates;
    ``referees()`` gives the referee named for upcoming matches, by (league, date, home, away);
    ``book_odds()`` gives bookmaker odds listed with the fixtures, by (league, date, home, away)
    then line key; ``football_db`` is the results database, for the analysis tools;
    ``heartbeat`` is the file each good daily run writes (the owner is warned when a due run is
    missing); ``booking`` posts to the booking-code service (None: no codes); ``tz=None`` = the
    PC's zone.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    env = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters.update(percent=percent, fair_odds=fair_odds, short_date=_short_date)
    env.globals.update(BEATS=BEATS, icon=icon, flag=flag, team_path=leagues.team_path)
    research = ResearchCache(football_db, tuple(predictors), book_odds) if football_db else None
    throttle = {"wrong": 0, "locked_until": 0.0}

    @contextmanager
    def owner() -> Iterator[sqlite3.Connection]:
        conn = store.connect_owner(owner_db)
        try:
            yield conn
        finally:
            conn.close()

    booker = Booker(booking, owner) if booking else None

    def visitor_file(visitor: str) -> Path:
        return owner_db.parent / "visitors" / f"{visitor}.db"

    @contextmanager
    def slip_db() -> Iterator[sqlite3.Connection]:
        """The slip of whoever is looking: the owner's database, or the visitor's own file (an
        empty one in memory until they save something)."""
        viewer, _ = guests.seen.get()
        if viewer is None or viewer.owner:
            with owner() as conn:
                yield conn
            return
        path = visitor_file(viewer.visitor)
        conn = store.connect_owner(path if path.exists() else Path(":memory:"))
        try:
            store.drop_old_picks(conn, today())
            yield conn
        finally:
            conn.close()

    def page(name: str, status: int = 200, **context: object) -> HTMLResponse:
        context.setdefault("nav", "games")
        context["viewer"], context["here"] = guests.seen.get()
        if name != "login.html":
            day = today()
            context.setdefault("dateline", SimpleNamespace(
                left=f"{day:%a} {day.day} {day:%b} {day:%Y}", right="Chances, not certainties"))
            with owner() as conn:
                context["source_warnings"] = store.get_setting(conn, "source_warnings")
            with slip_db() as conn:
                context["slip_count"] = len(store.picks(conn))
            if heartbeat is not None:
                last = last_good_run(heartbeat)
                due = missed_run(last, now(), tz)
                if due is not None:
                    context["missed_run"] = SimpleNamespace(
                        due=f"{due.astimezone(tz):%H:%M}",
                        last=(f"{last.astimezone(tz).day} {last.astimezone(tz):%b %H:%M}"
                              if last else "none recorded"))
        return HTMLResponse(env.get_template(name).render(**context), status_code=status)

    def week() -> tuple[list[dict], str | None]:
        """Fixtures from today to six days ahead in kickoff order, and the list's newest date."""
        first, last = today(), today() + timedelta(days=DAYS_AHEAD - 1)
        table = fixtures()
        if not table.empty:
            table = table[table["competition"].isin(list(predictors))]
        newest = None if table.empty else str(table["match_date"].max())
        rows = [r for r in table.to_dict("records")
                if first.isoformat() <= r["match_date"] <= last.isoformat()]
        for r in rows:
            r["kickoff_utc"] = r["kickoff_utc"] if isinstance(r["kickoff_utc"], str) else None
            r["time"] = _local_time(r["kickoff_utc"], tz)
            r["started"] = _kicked_off(r["match_date"], r["kickoff_utc"], now(), today())
            r["league"] = ALL_LEAGUES.get(r["competition"], r["competition"])
        rows.sort(key=lambda r: (r["match_date"], r["kickoff_utc"] or "", r["home_team"]))
        return rows, newest

    def past_games(first: date, last: date) -> list[dict]:
        """Games already played from ``first`` to ``last``: the stored results and the games we
        froze a prediction for, with our main pick (the likeliest of home, draw and away)
        marked right or wrong once the result is in."""
        a, b = first.isoformat(), last.isoformat()
        found = results(a, b)
        with owner() as conn:
            frozen = [r for r in store.frozen(conn, a, b) if r["key"] in _RESULT_KEYS]
        picks: dict[MatchKey, tuple[str, str, float]] = {}
        kickoffs: dict[MatchKey, str | None] = {}
        for r in frozen:
            key = (r["competition"], r["match_date"], r["home"], r["away"])
            kickoffs[key] = r["kickoff_utc"]
            if key not in picks or r["chance"] > picks[key][2]:
                picks[key] = (r["key"], r["label"], float(r["chance"]))
        rows = []
        for key in set(found) | set(picks):
            competition, match_date, home, away = key
            if competition not in predictors:
                continue
            result, pick = found.get(key), picks.get(key)
            outcome = None if result is None else (
                "home" if result.home_goals > result.away_goals
                else "draw" if result.home_goals == result.away_goals else "away")
            rows.append({
                "competition": competition, "match_date": match_date, "home_team": home,
                "away_team": away, "kickoff_utc": kickoffs.get(key),
                "time": _local_time(kickoffs.get(key), tz), "started": True, "past": True,
                "league": ALL_LEAGUES.get(competition, competition), "result": result,
                "outcome": outcome, "fav": False,
                "our": None if pick is None else {
                    "label": pick[1], "chance": pick[2],
                    "hit": None if outcome is None else pick[0] == outcome}})
        rows.sort(key=lambda r: (r["match_date"], r["kickoff_utc"] or "", r["home_team"]))
        return rows

    def select_day(rows: list[dict], wanted: str | None,
                   past: list[dict] | None = None) -> tuple[list[dict], dict, list[dict]]:
        """The day tiles (with ``past``, two days back first; then today to six days ahead and
        the whole week), the chosen one and its games. With no usable choice: today if it has
        games, else the week."""
        first = today()
        names = {-1: ("yesterday", "Yesterday"), 0: ("today", "Today"),
                 1: ("tomorrow", "Tomorrow")}
        tiles = []
        for offset in range(-PAST_DAYS if past is not None else 0, DAYS_AHEAD):
            day = first + timedelta(days=offset)
            tile_id, label = names.get(offset, (day.isoformat(), f"{day:%a}"))
            source = past if offset < 0 and past is not None else rows
            games = [r for r in source if r["match_date"] == day.isoformat()]
            where = label.lower() if offset in names else "on " + _day_heading(day.isoformat())
            tiles.append({"id": tile_id, "label": label, "num": str(day.day), "rows": games,
                          "full": label if offset in names else f"{day:%a} {day.day}",
                          "where": where, "date": day, "past": offset < 0})
        tiles.append({"id": "week", "label": "All", "num": "Week", "full": "Week", "rows": rows,
                      "date": None, "where": f"in the next {DAYS_AHEAD} days", "past": False})
        chosen = next((t for t in tiles if t["id"] == wanted), None)
        if chosen is None:
            try:
                asked = date.fromisoformat(wanted or "")
            except ValueError:
                asked = None
            chosen = next((t for t in tiles if asked is not None and t["date"] == asked), None)
        if chosen is None:
            today_tile = next(t for t in tiles if t["id"] == "today")
            chosen = today_tile if today_tile["rows"] else tiles[-1]
        for tile in tiles:
            tile["open"] = len(tile["rows"]) if tile["past"] else sum(
                1 for r in tile["rows"] if not r["started"])
            tile["on"] = tile is chosen
        return tiles, chosen, chosen["rows"]

    def find_fixture(rows: list[dict], competition: str, home: str, away: str,
                     match_date: str) -> dict | None:
        return next((r for r in rows
                     if (r["competition"], r["home_team"], r["away_team"], r["match_date"])
                     == (competition, home, away, match_date)), None)

    def viewer_of(request: Request) -> guests.Viewer | None:
        """The owner (PIN cookie), a tester whose pass is still live, or nobody."""
        value = request.cookies.get(COOKIE)
        if _cookie_ok(secret, value):
            return guests.OWNER
        pass_id = guests.pass_of_cookie(secret, value)
        if pass_id is None:
            return None
        with owner() as conn:
            row = store.live_pass(conn, now(), pass_id=pass_id)
        return guests.viewer_for(row, tz) if row else None

    def signed_in(request: Request) -> bool:
        return viewer_of(request) is not None

    async def form_of(request: Request) -> dict[str, str]:
        data = parse_qs((await request.body()).decode("utf-8", "replace"), keep_blank_values=True)
        return {name: values[0] for name, values in data.items()}

    def go(target: str) -> RedirectResponse:
        return RedirectResponse(target, status_code=303)

    def message(status: int, title: str, text: str) -> HTMLResponse:
        return page("message.html", status, title=title, message=text)

    @app.middleware("http")
    async def who_is_looking(request: Request, call_next: Callable) -> Response:
        """Note who is looking for the page frame, and turn away anything a tester tries to
        save (only an idea gets through)."""
        viewer = viewer_of(request)
        if viewer is not None and not viewer.owner:
            viewer = replace(viewer, visitor=guests.visitor_id(
                request.cookies.get(guests.VISITOR_COOKIE)))
        query = request.url.query
        guests.seen.set((viewer, request.url.path + (f"?{query}" if query else "")))
        if (viewer is not None and not viewer.owner and request.method != "GET"
                and request.url.path not in guests.TESTER_POSTS):
            return message(403, "Testers can't save", guests.SAVING_OFF)
        if viewer is None or viewer.owner:
            return await call_next(request)
        if request.method != "GET" and request.url.path in guests.SLIP_POSTS:
            store.connect_owner(visitor_file(viewer.visitor)).close()    # their file, from now on
        response = await call_next(request)
        response.set_cookie(guests.VISITOR_COOKIE, viewer.visitor, httponly=True, samesite="lax",
                            max_age=store.VISITOR_DAYS * 86400)
        return response

    # --- home-screen icon (no PIN: the phone fetches these without the cookie) -----------

    @app.get("/manifest.webmanifest")
    def manifest() -> Response:
        return Response(manifest_json(), media_type="application/manifest+json")

    @app.get("/icon-192.png")
    def icon_small() -> Response:
        return Response(icon_png(192), media_type="image/png")

    @app.get("/fonts/anton.woff2")
    def display_font() -> Response:
        return Response(FONT_FILE.read_bytes(), media_type="font/woff2",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})

    @app.get("/icon-512.png")
    def icon_large() -> Response:
        return Response(icon_png(512), media_type="image/png")

    # --- PIN -----------------------------------------------------------------------------

    @app.get("/login")
    def login_form() -> Response:
        return page("login.html", error=None)

    @app.post("/login")
    async def login(request: Request) -> Response:
        if clock() < throttle["locked_until"]:
            return page("login.html", 429,
                        error="Too many wrong tries. Wait a minute, then try again.")
        given = (await form_of(request)).get("pin", "").strip()  # phone keyboards add spaces
        if hmac.compare_digest(given.encode(), pin.encode()):
            throttle["wrong"] = 0
            expires = int(time.time()) + COOKIE_DAYS * 86400
            response = go("/")
            response.set_cookie(COOKIE, f"{expires}.{_sign(secret, expires)}", httponly=True,
                                samesite="lax", max_age=COOKIE_DAYS * 86400)
            return response
        code, tester = guests.normal_code(given), None
        if guests.is_code(code):
            with owner() as conn:
                tester = store.live_pass(conn, now(), code=code)
        if tester is None:
            throttle["wrong"] += 1
            if throttle["wrong"] >= MAX_WRONG_PINS:
                throttle.update(wrong=0, locked_until=clock() + LOCK_SECONDS)
            log.warning("wrong PIN from %s", request.client.host if request.client else "?")
            return page("login.html", 401, error="Wrong PIN.")
        throttle["wrong"] = 0
        log.info("tester pass %s (%s) signed in", tester["pass_id"], tester["name"])
        response = go("/")
        response.set_cookie(COOKIE, guests.tester_cookie(secret, tester["pass_id"]),
                            httponly=True, samesite="lax",
                            max_age=guests.seconds_left(tester, now()))
        return response

    # --- fixtures and favourites ---------------------------------------------------------

    @app.get("/")
    def index(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        try:
            all_rows, newest = week()
        except SourceError as exc:
            log.warning("no fixtures: %s", exc)
            return message(200, "Games", _NO_FIXTURES)
        first = today()
        past = past_games(first - timedelta(days=PAST_DAYS), first - timedelta(days=1))
        tiles, tab, rows = select_day(all_rows, request.query_params.get("day"), past)
        view = "time" if request.query_params.get("view") == "time" else "league"
        q = " ".join(request.query_params.get("q", "").split())[:MAX_TEAM_NAME]
        when = request.query_params.get("when", "")
        when = when if when in WHEN else ""
        if q:
            needle = q.casefold()
            rows = [r for r in all_rows if needle in
                    f"{r['home_team']} {r['away_team']} {r['league']}".casefold()]
            tab = {"id": "week", "where": f"in the next {DAYS_AHEAD} days", "past": False}
            for tile in tiles:
                tile["on"] = False
        if when:
            start, stop = WHEN[when][1:]
            rows = [r for r in rows if r["time"] and start <= r["time"] < stop]
        predicted = annotate_fixtures(research.get(today()) if research is not None else None,
                                      predictors, [r for r in rows if not r.get("past")],
                                      today())
        with owner() as conn:
            starred = store.favourites(conn)
        for r in rows:
            r["fav"] = not r.get("past") and (r["home_team"] in starred
                                              or r["away_team"] in starred)
        shown_leagues = []
        for code in [c for c in LEAGUES if c in predictors] + [c for c in predictors
                                                               if c not in LEAGUES]:
            days: dict[str, list[dict]] = {}
            for r in sorted(rows, key=lambda r: (r["match_date"], not r["fav"])):  # stable sort
                if r["competition"] == code:
                    days.setdefault(_day_heading(r["match_date"]), []).append(r)
            if days:
                shown_leagues.append({"code": code, "name": ALL_LEAGUES.get(code, code),
                                      "days": days, "page": code in LEAGUES,
                                      "count": sum(len(m) for m in days.values())})
        checked = [r for r in rows if r.get("our") and r["our"]["hit"] is not None]
        link = leagues.link_maker("/", {"day": "" if q else tab["id"],
                                        "view": "time" if view == "time" else "", "q": q,
                                        "when": when})
        return page("index.html", leagues=shown_leagues,
                    favourites=[r for r in rows if r["fav"]],
                    day_heading=_day_heading, newest=_day_heading(newest) if newest else None,
                    tiles=tiles, tab=tab, any_games=bool(all_rows) or bool(past),
                    shown=len(rows) if tab["past"] else sum(1 for r in rows if not r["started"]),
                    started=0 if tab["past"] else sum(1 for r in rows if r["started"]),
                    view=view, by_time=rows, q=q, when=when, WHEN=WHEN, link=link,
                    results_in=sum(1 for r in rows if r.get("result") is not None),
                    hits=sum(1 for r in checked if r["our"]["hit"]), checked=len(checked),
                    best=[] if tab["past"] else day_best(predicted), match_path=_match_path)

    @app.post("/favourite")
    async def favourite(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        form = await form_of(request)
        team = form.get("team", "").strip()
        if team and len(team) <= MAX_TEAM_NAME:
            with owner() as conn:
                store.set_favourite(conn, team, form.get("on") == "1")
        return go(_local_path(form.get("next")))

    # --- match page ----------------------------------------------------------------------

    @app.get("/match/{competition}/{home}/{away}/{match_date}")
    def match(request: Request, competition: str, home: str, away: str,
              match_date: str) -> Response:
        if not signed_in(request):
            return go("/login")
        try:
            rows, _ = week()
        except SourceError as exc:
            log.warning("no fixtures: %s", exc)
            return message(503, "Match", _NO_FIXTURES)
        fixture = find_fixture(rows, competition, home, away, match_date)
        if fixture is None:
            return message(404, "Match", "That match is not in the next 7 days of fixtures.")
        try:
            prediction = predictors[competition].predict(home, away, today())
        except ValueError as exc:
            return message(503, "Match", f"No prediction yet: {exc}")
        started = _kicked_off(match_date, fixture["kickoff_utc"], now(), today())
        with owner() as conn:
            if not started:   # showing a prediction issues it: keep today's copy, once
                store.freeze(conn, competition, match_date, fixture["kickoff_utc"], prediction,
                             today(), now())
            starred = store.favourites(conn)
            this = (competition, match_date, home, away)
            disagreed = {r["key"] for r in store.disagrees(conn)
                         if (r["competition"], r["match_date"], r["home"], r["away"]) == this}
            forebet = next((r for r in store.forebets(conn)
                            if (r["competition"], r["match_date"], r["home"], r["away"]) == this),
                           None)
            forebet_more = {r["market"]: r for r in store.forebet_picks(conn)
                            if (r["competition"], r["match_date"], r["home"], r["away"]) == this}
        with slip_db() as conn:
            slip_rows = [r for r in store.picks(conn)
                         if (r["competition"], r["home"], r["away"], r["match_date"])
                         == (competition, home, away, match_date)]
        on_slip = {r["key"] for r in slip_rows}
        found = research.get(today()) if research is not None else None
        referee_name = referees().get((competition, match_date, home, away))
        referee = None
        tab = request.query_params.get("tab")
        tab = tab if tab in MATCH_TABS else "preview"
        table = {line.team: line for line in found.table(competition)} if found else {}
        side_stats = None
        if found is not None and table:
            home_side = {s.team: s for s in found.stats([competition], "home")}
            away_side = {s.team: s for s in found.stats([competition], "away")}
            side_stats = (home_side.get(home), away_side.get(away))
        bets = []
        for r in slip_rows:
            line = line_of(prediction, r["key"])
            chance = line.chance if line is not None else None
            bets.append({"id": r["item_id"], "label": r["label"], "odds": r["book_odds"],
                         "chance": chance, "verdict": line.verdict if line else NOT_YET,
                         "value": judge_value(chance, r["book_odds"], line.verdict)
                         if line is not None and r["book_odds"] else None})
        if referee_name:
            referee = {"name": referee_name,
                       "stats": found.referee(referee_name, competition) if found else None,
                       "average": found.referee_average(competition) if found else None}
        return page("match.html", p=prediction, league=fixture["league"], m=fixture,
                    referee=referee,
                    day=_day_heading(match_date), time=fixture["time"], starred=starred,
                    on_slip=on_slip, here=_match_path(competition, home, away, match_date),
                    started=started, disagreed=disagreed, forebet=forebet,
                    forebet_more=forebet_more, tab=tab, tabs=MATCH_TABS,
                    pick=main_pick(prediction), forms=table, side_stats=side_stats, bets=bets,
                    lines=[line for card in prediction.cards for line in card.lines])

    # --- slip ----------------------------------------------------------------------------

    def line_of(prediction: MatchPrediction | None, key: str) -> Line | None:
        if prediction is None:
            return None
        return next((line for card in prediction.cards for line in card.lines if line.key == key),
                    None)

    def todays_picks(rows: list[sqlite3.Row]) -> list[Pick]:
        """The stored selections with today's chances; one model call per match."""
        predictions: dict[tuple[str, str, str], MatchPrediction | None] = {}
        picks = []
        for r in rows:
            kicked = _kicked_off(r["match_date"], r["kickoff_utc"], now(), today())
            chance, verdict, little = None, NOT_YET, False
            if not kicked and r["competition"] in predictors:
                match_key = (r["competition"], r["home"], r["away"])
                if match_key not in predictions:
                    try:
                        predictions[match_key] = predictors[r["competition"]].predict(
                            r["home"], r["away"], today())
                    except ValueError:
                        predictions[match_key] = None
                prediction = predictions[match_key]
                line = line_of(prediction, r["key"])
                if line is not None and prediction is not None:
                    chance, verdict = line.chance, line.verdict
                    little = bool(prediction.little_data)
            picks.append(Pick(
                item_id=r["item_id"], competition=r["competition"], match_date=r["match_date"],
                home=r["home"], away=r["away"], key=r["key"], label=r["label"],
                pinned=bool(r["pinned"]), book_odds=r["book_odds"], chance=chance,
                verdict=verdict, little_data=little, kicked_off=kicked))
        return picks

    def show_slip(status: int = 200, code_error: str | None = None) -> Response:
        with slip_db() as conn:
            rows, filters = store.picks(conn), store.load_filters(conn)
        slip = sort_slip(todays_picks(rows), filters)
        kept = [p for p, _ in slip.kept]
        total = slip_total(kept, lambda p: predictors[p.competition].grid(p.home, p.away, today()))
        one_in = (round(1 / total.chance)
                  if total.chance and not total.impossible and total.chance <= 0.5 else None)
        typed = [p.book_odds for p in kept if p.book_odds is not None]
        values: dict[int, Value] = {
            p.item_id: judge_value(p.chance, p.book_odds, p.verdict)
            for p in kept if p.book_odds is not None and p.chance is not None}
        return page("slip.html", status, nav="slip", slip=slip, can_book=booker is not None,
                    booked=booker.made(kept) if booker and kept else None, site=SITE_NAME,
                    code_error=code_error, total=total, one_in=one_in,
                    filters=filters, warnings=slip_warnings(total), likely_to_lose=LIKELY_TO_LOSE,
                    levels=LEVELS, book_total=math.prod(typed) if typed else None,
                    book_complete=len(typed) == len(kept), values=values)

    @app.get("/slip")
    def slip_page(request: Request) -> Response:
        return show_slip() if signed_in(request) else go("/login")

    @app.post("/slip/code")
    def slip_code(request: Request) -> Response:      # not async: it waits for another site
        if not signed_in(request):
            return go("/login")
        if booker is None:
            return message(404, "Slip", "Booking codes are not switched on.")
        with slip_db() as conn:
            rows, filters = store.picks(conn), store.load_filters(conn)
        kept = [p for p, _ in sort_slip(todays_picks(rows), filters).kept]
        kickoffs = {r["item_id"]: r["kickoff_utc"] for r in rows}
        viewer, _ = guests.seen.get()
        try:
            booker.make(kept, [kickoffs[p.item_id] for p in kept],
                        viewer.visitor if viewer else "", today().isoformat())
        except BookingError as exc:
            return show_slip(200, str(exc))
        return go("/slip#code")

    @app.post("/slip/add")
    async def slip_add(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        form = await form_of(request)
        competition, home, away, match_date, key = (form.get(name, "") for name in (
            "competition", "home", "away", "date", "key"))
        try:
            rows, _ = week()
        except SourceError:
            return message(503, "Slip", _NO_FIXTURES)
        fixture = find_fixture(rows, competition, home, away, match_date)
        if fixture is None or _kicked_off(match_date, fixture["kickoff_utc"], now(), today()):
            return message(404, "Slip", "That match is not open: it is not in the next 7 days "
                                        "of fixtures, or it has kicked off.")
        try:
            line = line_of(predictors[competition].predict(home, away, today()), key)
        except ValueError as exc:
            return message(503, "Slip", f"No prediction yet: {exc}")
        if line is None:
            return message(404, "Slip", "That line is not on the match page.")
        with slip_db() as conn:
            store.add_pick(conn, competition, match_date, fixture["kickoff_utc"], home, away,
                           key, line.label)
        return go(_local_path(form.get("next"),
                              _match_path(competition, home, away, match_date)))

    async def change(request: Request,
                     action: Callable[[sqlite3.Connection, dict[str, str]], None]) -> Response:
        if not signed_in(request):
            return go("/login")
        form = await form_of(request)
        with slip_db() as conn:
            action(conn, form)
        return go(_local_path(form.get("next"), "/slip"))

    def item(form: dict[str, str]) -> int:
        return int(form["id"]) if form.get("id", "").isdigit() else -1

    @app.post("/slip/pin")
    async def slip_pin(request: Request) -> Response:
        return await change(request, lambda conn, form: store.set_pinned(
            conn, item(form), form.get("on") == "1"))

    def type_odds(conn: sqlite3.Connection, form: dict[str, str]) -> None:
        """Save the typed odds on the slip line and on the permanent record, with the chance
        shown right now. Nothing changes once the match has kicked off."""
        row = next((r for r in store.picks(conn) if r["item_id"] == item(form)), None)
        if row is None:
            return
        (pick,) = todays_picks([row])
        if pick.kicked_off:
            return
        odds = parse_odds(form.get("odds", ""))
        store.set_book_odds(conn, pick.item_id, odds)
        if odds is None:
            store.forget_odds(conn, pick.competition, pick.match_date, pick.home, pick.away,
                              pick.key)
        elif pick.chance is not None:
            store.record_odds(conn, pick.competition, pick.match_date, pick.home, pick.away,
                              row["kickoff_utc"], pick.key, pick.label, odds, pick.chance,
                              pick.verdict, now())

    @app.post("/slip/odds")
    async def slip_odds(request: Request) -> Response:
        return await change(request, type_odds)

    @app.post("/slip/remove")
    async def slip_remove(request: Request) -> Response:
        return await change(request, lambda conn, form: store.remove_pick(conn, item(form)))

    @app.post("/slip/clear")
    async def slip_clear(request: Request) -> Response:
        return await change(request, lambda conn, form: store.clear_picks(conn))

    @app.post("/slip/filters")
    async def slip_filters(request: Request) -> Response:
        return await change(request, lambda conn, form: store.save_filters(conn, Filters.clean(
            form.get("level", ""), form.get("odds_min", ""), form.get("odds_max", ""),
            form.get("side", ""))))

    # --- report card, Forebet, "I disagree" ----------------------------------------------

    _NOT_OPEN = ("That match is not open: it is not in the next 7 days of fixtures, or it has "
                 "kicked off.")

    def open_fixture(form: dict[str, str]) -> dict | None:
        """The fixture a form is about, if it is in this week's list and has not kicked off."""
        competition, home, away, match_date = (form.get(name, "") for name in (
            "competition", "home", "away", "date"))
        try:
            rows, _ = week()
        except SourceError:
            return None
        fixture = find_fixture(rows, competition, home, away, match_date)
        if fixture is None or _kicked_off(match_date, fixture["kickoff_utc"], now(), today()):
            return None
        return fixture

    def back_to(form: dict[str, str], fixture: dict) -> RedirectResponse:
        return go(_local_path(form.get("next"), _match_path(
            fixture["competition"], fixture["home_team"], fixture["away_team"],
            fixture["match_date"])))

    @app.post("/disagree")
    async def disagree(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        form = await form_of(request)
        fixture = open_fixture(form)
        if fixture is None:
            return message(404, "I disagree", _NOT_OPEN)
        code, home, away = fixture["competition"], fixture["home_team"], fixture["away_team"]
        try:
            line = line_of(predictors[code].predict(home, away, today()), form.get("key", ""))
        except ValueError as exc:
            return message(503, "I disagree", f"No prediction yet: {exc}")
        if line is None:
            return message(404, "I disagree", "That line is not on the match page.")
        with owner() as conn:
            store.set_disagree(conn, code, fixture["match_date"], home, away,
                               fixture["kickoff_utc"], line.key, line.label, line.chance,
                               form.get("on") == "1", now())
        return back_to(form, fixture)

    def more_forebet_picks(form: dict[str, str], fixture: dict) -> list[tuple]:
        """Forebet's typed goals, both-teams-to-score and corners picks as (market, side, line,
        the app's (chance of over or yes, label) right now). A side of None means "no pick"."""
        code, home, away = fixture["competition"], fixture["home_team"], fixture["away_team"]
        predictor = predictors[code]
        try:
            prediction = predictor.predict(home, away, today())
        except ValueError:
            prediction = None

        def app_line(key: str) -> tuple[float, str] | None:
            line = line_of(prediction, key)
            return (line.chance, line.verdict) if line is not None else None

        ou = form.get("ou", "")
        btts = form.get("btts", "")
        side, line = form.get("corners_side", ""), corners_line(form.get("corners_line", ""))
        corners = None
        if side in ("over", "under") and line is not None:
            count_over = getattr(predictor, "count_over", None)
            try:
                corners = count_over(home, away, "corners", line, today()) if count_over else None
            except ValueError:
                corners = None
        else:
            side, line = None, None
        return [("ou25", ou if ou in ("over", "under") else None, None, app_line("over_2.5")),
                ("btts", btts if btts in ("yes", "no") else None, None, app_line("btts_yes")),
                ("corners", side, line, corners)]

    @app.post("/forebet")
    async def forebet_entry(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        form = await form_of(request)
        fixture = open_fixture(form)
        if fixture is None:
            return message(404, "Forebet", _NOT_OPEN)
        match = (fixture["competition"], fixture["match_date"], fixture["home_team"],
                 fixture["away_team"])
        pick = form.get("pick", "").strip().upper()
        with owner() as conn:
            if pick in ("1", "X", "2"):
                store.save_forebet(conn, *match, fixture["kickoff_utc"], pick, forebet_chances(
                    form.get("p_home", ""), form.get("p_draw", ""), form.get("p_away", "")),
                    now())
            elif not pick:
                store.delete_forebet(conn, *match)
            for market, side, line, app in more_forebet_picks(form, fixture):
                if side is None:
                    store.delete_forebet_pick(conn, *match, market)
                else:
                    store.save_forebet_pick(conn, *match, fixture["kickoff_utc"], market, side,
                                            line, app[0] if app else None,
                                            app[1] if app else NOT_YET, now())
        return back_to(form, fixture)

    @app.get("/report")
    def report(request: Request) -> Response:
        if not signed_in(request):
            return go("/login")
        with owner() as conn:
            frozen_rows = store.frozen(conn)
            forebet_rows, flags = store.forebets(conn), store.disagrees(conn)
            more_rows = store.forebet_picks(conn)
            typed_rows = store.typed_odds(conn)
            last_run = store.get_setting(conn, "daily_last_run")
        dates = [r["match_date"] for group in (frozen_rows, forebet_rows, flags, typed_rows,
                                               more_rows)
                 for r in group]
        found = results(min(dates), max(dates)) if dates else {}
        frozen_matches = {(r["competition"], r["match_date"], r["home"], r["away"])
                          for r in frozen_rows}
        last = _parse_utc(last_run)
        return page(
            "report.html", nav="report", markets=calibration(frozen_rows, found),
            versus=versus_forebet(frozen_rows, forebet_rows, found),
            versus_more=versus_markets(more_rows, found),
            calls=disagree_score(flags, found), profit=pretend_profit(typed_rows, found),
            frozen_matches=len(frozen_matches),
            waiting=sum(1 for m in frozen_matches if m not in found),
            last_run=last.astimezone(tz).strftime("%A %d %B, %H:%M") if last else None)

    extra.add_routes(app, SimpleNamespace(
        page=page, signed_in=signed_in, go=go, message=message, week=week, slip_db=slip_db,
        select_day=select_day, find_fixture=find_fixture, todays_picks=todays_picks,
        line_of=line_of, predictors=predictors, today=today, now=now, book_odds=book_odds,
        football_db=football_db, match_path=_match_path, no_fixtures=_NO_FIXTURES))
    leagues.add_routes(app, SimpleNamespace(
        page=page, signed_in=signed_in, go=go, message=message, week=week, owner=owner,
        predictors=predictors, today=today, match_path=_match_path, research=research,
        results=results))
    guests.add_routes(app, SimpleNamespace(
        page=page, go=go, message=message, owner=owner, form_of=form_of, viewer_of=viewer_of,
        now=now, tz=tz))
    return app
