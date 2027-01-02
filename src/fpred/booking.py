"""Betting-site booking codes for a slip, made by managebetcodes.app (a paid, unofficial service).

A wrong code is a wrong bet, so nothing is guessed: a code is asked for only when every selection
was found as exactly the game, market, outcome and line on the slip.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from fpred.quick import Candidate

log = logging.getLogger(__name__)

API = "https://api.managebetcodes.app/v1/"
SITES = {"sportybet": "SportyBet", "bet9ja": "Bet9ja", "onexbet": "1xBet", "betpawa": "Betpawa",
         "betking": "BetKing"}
TIMEOUT = 40                        # seconds for one call
CODES_A_DAY = 14                    # the Starter plan's 28 credits a day, at 2 a code
CODES_EACH = 3                      # new codes one visitor can make in a day
LOOKUPS_A_DAY = 250                 # the same plan; every game asked about costs one, found or not
LOOKUPS_EACH = 60                   # so one visitor tapping again and again can't use them all
MAX_GAMES = 20
TRY_LATER = "The code service didn't answer. Try again in a few minutes."
USED_UP = "Booking codes are finished for now. Try again later."
_GOALS = "football:full:goals:"
_FIXED = {
    "home": ("result_3way:any", "home"), "draw": ("result_3way:any", "draw"),
    "away": ("result_3way:any", "away"), "1X": ("double_chance:any", "1X"),
    "12": ("double_chance:any", "12"), "X2": ("double_chance:any", "2X"),
    "btts_yes": ("btts:any", "yes"), "btts_no": ("btts:any", "no"),
}
_OTHER_SIDES = re.compile(r"\b(srl|women|w|u\d\d|ii|reserves?|b)\b")


class BookingError(Exception):
    """Why there is no code, in words for the page, and the selections the site doesn't have."""

    def __init__(self, text: str, missing: Sequence[Candidate] = ()) -> None:
        super().__init__(text)
        self.missing = tuple(missing)


@dataclass(frozen=True)
class Booked:
    code: str
    odds: str


def market_of(key: str) -> tuple[str, str, str | None] | None:
    """(market, outcome, line) in the service's names; None for a line we don't make codes for.
    Handicaps, halves, cards and scores are left out until their meaning is checked."""
    if key in _FIXED:
        market, outcome = _FIXED[key]
        return _GOALS + market, outcome, None
    if found := re.fullmatch(r"(over|under)_(\d+\.5)", key):
        return _GOALS + "total:any", found[1], found[2]
    if found := re.fullmatch(r"(home|away)_over_0\.5", key):
        return _GOALS + f"team_total:{found[1]}", "over", "0.5"
    if found := re.fullmatch(r"corners_(over|under)_(\d+\.5)", key):
        return "football:full:corners:total:any", found[1], found[2]
    return None


