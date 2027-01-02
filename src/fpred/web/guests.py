"""Tester passes and the Ideas box.

The owner makes a pass on ``/guests`` for someone from the football community: an 8-digit code
that works for as many hours, days or weeks as the owner chooses (one day if not chosen, at most
12 weeks) from when it is made, or until the owner stops it. The tester types it
in the PIN box and can open every page. Many people can share one pass, so each browser gets a
slip of its own: a small file named by a random cookie. The app turns away every other POST from
a tester (see ``TESTER_POSTS``), so the owner's slip, favourites, Forebet picks and report card
stay the owner's.

Ideas (``/ideas``) remember who sent them and from which page. The owner reads them all and
ticks them off; a tester sees only their own.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.responses import Response

from fpred.db import owner as store

PASS_HOURS = 24                    # a pass made without a length lasts one day
UNIT_HOURS = {"hours": 1, "days": 24, "weeks": 24 * 7}
MAX_PASS_WEEKS = 12
TOO_LONG = (f"Choose a whole number of hours, days or weeks. The shortest pass is 1 hour and "
            f"the longest pass is {MAX_PASS_WEEKS} weeks.")
CODE_DIGITS = 8
MAX_NAME = 40
MAX_IDEA = 2000
MAX_PAGE = 200
MAX_IDEAS_PER_PASS = 30
LIST_DAYS = 7                      # ended passes stay on the owner's list this long
SLIP_POSTS = frozenset({"/slip/add", "/slip/pin", "/slip/odds", "/slip/remove", "/slip/clear",
                        "/slip/filters", "/slip/code", "/quick/save", "/builder/add",
                        "/tools/join", "/tools/stake"})      # these touch only the visitor's own file
TESTER_POSTS = frozenset({"/login", "/ideas"}) | SLIP_POSTS
VISITOR_COOKIE = "fpred_visitor"
SAVING_OFF = ("With a tester pass you can look at everything and build your own slip, but saving "
              "is off here: these are the owner's records. If something should work differently, "
              "send it as an idea.")
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Viewer:
    """Who is looking: the owner, or a tester with a live pass."""
    owner: bool
    pass_id: int | None = None
    name: str = ""
    ends: str = ""                 # when the pass ends, in local time, for the banner
    visitor: str = ""              # which browser this is; names the visitor's own slip file


OWNER = Viewer(owner=True)

# Who is looking and at which page, for the page frame (set once per request by the app).
seen: ContextVar[tuple[Viewer | None, str]] = ContextVar("fpred_seen", default=(None, "/"))


def visitor_id(cookie: str | None) -> str:
    """The browser's own id, or a new one if the cookie isn't one we could have made."""
    return cookie if re.fullmatch(r"[0-9a-f]{32}", cookie or "") else secrets.token_hex(16)


def new_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"


def normal_code(typed: str) -> str:
    """What the tester typed, without the spaces and dashes people add to a long number."""
    return re.sub(r"[\s-]", "", typed)


def is_code(typed: str) -> bool:
    return len(typed) == CODE_DIGITS and typed.isdigit()


def show_code(code: str) -> str:
    half = CODE_DIGITS // 2
    return f"{code[:half]} {code[half:]}"


def _sign(secret: str, pass_id: int) -> str:
    return hmac.new(secret.encode(), f"guest:{pass_id}".encode(), hashlib.sha256).hexdigest()


def tester_cookie(secret: str, pass_id: int) -> str:
    return f"g{pass_id}.{_sign(secret, pass_id)}"


def pass_of_cookie(secret: str, value: str | None) -> int | None:
    """The pass a tester's cookie names, if the app signed it."""
    head, _, signature = (value or "").partition(".")
    if not re.fullmatch(r"g\d{1,9}", head):
        return None
    pass_id = int(head[1:])
    return pass_id if hmac.compare_digest(signature, _sign(secret, pass_id)) else None


def _utc(stamp: str) -> datetime:
    return datetime.strptime(stamp, _STAMP).replace(tzinfo=timezone.utc)


def local(stamp: str, tz: tzinfo | None) -> str:
    """A stored UTC time as "Tue 2 Jun, 11:00" in the app's zone."""
    moment = _utc(stamp).astimezone(tz)
    return f"{moment:%a} {moment.day} {moment:%b}, {moment:%H:%M}"


def seconds_left(row: sqlite3.Row, now: datetime) -> int:
    return max(int((_utc(row["ends_utc"]) - now).total_seconds()), 60)


def viewer_for(row: sqlite3.Row, tz: tzinfo | None) -> Viewer:
    return Viewer(owner=False, pass_id=row["pass_id"], name=row["name"],
                  ends=local(row["ends_utc"], tz))


def pass_length(amount: str | None, unit: str | None) -> timedelta | None:
    """How long a pass lasts, from what the owner chose; None when it isn't allowed. No
    choice at all means one day."""
    if amount is None and unit is None:
        return timedelta(hours=PASS_HOURS)
    amount, unit = (amount or "").strip(), (unit or "").strip()
    if unit not in UNIT_HOURS or not amount.isdigit():
        return None
    hours = int(amount) * UNIT_HOURS[unit]
    if not 1 <= hours <= MAX_PASS_WEEKS * UNIT_HOURS["weeks"]:
        return None
    return timedelta(hours=hours)


