"""The phone pages: a PIN form, the week's fixtures, and one page of market cards per match.

Server-rendered HTML (Jinja2 with autoescape on). Every page except the PIN form needs a signed
cookie. Chances are never shown as 0% or 100%: the model can't be certain, so the page can't be.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape

from fpred.evaluate.report import BEATS
from fpred.leagues import LEAGUES
from fpred.predict import MatchPrediction
from fpred.sources.base import SourceError

log = logging.getLogger(__name__)

COOKIE = "fpred_session"
COOKIE_DAYS = 30
DAYS_AHEAD = 7
MAX_WRONG_PINS = 5
LOCK_SECONDS = 60
_TEMPLATES = Path(__file__).parent / "templates"


class PredictsMatches(Protocol):
    def predict(self, home: str, away: str, today: date) -> MatchPrediction: ...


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


def _local_time(kickoff_utc: str | None, tz: tzinfo | None) -> str:
    if not isinstance(kickoff_utc, str):
        return ""
    utc = datetime.strptime(kickoff_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return utc.astimezone(tz).strftime("%H:%M")


def create_app(*, predictors: Mapping[str, PredictsMatches],
               fixtures: Callable[[], pd.DataFrame], pin: str, secret: str, today: Callable[[], date] = date.today, tz: tzinfo | None = None,
               clock: Callable[[], float] = time.monotonic) -> FastAPI:
    """One predictor per league code. ``fixtures`` returns upcoming matches
    (``FIXTURE_COLUMNS``); ``tz=None`` = the PC's zone."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    env = Environment(loader=FileSystemLoader(_TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters.update(percent=percent, fair_odds=fair_odds)
    env.globals["BEATS"] = BEATS
    throttle = {"wrong": 0, "locked_until": 0.0}

    def page(name: str, status: int = 200, **context: object) -> HTMLResponse:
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
            r["time"] = _local_time(r["kickoff_utc"], tz)
        rows.sort(key=lambda r: (r["match_date"], r["kickoff_utc"] or "", r["home_team"]))
        return rows, newest

    def signed_in(request: Request) -> bool:
        return _cookie_ok(secret, request.cookies.get(COOKIE))

    to_login = RedirectResponse("/login", status_code=303)

    @app.get("/login")
    def login_form() -> Response:
        return page("login.html", error=None)

    @app.post("/login")
    async def login(request: Request) -> Response:
        if clock() < throttle["locked_until"]:
            return page("login.html", 429, error="Too many wrong tries. Wait a minute, then try again.")
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        given = form.get("pin", [""])[0]
        if not hmac.compare_digest(given.encode(), pin.encode()):
            throttle["wrong"] += 1
            if throttle["wrong"] >= MAX_WRONG_PINS:
                throttle.update(wrong=0, locked_until=clock() + LOCK_SECONDS)
            log.warning("wrong PIN from %s", request.client.host if request.client else "?")
            return page("login.html", 401, error="Wrong PIN.")
        throttle["wrong"] = 0
        expires = int(time.time()) + COOKIE_DAYS * 86400
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, f"{expires}.{_sign(secret, expires)}", httponly=True,
                            samesite="lax", max_age=COOKIE_DAYS * 86400)
        return response

    @app.get("/")
    def index(request: Request) -> Response:
        if not signed_in(request):
            return to_login
        try:
            rows, newest = week()
        except SourceError as exc:
            log.warning("no fixtures: %s", exc)
            return page("message.html", title="Fixtures",
                        message="Couldn't get the fixtures. Check the internet connection on "
                                "the PC and reload this page.")
        leagues = []
        for code in [c for c in LEAGUES if c in predictors] + [c for c in predictors
                                                               if c not in LEAGUES]:
            days: dict[str, list[dict]] = {}
            for r in rows:
                if r["competition"] == code:
                    days.setdefault(_day_heading(r["match_date"]), []).append(r)
            if days:
                leagues.append({"code": code, "name": LEAGUES.get(code, code), "days": days})
        return page("index.html", leagues=leagues,
                    newest=_day_heading(newest) if newest else None)

    @app.get("/match/{competition}/{home}/{away}/{match_date}")
    def match(request: Request, competition: str, home: str, away: str,
              match_date: str) -> Response:
        if not signed_in(request):
            return to_login
        try:
            rows, _ = week()
        except SourceError as exc:
            log.warning("no fixtures: %s", exc)
            return page("message.html", 503, title="Match",
                        message="Couldn't get the fixtures. Check the internet connection on "
                                "the PC and reload this page.")
        fixture = next((r for r in rows
                        if (r["competition"], r["home_team"], r["away_team"], r["match_date"])
                        == (competition, home, away, match_date)), None)
        if fixture is None:
            return page("message.html", 404, title="Match",
                        message="That match is not in the next 7 days of fixtures.")
        try:
            prediction = predictors[competition].predict(home, away, today())
        except ValueError as exc:
            return page("message.html", 503, title="Match", message=f"No prediction yet: {exc}")
        return page("match.html", p=prediction, league=LEAGUES.get(competition, competition),
                    day=_day_heading(match_date), time=fixture["time"])

    return app
