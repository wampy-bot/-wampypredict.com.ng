# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

Phone-first: used mostly in a phone browser at https://wampypredict.com.ng (FastAPI + Jinja
pages served from a VPS through a Cloudflare Tunnel). Also opened on the owner's PC.

## Users

In stages (owner, 2026-11-30):

1. **Now:** the owner, a Nigerian football punter who bets with Bet9ja, SportyBet, 1xBet and
   Betpawa, plus a few friends on one-day tester passes. The owner opens it before betting to
   see chances for upcoming matches, read why, and build a slip to type into a bookmaker.
2. **Next:** other Nigerian punters using it for free. They arrive as strangers, so every number,
   reason and warning must make sense without the owner explaining it.
3. **Later (undecided):** a paid service. No pricing, plans or payment flow exist or are decided.

## Product Purpose

WAMPY Predict turns free, point-in-time football data into honest match probabilities for many
markets (1X2, double chance, goals, BTTS, halves, handicap, corners, cards, fouls, shots, shots on
target, saves, reds), each with a short plain-language reason, and turns picked lines into a slip
the user can enter at their bookmaker.

Success: a punter reaches strong, understood picks quickly, and the app's own report card shows
whether its chances hold up. "Better" (owner, 2026-11-30) means all three equally: faster to good
picks, easier to understand, and looking like a real product people trust and share.

## Positioning

Honest probabilities, not tips. Every chance is frozen before kickoff and scored publicly on the
Report page against equal odds, past rates, Forebet and the bookmakers. It never says "sure win"
and always shows how unlikely a long accumulator is. Tip apps and channels sell certainty; this
one shows its track record.

## Operating Context

- Used on a phone, often just before placing bets, on Nigerian mobile data (slow, costly), so
  pages must stay small and fast.
- The daily job freezes the next 7 days of predictions at 08:00, 12:00 and 18:00 (Lagos time).
- Main screens: Games (day tabs), Match (markets, reasons, confidence ladders), Slip, Quick slip,
  Tools (same-match builder, calculators), Report (the one-month test), League, Team, Referee and
  research pages, Ideas box, tester passes.
- One-month test started 2026-11-20, runs to about 2026-12-20.

## Capabilities and Constraints

- Free data only (football-data.co.uk results, fixtures and bookmaker average odds), from sources
  whose terms allow automated use. Never scrape Forebet, Statz, PuntrrAi or tip channels; typing
  facts read from them by hand is fine.
- Point-in-time rule: a prediction uses only data from before kickoff and is never edited after
  it is frozen.
- 22 leagues configured; F2, SC1, SC2 and SC3 get no predictions because the fixtures source
  doesn't list them.
- Access: one fixed owner PIN; 8-digit tester passes for 1 hour to 12 weeks. Each visitor has a slip
  of their own; everything else is read-only.
- Booking codes (SportyBet tested; Bet9ja, 1xBet, Betpawa, BetKing offered) through managebetcodes.app, an unofficial paid service (owner,
  2027-01-02). Never guess a game or market. No bet placing or account access.
- Pages are self-contained: no external fonts, images, scripts or styles (about 15-35 KB a page,
  a match page about 100 KB).
- Light and dark, following the phone's setting.
- Undecided: whether public users get accounts, how free users will sign up, and anything about
  payment.

## Brand Commitments

- Name: **WAMPY Predict** (owner, 2026-11-30), matching wampypredict.com.ng. The pages currently
  say "Football predictor".
- The look is the app's own: no other app's names, text, logo or exact layout copied (owner).
- Voice: plain, short, honest English; chances are estimates, never certainties; responsible
  gambling footer on every page.

## Evidence on Hand

- Live report card from the one-month test (Report page; deep check of 286 matches in
  `reports/deep-check-2026-11-30.txt`): match-result top pick right 52.8%, clearly better than
  equal odds, slightly behind bookmakers' closing odds; count markets well calibrated.
- No testimonials, user numbers, press or reviews exist. Don't invent any.

## Product Principles

1. Honesty over hype: show the chance, the reason and the track record; never imply certainty.
2. Fast on a phone: few taps to a good slip, small pages on slow data.
3. Plain words for strangers: every number explains itself without the owner present.
4. Earned trust: the public report card is the product's proof, so it stays visible.
5. Own identity: WAMPY Predict looks like itself, never like a copy of another betting app.

## Accessibility & Inclusion

Tap targets at least 44 px (owner spec). Must work on low-end Android phones and slow mobile data.