def inside_page(text: str) -> str:
    """A page of this app to link back to; "/" for anything that could lead elsewhere."""
    text = text.strip()[:MAX_PAGE]
    if (not text.startswith("/") or text.startswith("//") or "\\" in text
            or any(ord(c) < 32 or ord(c) == 127 for c in text)):
        return "/"
    return text


def add_routes(app: FastAPI, ctx: SimpleNamespace) -> None:
    """``ctx`` gives ``page``, ``go``, ``message``, ``owner`` (the database), ``form_of``,
    ``viewer_of(request)``, ``now`` and ``tz``."""

    def owner_only() -> Response:
        return ctx.message(403, "Only for the owner", "Only the owner can make tester passes.")

    def show_ideas(viewer: Viewer, from_page: str, status: int = 200, error: str | None = None,
                   sent: bool = False) -> Response:
        with ctx.owner() as conn:
            rows = (store.ideas(conn, everyone=True) if viewer.owner
                    else store.ideas(conn, pass_id=viewer.pass_id))
        items = [dict(r, when=local(r["written_utc"], ctx.tz)) for r in rows]
        if viewer.owner:
            to_do = [i for i in items if not i["done"]]
            done = [i for i in items if i["done"]]
            groups = [(f"To do ({len(to_do)})", to_do), (f"Done ({len(done)})", done)]
            groups = [g for g in groups if g[1]]
        else:
            groups = [(f"Your ideas ({len(items)})", items)] if items else []
        return ctx.page("ideas.html", status, nav="ideas", groups=groups, from_page=from_page,
                        error=error, sent=sent, max_idea=MAX_IDEA)

    @app.get("/ideas")
    def ideas_page(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        return show_ideas(viewer, inside_page(request.query_params.get("from", "/")),
                          sent=request.query_params.get("sent") == "1")

    @app.post("/ideas")
    async def send_idea(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        form = await ctx.form_of(request)
        from_page = inside_page(form.get("from", "/"))
        text = form.get("text", "").strip()[:MAX_IDEA]
        if not text:
            return show_ideas(viewer, from_page, 400, error="Write your idea first.")
        with ctx.owner() as conn:
            full = (not viewer.owner
                    and len(store.ideas(conn, pass_id=viewer.pass_id)) >= MAX_IDEAS_PER_PASS)
            if not full:
                store.add_idea(conn, viewer.pass_id, "You" if viewer.owner else viewer.name,
                               from_page, text, ctx.now())
        if full:
            return show_ideas(viewer, from_page, 429, error=(
                f"This pass has sent {MAX_IDEAS_PER_PASS} ideas, the most one pass can send. "
                "Thank you for all of them."))
        return ctx.go("/ideas?sent=1")

    @app.post("/ideas/done")
    async def idea_done(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        if not viewer.owner:
            return owner_only()
        form = await ctx.form_of(request)
        if form.get("idea_id", "").isdigit():
            with ctx.owner() as conn:
                store.set_idea_done(conn, int(form["idea_id"]), form.get("on") == "1")
        return ctx.go("/ideas")

    def show_passes(new: str = "", status: int = 200, error: str | None = None) -> Response:
        now = ctx.now()
        with ctx.owner() as conn:
            rows = store.passes(conn, now - timedelta(days=LIST_DAYS))
        items = []
        for r in rows:
            live = r["stopped_utc"] is None and _utc(r["ends_utc"]) > now
            state = ("" if live else f"You stopped it {local(r['stopped_utc'], ctx.tz)}"
                     if r["stopped_utc"] else f"Ended {local(r['ends_utc'], ctx.tz)}")
            items.append(dict(pass_id=r["pass_id"], name=r["name"], code=show_code(r["code"]),
                              ends=local(r["ends_utc"], ctx.tz), live=live, state=state,
                              new=str(r["pass_id"]) == new))
        return ctx.page("guests.html", status, nav="ideas", rows=items, max_name=MAX_NAME,
                        max_weeks=MAX_PASS_WEEKS, error=error)

    @app.get("/guests")
    def passes_page(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        if not viewer.owner:
            return owner_only()
        return show_passes(request.query_params.get("new", ""))

    @app.post("/guests/make")
    async def make_pass(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        if not viewer.owner:
            return owner_only()
        form = await ctx.form_of(request)
        name = " ".join(form.get("name", "").split())[:MAX_NAME] or "Tester"
        length = pass_length(form.get("amount"), form.get("unit"))
        if length is None:
            return show_passes(status=400, error=TOO_LONG)
        made = ctx.now()
        with ctx.owner() as conn:
            for _ in range(20):                  # a code already in use: draw another
                try:
                    pass_id = store.make_pass(conn, name, new_code(), made,
                                              made + length)
                    break
                except sqlite3.IntegrityError:
                    continue
            else:
                return ctx.message(500, "Tester passes", "Couldn't make a new code. Try again.")
        return ctx.go(f"/guests?new={pass_id}")

    @app.post("/guests/stop")
    async def stop_pass(request: Request) -> Response:
        viewer = ctx.viewer_of(request)
        if viewer is None:
            return ctx.go("/login")
        if not viewer.owner:
            return owner_only()
        form = await ctx.form_of(request)
        if form.get("pass_id", "").isdigit():
            with ctx.owner() as conn:
                store.stop_pass(conn, int(form["pass_id"]), ctx.now())
        return ctx.go("/guests")
