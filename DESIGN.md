# Design System: WAMPY Predict, "The Back Page"

A Nigerian sports back page that tells the truth. Phone-first, newsprint and ink, one masthead red, one highlighter yellow. It refuses the betting-app default of navy bars, green buttons and white odds cards. All styling lives in `src/fpred/web/templates/base.html`; pages add no CSS of their own.

## Colors
Light is "the day edition", dark is "the night edition" (prefers-color-scheme). Use the CSS variables, never raw hex.

| Role | Variable | Light | Night |
|---|---|---|---|
| Page (newsprint) | `--bg` | #E8E8E2 | #141414 |
| Card paper | `--card` | #F1F1EB | #1E1E1C |
| Ink / text / rules | `--ink`, `--rule` | #141414 | #E8E8E2 |
| Secondary text | `--soft` | #4A4A44 | #AFAFA6 |
| Hairline | `--line` | #BDBDB4 | #3C3C38 |
| Masthead red | `--red` | #D7261E | same |
| Highlighter yellow | `--hi` | #FFD21F | same |
| State green (open, win) | `--go`, `--win` | #00874F | #1FA463 |

Red is for the masthead, the lead pick and small accents (notches, the date square, the game count). Yellow marks chances and the chosen tab. Green is for state only (OPEN, W). Outcome bars: home = ink, draw = grey, away = darker grey.

## Typography
- **Display and numbers:** Anton (self-hosted, `/fonts/anton.woff2`), weight 400, uppercase. Wordmark 1.9rem, h1 2.1rem, league headings 1.35rem, team names 1.45rem, chances 1.3 to 1.7rem, the game count 4.6rem.
- **Body:** system sans, 16px / 1.45. Small caps-style labels use 0.7 to 0.85rem, weight 800, wide tracking.
- Tabular numerals on every number. Nothing is fetched from outside.

## Shape and depth
Square corners everywhere. 2px ink borders on controls, 3 to 4px ink rules for section breaks, hairlines between rows. No soft shadows. Selection is yellow, the caret is red, the scrollbar is thin ink.

## Signature details (polish pass, 2026-12-08)
- **Masthead:** red bar with a 5px yellow stripe, then a 3px ink rule: red, yellow, ink.
- **Paper:** a fine 6px halftone dot texture over the page (ink at 7%), in both editions.
- **Stamped chances:** yellow chance boxes are tilted 1.5 degrees, like a marker stamp. The chosen game's box stamps in on load; the probability bars sweep in once (switched off under reduced motion).
- **Red notches:** the chosen day, match tab and bottom-bar item carry a red top notch.
- **Press states:** buttons, tiles and tabs move 2px or tint on press.

## Components
- **Masthead:** sticky; wordmark (Wampy in white, Predict in yellow), Passes, Ideas, and a black Slip (n) button.
- **Date strip:** black line with a red square, date left, "Chances, not certainties" right.
- **Hero:** huge red game count, the lead picks as a scrolling row of tickets (first in red), then the day strip.
- **Day strip:** ruled tabs with day label, big date and a game-count chip; chosen day in yellow.
- **Game card:** time chip, league and flag, two team rows (name, last-5 form boxes, chance; the likelier side's chance in a yellow box), a three-block probability bar, a Pick chip and the draw chance.
- **Match page:** radio tabs (Preview, Stats, Projections, Bets), big yellow "Our pick" chance, markets with confidence ladders and a plain reason.
- **Slip, Report, Tools, League pages:** the same primitives: Anton headings, ruled sections, ink-bordered inputs, yellow highlights.
- **Bottom bar:** black, fixed, five items; the current one yellow with a red notch.

## Rules
- Honest tone: never "sure win", "safe" or a bare "100%" in any page or CSS (the tests enforce it).
- Red stays reserved. Yellow marks chances and the chosen tab, nothing decorative.
- Tap targets at least 44px. Low-end Android phones and slow data come first: no outside fonts, scripts or images.
- Copy no other app's names, text, logo or layout.