def _words(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return [w for w in re.findall(r"[a-z]+", plain) if len(w) >= 3]


def same_team(ours: str, theirs: str) -> bool:
    """Every word of our name starts, or is started by, a word of theirs ("Ath Bilbao", "Athletic
    Bilbao"), so sharing only "Man", "Real" or "Sheffield" is not enough."""
    return bool(_words(ours)) and all(
        any(a.startswith(b) or b.startswith(a) for b in _words(theirs)) for a in _words(ours))


def _moment(text: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _the_game(pick: Candidate, candidates: Sequence[dict]) -> dict | None:
    """The one suggested game with our kickoff and both our teams, or None."""
    start = _moment(pick.kickoff_utc)
    found = [c for c in candidates if start is not None and _moment(c.get("kickoff")) == start
             and same_team(pick.home, c.get("home", "")) and same_team(pick.away, c.get("away", ""))
             and not _OTHER_SIDES.search(f"{c.get('home')} {c.get('away')}".lower())]
    return found[0] if len(found) == 1 else None


def post_json(key: str) -> Callable[[str, dict, str], dict]:
    def post(path: str, body: dict, once: str) -> dict:
        request = urllib.request.Request(API + path, json.dumps(body).encode(), {
            "X-API-Key": key, "Content-Type": "application/json", "Idempotency-Key": once,
            "User-Agent": "python-client"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            return json.load(answer)
    return post


class Booker:
    """Makes codes, keeps each one for the same slip, and holds to the daily limits."""

    def __init__(self, post: Callable[[str, dict, str], dict],
                 db: Callable[[], AbstractContextManager[sqlite3.Connection]]) -> None:
        self._post, self._db = post, db
        self._one_at_a_time = threading.Lock()

    @staticmethod
    def _slip_id(picks: Sequence[Candidate], site: str) -> str:
        return hashlib.sha256(json.dumps([site, *sorted((*p.match, p.key) for p in picks)])
                              .encode()).hexdigest()

    def made(self, picks: Sequence[Candidate], site: str) -> Booked | None:
        """The code already made for exactly these selections."""
        with self._db() as conn:
            row = conn.execute("SELECT code, odds FROM booking_codes WHERE slip = ?",
                               (self._slip_id(picks, site),)).fetchone()
        return Booked(row["code"], row["odds"]) if row else None

    def make(self, picks: Sequence[Candidate], site: str, who: str, day: str) -> Booked:
        with self._one_at_a_time:            # two taps at once must not pay twice
            if (old := self.made(picks, site)) is not None:
                return old
            asked = self._wanted(picks)
            self._check_limits(who, day)
            try:
                booked = self._book(picks, site, asked, who, day)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                detail = exc.read()[:300] if isinstance(exc, urllib.error.HTTPError) else ""
                log.warning("no booking code: %r %s", exc, detail)
                used_up = getattr(exc, "code", None) in (402, 403, 429)     # the plan's own limits
                raise BookingError(USED_UP if used_up else TRY_LATER) from exc
            with self._db() as conn:
                conn.execute("INSERT OR REPLACE INTO booking_codes VALUES (?, ?, ?, ?, ?)",
                             (self._slip_id(picks, site), booked.code, booked.odds, who, day))
                conn.commit()
            return booked

    def _wanted(self, picks: Sequence[Candidate]) -> list[dict]:
        if not picks:
            raise BookingError("Tick at least one game first.")
        if len(picks) > MAX_GAMES:
            raise BookingError(f"A code can hold up to {MAX_GAMES} games. Untick some first.")
        matches = [p.match for p in picks]
        if twice := [p for p in picks if matches.count(p.match) > 1]:
            raise BookingError(f"You ticked {twice[0].home} v {twice[0].away} more than once. Keep "
                               "one tick for each match.")
        asked, unknown = [], []
        for pick in picks:
            wanted = market_of(pick.key)
            if wanted is None:
                unknown.append(pick)
                continue
            market, outcome, line = wanted
            asked.append({"home_team": pick.home, "away_team": pick.away, "kickoff": pick.kickoff_utc,
                          "key": market, "outcome": outcome, **({"line": line} if line else {})})
        if unknown:
            raise BookingError("We can't make codes for this kind of bet yet: "
                               + _names(unknown) + ".", unknown)
        return asked

    def _check_limits(self, who: str, day: str) -> None:
        with self._db() as conn:
            today = [r["who"] for r in conn.execute(
                "SELECT who FROM booking_codes WHERE made_on = ?", (day,))]
            used, by_all = conn.execute(
                "SELECT COALESCE(SUM(CASE WHEN who = ? THEN games END), 0), COALESCE(SUM(games), 0) "
                "FROM booking_lookups WHERE made_on = ?", (who, day)).fetchone()
        if who and today.count(who) >= CODES_EACH:
            raise BookingError(f"You have made {CODES_EACH} codes today. Come back tomorrow for "
                               "more.")
        if who and used >= LOOKUPS_EACH:
            raise BookingError("You have tried many times today. Come back tomorrow.")
        if len(today) >= CODES_A_DAY or by_all >= LOOKUPS_A_DAY:
            raise BookingError("Today's booking codes are finished. Come back tomorrow.")

    def _book(self, picks: Sequence[Candidate], site: str, asked: list[dict], who: str,
              day: str) -> Booked:
        plan = self._resolve(asked, site, who, day)
        loose = False
        for n, answer in enumerate(plan["picks"]):
            if answer["status"] == "ambiguous":
                game = _the_game(picks[n], answer.get("candidates") or [])
                if game is not None:
                    asked[n].update(event_id=game["event_id"], home_team=game["home"],
                                    away_team=game["away"])
                    loose = True
        if loose:
            plan = self._resolve(asked, site, who, day)
        missing = [p for p, want, answer in zip(picks, asked, plan["picks"], strict=True)
                   if not _is_what_we_asked(want, answer)]
        if missing:
            raise BookingError(f"{SITES[site]} doesn't have this: {_names(missing)}. We unticked "
                               "it. Tap the button again for a code with the rest.", missing)
        made = self._post("book", {"bookmaker": site, "plan_id": plan["plan_id"], "strict": True,
                                   "accept_odds_change": True}, f"book-{plan['plan_id']}")
        if not made.get("verified") or made.get("failures"):
            log.warning("booking code not verified: %s", made)
            raise BookingError(TRY_LATER)
        return Booked(str(made["code"]), str(made.get("total_odds") or ""))

    def _resolve(self, asked: list[dict], site: str, who: str, day: str) -> dict:
        with self._db() as conn:
            conn.execute("INSERT INTO booking_lookups VALUES (?, ?, ?)", (who, day, len(asked)))
            conn.commit()
        body = {"bookmaker": site, "picks": asked, "strict": True, "accept_odds_change": True,
                "detail": "agent"}
        once = hashlib.sha256((json.dumps(body) + datetime.now().isoformat()).encode()).hexdigest()
        return self._post("resolve", body, once)


def _names(picks: Sequence[Candidate]) -> str:
    return "; ".join(f"{p.home} v {p.away}, {p.label}" for p in picks)


def _is_what_we_asked(want: dict, answer: dict) -> bool:
    if answer["status"] != "resolved" or not answer.get("bookable"):
        return False
    start, theirs = _moment(want["kickoff"]), _moment(answer["event"].get("kickoff"))
    return (answer["market"]["key"] == want["key"]
            and answer["outcome"]["canonical"] == want["outcome"]
            and str(answer["market"].get("line") or "") == want.get("line", "")
            and start is not None and theirs is not None and start.date() == theirs.date())
