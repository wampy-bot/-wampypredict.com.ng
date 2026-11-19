# Football Predictor: design

Date: 2026-11-07
Status: ready for owner review
Supersedes `docs/architecture.md` where they differ.

Marking used below:
- **(owner)**: decided by the owner in conversation.
- **(design call)**: decided during design. The owner has seen it but did not choose it; a builder may revisit it with good reason.

## 1. Intent

The owner bets on football with Nigerian bookmakers (Bet9ja, SportyBet, 1xBet, Betpawa). They want
their own app that, before they bet, shows a probability for many markets on each upcoming match,
explains each number in plain words, and turns the selections they pick into a slip they can enter at
their bookmaker. They want to know, after a month of use, whether its predictions hold up, and how
they compare with Forebet, which they currently trust.

Reference apps the owner pointed to: PuntrrAi (predictions plus booking codes for Nigerian bookmakers) and
Statz (team-level projections for corners, fouls and cards). Neither can be used as a data source:
Statz's terms forbid scraping and automated access and it has no public API; PuntrrAi has no public API.

## 2. Users and setting

- One user: the owner. Not a public app, not a paid tips channel. **(owner)**
- Runs on the owner's Windows PC. The phone opens it in a browser over the home Wi-Fi, as long as the
  PC is on. **(owner)**
- The web app listens on the home network only, behind a simple PIN so others on the same Wi-Fi can't
  use it. **(design call)**
- Already on the PC: Python 3.12, uv 0.13, Node 24, git 2.55.

## 3. Goals

1. Probabilities for these markets on each upcoming match **(owner)**:
   - 1X2 and double chance (1X, X2)
   - Over/under 1.5 and 2.5 goals
   - Both teams to score
   - Corners
   - Total fouls committed
   - Red cards
   - Woodwork (shots hitting the post or bar)
   - Added 2026-11-08 **(owner)**: total cards (e.g. over/under 5.5, both teams), total shots
     (e.g. over/under 20.5), total shots on target, goalkeeper saves (both teams), each team to
     score over 0.5, and handicap (home or away)
   - Added 2026-11-08 **(owner)**: "3 goals in any half", Yes/No: Yes when the first or the second half
     has 3 or more goals (owner clarified: a half with 4 is Yes, 2 is No; 31.1% of Premier League
     matches 2017-2026). Also the single-team version **(owner, 2026-11-09)**: home team or away team
     scores 3+ in the first or second half, Yes/No (one team did so in 15.6% of matches). Also
     over 3.5 goals in a half (4+ goals in
     either half), with the other half markets: half-time result, over/under 0.5-3.5 per half, and
     which half has more goals. In the Premier League 2017-2026: 4+ goals in the first half 3.7% of
     matches, second half 7.1%, either half 10.3%; 45% of goals come in the first half.
   - Corners and the other count markets are shown as a "confidence ladder": the lines whose
     chance is about 60%, 75% and 80%, so the owner can choose between safer and bolder picks **(owner)**
2. Coverage: every league the free sources reach, plus the Champions League and Europa League. **(owner)**
3. Every prediction carries a short plain-language reason built from real numbers. **(owner: "close with human understanding")**
4. A slip builder whose output can be typed into Bet9ja, SportyBet, 1xBet or Betpawa. **(owner)**
5. A report card that lets the owner judge the app after a one-month test, including against Forebet. **(owner)**
6. One plug-in point for data sources, so a paid provider can be added later without a rewrite. **(owner: the "back door")**

## 4. Non-goals (first version)

- Automatic bookmaker booking codes. No public API from these bookmakers is known; creating codes
  through their private systems may break their terms. **(design call)**
- Paid data. **(owner)**
- Other users, accounts, payments, App Store or Play Store apps. **(owner)**
- Use away from home. That would mean exposing the app to the internet; revisit later. **(owner: "start with my PC")**
- Placing bets or touching bookmaker accounts in any way.
- Copying predictions or data from Forebet, Statz, PuntrrAi or tip channels. **(design call, owner agreed)**

## 5. Anti-goals (failure even if it works)

- Calling anything a "sure win", or showing probabilities as certainties.
- Hiding how unlikely a long accumulator is.
- Using data from sources whose terms forbid it.
- Predictions that use information not available before kickoff (leakage makes the report card lie).

## 6. Success: the one-month test

The owner will judge the app after a month of real use. **(owner)** The report card must make that
judgement possible:
- Calibration per market: picks rated ~60% come true ~60% of the time, ~70% about 70%, and so on.
- Our model and Forebet side by side, scored on the same matches.
- The owner's own "I disagree" calls, scored.
- Pretend profit and loss: flat 1-unit stakes on picks the app flagged as value, using the odds the
  owner typed in. No real money involved. **(design call)**

## 7. Constraints

- Free data only for now. **(owner)**
- Only sources whose terms allow automated use. No scraping of sites that forbid it.
- Point-in-time rule: a prediction may only use data available before kickoff. A prediction is frozen
  when issued and never edited afterwards.
- API keys live in `.env` (gitignored), read through one config function; `.env.example` holds
  empty keys only. Keys never appear in code, logs or commits.
- Windows, Python 3.12, uv. Timestamps stored in UTC.
- Tests for every module (pytest; vitest for the frontend).

## 8. Data

### 8.1 Sources (verified 2026-11-07 unless marked)

| Source | Provides | Access | Role |
|---|---|---|---|
| football-data.co.uk, main leagues | Per match: results, half-time, shots, shots on target, fouls, corners, yellows, reds, referee; xG from 2026/27 (`HxG`, `AxG`); odds for 1X2, O/U 2.5, Asian handicap, with closing odds | Free CSV, `https://www.football-data.co.uk/mmz4281/{yyYY}/{code}.csv` | Main history and stats |
| football-data.co.uk, extra leagues | Results plus closing 1X2 odds only | Free CSV, `https://www.football-data.co.uk/new/{CODE}.csv` | Goal markets for 16 more countries |
| football-data.co.uk fixtures | Upcoming fixtures for the main leagues, with odds; referee column present but often blank | Free CSV, `https://www.football-data.co.uk/fixtures.csv` | Upcoming league fixtures |
| football-data.org | Champions League fixtures and results (12 free competitions in all) | Free key; third parties report 10 calls/min and delayed scores (not verified) | Current Champions League |
| openfootball `champions-league` | Champions League history 2011-12 to 2025-26; Europa League history to 2024-25. No 2026-27 folder; last update 2026-07-02 | Public domain, Football.TXT text files on GitHub | Cup history for comparing leagues |
| StatsBomb open data | Event data with shot outcome "Post", selected competitions only | Free, attribution required | Woodwork rate per shot |
| TheSportsDB | Current-season Europa League fixtures and scores, by round (league id 4481). Verified 2026-11-07: matchday 4 results (e.g. Crystal Palace 1-1 Hoffenheim, 2026-11-05) and matchday 5 fixtures (2026-11-26), 18 matches each | Public free key `123`, 30 requests/min, no sign-up. `eventsround.php` works but isn't in their docs; `eventsseason.php` is capped at 15 events on the free key. Terms page was down when checked; read it before relying on this source | Current Europa League (first choice) |
| API-Football | Most leagues and cups, fixtures, statistics, referees | Free key, 100 requests/day. Whether the free plan covers the current season is **not verified** | Europa League fallback |

Facts the builder must not rediscover:
- The notes for football-data.co.uk define woodwork columns (`HHW`, `AHW`), but the 2025/26 and 2026/27 files don't include them.
- France 2nd division, Belgium 1st and Greece 1st report free kicks conceded instead of fouls (the site's notes).
- The free files carry no bookmaker odds for O/U 1.5, BTTS, corners, fouls, cards or woodwork.

### 8.2 Coverage tiers (design call)

A market is shown only where the data to predict it exists. The app never shows a number it cannot back.

| Tier | Competitions | Markets |
|---|---|---|
| 1 | The 22 football-data.co.uk main divisions: E0 E1 E2 E3 EC, SC0 SC1 SC2 SC3, D1 D2, I1 I2, SP1 SP2, F1 F2, N1, B1, P1, T1, G1 | All markets, where the per-division columns exist (builder checks each division) |
| 2 | The 16 extra countries: Argentina, Austria, Brazil, China, Denmark, Finland, Ireland, Japan, Mexico, Norway, Poland, Romania, Russia, Sweden, Switzerland, USA | Goal markets only (1X2, double chance, O/U, BTTS) |
| 3 | Champions League, Europa League | Goal markets for all teams. Corners, fouls and cards only for teams whose domestic league is tier 1, using their domestic tendencies |

Not covered by any free source found: other countries, including Nigeria's NPFL. Those wait for a paid source.

### 8.3 The plug-in point for data sources (owner asked; shape is a design call)

- Each source is one adapter implementing a common interface: fetch matches for a competition and
  season, fetch fixtures in a date range, and declare its capabilities (which competitions, which
  stats, whether it needs a key).
- Every adapter returns the same canonical match and fixture tables (8.4). Nothing downstream knows which source a row came from, apart from a `source` column.
- Sources are switched on in one config file, with a priority order for when two sources cover the same match.
- Adding a paid provider later means one new adapter, one key in `.env` and one config line.

### 8.4 Storage (design call)

- SQLite, one file at `data/football.db` (path already in `src/fpred/config.py`).
- Raw downloads saved untouched under `data/raw/{source}/...` with their download time; the database can be rebuilt from them.
- Loaders are idempotent: one row per (competition, season, kickoff date, home team, away team).
- Teams have one canonical ID plus an alias table. Names that don't match go to an "unmatched names" list the owner or builder resolves; nothing is guessed silently.
- Separate tables for matches, match stats, odds, referees, fixtures, predictions (frozen), outcomes,
  user-entered odds, Forebet picks and the owner's "disagree" flags.
- Quality checks run after each load: duplicates, missing stats, impossible values (e.g. shots on target > shots).
- A row whose result is valid but whose stats are impossible keeps its result; only the
  inconsistent stat pair is blanked, with a warning. Rows with a missing or impossible result
  (or no team) are still left out. **(owner, 2026-11-08; first task of build step 2)**

## 9. Prediction

### 9.1 Models (design call)

| Market | Method |
|---|---|
| 1X2, double chance, O/U 1.5 and 2.5, BTTS | Dixon-Coles goals model (attack and defence strengths, home advantage, time decay) producing a score grid; every goal market is a sum over that grid, so they never contradict each other |
| Corners | Negative binomial per team per match (corners won and conceded, home/away); total corners from combining both teams |
| Fouls | Negative binomial per team plus a referee multiplier, shrunk toward neutral when the referee has few games |
| Red cards | Probability of at least one red: league base rate times a shrunk referee multiplier |
| Woodwork | Probability of at least one hit: woodwork rate per shot (from StatsBomb) times expected total shots. Always labelled experimental |
| Team over 0.5, handicap | Same score grid as the goal markets |
| Half markets (half-time result, goals per half, over 3.5 in either half) | Each team's expected goals split between halves by the league's first-half share of goals (from training data, point-in-time); halves treated as independent Poisson. Approximate: no low-score correction per half |
| Total cards | Count model on yellows + reds per team plus the referee multiplier. Bookmakers count cards differently (some count a red as 2); the app states its rule |
| Total shots, shots on target | Negative binomial per team (shots and shots on target for and against, home/away) |
| Goalkeeper saves | Not in the free data; derived per match as shots on target faced minus goals conceded (approximate: own goals and goals from blocked shots blur it). Labelled approximate |

- Cup matches between leagues need league-strength offsets. Estimate them from European cup history
  (openfootball, plus football-data.org for the current Champions League). The method is the builder's choice.
- Teams from leagues without data (e.g. some Champions League clubs) get a fallback rating from cup
  history alone and a visible "less data" marker.
- Lines to show: corners 7.5 to 12.5, fouls around each league's typical total (builder picks the range),
  red card yes/no, woodwork yes/no. **(design call)**

### 9.2 Evaluation

- Walk-forward replay: fit on the past, predict the next round, move forward. Never fit on the matches being scored.
- Metrics: log loss, Brier score, and calibration by probability bucket, per market.
- Benchmark: market-implied probabilities (with margin removed) from the football-data.co.uk odds,
  where they exist (1X2, O/U 2.5).
- Apply calibration correction per market only if replay shows systematic miscalibration.

### 9.3 Reasons ("why")

- Built from templates filled with the actual numbers that drove the prediction, 2 or 3 per market.
  Example: "Home side scored in 9 of their last 10 home games; away side concedes 1.8 a game."
- No language model writes them, so every number is real and checkable. **(design call)**
- Reasons obey the point-in-time rule like everything else.

## 10. Product

### 10.1 Screens

1. **Fixtures:** upcoming matches by date, filter by competition, search by team.
2. **Match:** one card per market group (match result and double chance, goals, corners, fouls and
   cards, woodwork). Each card shows the chances, a bar for 1X2, and its plain "why" underneath, visible
   without tapping. **(owner chose this layout, mockup A, over the compact table)** Inside each card, every
   line also shows fair odds (1 / chance), a small box for the owner's bookmaker odds, and a value badge
   once odds are entered, plus an "add to slip" button. **(design call: keeps the value check from mockup B)**
   Experimental markets carry a label.
3. **Slip:** the chosen selections, the real chance the whole slip wins (also as "about 1 in N"), the
   slip's fair odds next to the bookmaker's total odds, and a copy button that produces text like
   "Arsenal v Chelsea: Over 2.5".
4. **Report card:** the month view described in section 6. Entry forms for Forebet picks and "disagree" flags.
5. **Data status:** last successful update per source, unmatched team names, and gaps.

Phone-first layout. Times shown in the PC's local time zone.

### 10.2 Slip maths (design call)

- Selections from different matches: multiply (treated as independent).
- Goal-market selections in the same match: computed jointly from that match's score grid, so linked
  outcomes (e.g. Over 2.5 and BTTS) are priced correctly.
- Same-match selections across market types (e.g. corners with goals): multiplied, with a visible "approximate" note.

### 10.3 Value check

Value = chance × bookmaker odds − 1, using odds the owner types in. Green only above a small margin
that covers model error (builder sets it from replay results).

### 10.4 Daily job

Windows Task Scheduler runs one command each day: refresh sources, update the database, predict the
next 7 days, settle finished matches. If the PC was off, the next run catches up.
**Changed 2026-11-19 (owner):** it runs at 08:00, 12:00 and 18:00, because the 08:00 run failed on
4 of 6 mornings with the internet down. Every run downloads the fixture list afresh (a new round
can appear between runs). A second or third run the same day does no harm: results are updated
in place, and a match's frozen copy for the day is the first one made, kept whole (a later run
never adds lines to it, even when new results move a ladder line).

### 10.5 Slip filters, match extras and favourites (owner, 2026-11-10; built at step 7b)

Rule for all of this **(owner)**: the layout, wording and look are the app's own. Nothing is copied
from another app's design or text.

**Slip builder additions** (on top of the slip in 10.1 and the maths in 10.2):

- **Confidence level:** the owner picks a minimum chance per selection from the step-4 ladder (60%,
  75%, 80%). A selection below it is removed. The level filters single selections; the slip still
  shows the real chance that the whole slip wins, which is lower. **(design call)**
- **Odds range:** a minimum and maximum price per selection. It uses the bookmaker odds the owner
  typed for that line; where none were typed it uses the fair odds (1 / chance) and says so.
  **(design call)**
- **Home/away filter:** all, home-side selections only, or away-side only. Selections with no side
  (draw, over/under, both teams to score) stay in under "all" and are removed under the other two.
  **(design call)**
- **Pinned bankers:** the owner can pin a selection so no filter removes it. "Banker" only means
  "kept by the owner": a pinned line still shows its chance and its label, is never called safe,
  and counts in the slip's chance like any other. A pinned line that fails a filter shows which one.
- **Removed games:** a list under the slip of every selection the filters took out, each with its
  plain reason: "below your 75% level (68%)", "odds 1.25 outside 1.40 to 3.00", "away side, and
  you chose home only", "the match has kicked off". One tap puts it back (as a pin).
- Markets labelled "not reliable yet" and teams with little data are not removed by default, but
  the slip shows how many of its selections carry each warning. **(design call)**
- Filter settings are remembered on the PC, so the phone and the PC show the same slip.

**Head-to-head (match page):** the last meetings of the two teams from the stored results, at
most 6, newest first: date, venue, score, plus a count such as "Arsenal 3 wins, 2 draws, Chelsea 1".
Point-in-time: only meetings before today. Fewer than 3 meetings says "few past meetings". Shown as
facts, not as a prediction: the goals model already uses these matches, and head-to-head on its own
is too few games to prove anything, which the card says in one line. **(design call)**

**Top 3 exact scores (match page):** the three most likely scores from the same score grid as the
goal markets, each with its chance and fair odds. Even the likeliest score is usually around 10 to
15%, and the card says so. The market is labelled "not reliable yet" until replay tests it with the
same rule as every other market (`verdict_from_edge`). **(design call)**

**Favourite teams:** the owner stars teams (on the fixtures page or a match page). Their matches
are shown first within each date, with a "Favourites" group at the top of the fixtures page. Saved
on the PC, in the database. Stars change the order only, never a number. **(design call)**

### 10.6 Phone-app look, Quick slip, Tools and same-match builder (owner, 2026-11-13; built at step 7c)

Rule **(owner)**: the look is the app's own. No other app's names, text, logo or exact layout
are copied.

**Look:**

- **Bottom menu** on every page after the PIN, with an icon on each item: Games, Quick slip,
  Tools, Report. The slip itself is a button in the top bar ("Slip (3)"), one tap from anywhere.
  **(design call: four menu items were asked for, and the slip still has to be close)**
- **Games page:** a big count of the games still open at the top, then day tabs: Today,
  Tomorrow, each weekend day in the next 7 days, and Week. Each tab shows how many games are
  open. The page opens on Today, or on Week when today has no games. A game that has kicked
  off stays in the list, greyed, and is not counted as open. **(design call)**
- Large rounded cards and buttons, at least 44 px tall to tap. The app's own green football
  colours, light and dark, following the phone's setting.
- **Icons** are simple line drawings made for this app and kept inside the page.
- **Fast on a phone:** each page is one file. No fonts, images, scripts or styles are fetched
  from anywhere else, so a page is 15 to 35 KB (a match page about 100 KB).

**Quick slip:** the owner picks a day, the number of games (a slider, 1 to 15), leagues,
markets and a style, and the app picks one line per game:

- *Most confident:* each game's likeliest line in the chosen markets; the games with the
  highest of those are taken.
- *Best value:* only lines the app would flag as value (10.3), judged against the bookmakers'
  average odds that football-data.co.uk lists with the fixtures (match result and over/under
  2.5 only). If fewer lines qualify than games were asked for, the slip is shorter and says so.
  **(design call)**
- *Mix:* takes turns between a value line and a confident line.
- *From my bankers:* starts with the lines the owner pinned on the slip for those games and
  fills the rest with the most confident lines from other games.

"Only tested markets" is ticked by default: lines labelled "not reliable yet" are left out
unless the owner unticks it, and the page says how many were left out. Lines above 90% are
never picked, because they pay next to nothing. **(design calls)** The result shows every
line's chance and label and the real chance that the whole slip wins (10.2), and one button
puts the lines on the slip. Quick slip only chooses; it changes no number.

**Tools page:** a grid of icon cards in three groups.

- *Slips.* **Split** deals the slip's games into 2 to 4 smaller slips of about equal strength
  (lines in one game stay together) and shows each part's real chance; the slip itself is not
  changed. **Join** takes pasted lines in the app's own copy format ("Home v Away: Over 2.5
  goals"), adds those that match an open game and a real line, lists the ones it could not
  read, and shows the joined slip's chance. **(design calls)**
- *Calculators.* Odds converter (decimal, fractional, American, chance), returns (single or
  accumulator), hedge (the stake on the other side for the same result either way), dutching
  (one stake split over several outcomes for the same payout). These are plain arithmetic on
  typed numbers.
- *Stake size.* For slip lines with typed bookmaker odds. A stake is suggested only for a line
  the app flags as value, which needs a "tested: beats guessing" market and more than the 10%
  margin in hand. The stake is a quarter of the Kelly stake, capped at 2% of the bank the owner
  typed. Every other line says "No stake suggested" and why. **(owner: tested markets only,
  quarter-Kelly, capped; the 2% cap and the value-flag rule are design calls)**
- *Analysis.* **Compare two teams:** each team's last 20 league matches side by side (last 5
  results, won-drawn-lost, goals and counts per game) and their head-to-head. **Trends by
  league:** this season's share of home wins, draws and away wins, goals per game, over 2.5,
  both teams scored, corners and cards per game. Both are facts from stored results before
  today, and both pages say they are not predictions.

**Same-match builder:** a button on the match page (until kickoff) opens a page of that game's
lines with tick boxes. It shows the chance that all ticked lines win together, priced as in
10.2 (goal lines jointly from the score grid, lines on one count exactly, anything else
multiplied and marked approximate), and one button adds them to the slip.

**Left out on purpose (owner):** booking-code converter, arbitrage finder, player tools.

### 10.7 Leagues, research tables, streaks, referees and team pages (owner, 2026-11-13)

Rules **(owner)**: the design and wording are the app's own; nothing is copied from Statz or any
other app (names, text, logo or layout). Only the football-data.co.uk results already in the
database and this app's own model are used; nothing is fetched from statz.ai or any other site.
Everything here except "our pick" is a count of past matches, and the pages say so.

**Step 8a** (built at step 8a):

1. **Leagues:** a Leagues button in the bottom menu opens the eight leagues, each with a
   country flag drawn by the app. Each league has tabs:
   - *Table:* P W D L GF GA GD Pts and the last 5 results as coloured boxes (W green, D grey,
     L red, newest first), for all matches, home only or away only. Ordered by points, goal
     difference, goals scored. A note says points deductions are not included (the free files
     do not have them) and that leagues splitting ties on head-to-head may differ.
   - *Fixtures:* the league's games in the next 7 days with our main pick (the likeliest of
     home win, draw, away win) and its chance; tap opens the match page.
   - *Results:* the season's newest 30 scores, with a tick or cross where a prediction was
     frozen before kickoff (its likeliest 1X2 outcome).
   - *Stats:* one row per team, sorted by any column: goals for and against per game, both
     teams scored %, over 2.5 %, corners for and against, yellow cards, fouls, clean sheet %,
     failed to score %; all, home or away; last 6, last 10 or the season.
   - *Streaks:* the league's active streaks (part 3).
2. **Research tables** across all leagues, sorted by any column, filtered by league and last
   6 / last 10 / season: both teams to score, goals (over 1.5, 2.5, 3.5), corners, cards.
3. **Streaks:** active streaks of 3 or more games (adjustable): wins, unbeaten, without a win,
   losses, both teams scored, not both scored, over 2.5, under 2.5, clean sheets, failed to
   score, scored in every game; overall, home only and away only; filtered by league and type;
   with each team's next match.
4. **Referees:** England only, because only the Premier League and Championship files name the
   referee (the page says so): games, yellow and red cards per game, fouls per game, home win %.
   The match page shows the referee's numbers when the fixture list names one.
5. **Team page:** tapping a team name opens it: last 5 as boxes, last 10 results, home and away
   records, averages, active streaks, and the next fixtures (up to 3) with our picks.

Design calls: "this season" is the season of the league's newest stored result; last 6 and
last 10 are a team's latest league games of this season (after the home or away filter); a
streak counts this season's league games only. Percentages in tables are whole numbers under a
"%" heading. The tables are worked out the first time a page needs them after each daily update
(the database file changes) and then reused, so pages stay fast.

Built notes: the referee numbers cover the last three stored seasons by default (switch to this
season), both teams together, beside the league average on the match page. A team page lists
the next games from the fixture list, which reaches about a week ahead, so usually one shows.
On the Games page the whole card opens the match page, so team names link from the match page,
the league tables, results, stats, research tables, streaks and team pages.

**Step 8b** **(owner, 2026-11-13)**, same rules:

6. **Fixtures page:** switch By league / By time; a day strip with ← Today → arrows; the last 5
   form boxes beside each team; a small badge with our main pick.
7. **Match page in tabs:** Preview (our pick, key facts, form boxes, head-to-head) | Stats (both
   teams' averages side by side: home team at home, away team away) | Projections (every market
   with its chance and fair odds, marked tested or "not tested yet") | Bets (typed odds, value
   only for tested markets, add to slip, same-match builder). The Forebet boxes and the referee
   box stay.
8. **Team ratings:** per league, the model's attack, defence and overall ratings ranked, with an
   up or down arrow for the change over the last 4 weeks.
9. **Top 10:** next 7 days, our 10 most confident picks for each tested market (match result,
   over/under 2.5, both teams to score), with the same 90% cap as Quick slip, each linked to its
   match.
10. **Hot and cold:** teams whose last 6 games' points or goals are well above or below what our
    ratings expected, with a plain note that form can be luck and the model already counts it.
11. **Phone app icon:** a web app manifest and an icon, so Chrome's "Add to Home screen" gives a
    proper icon and opens full screen. Full install and offline use need an https server, later.

Built notes for 8b (design calls unless marked):
- Games page: the day strip steps one day at a time inside the 7-day fixture window (Wednesday
  and Thursday too, not only the tabs); the order switch keeps the chosen day.
- Match page: the four tabs switch on the phone without reloading (one page, no script). Forms
  bring the owner back to the tab they came from. The Forebet boxes sit on Bets, the referee box
  on Preview. **Projections keep the labels "tested: beats guessing" and "not reliable yet"**
  instead of "not tested yet", because most of those markets were tested and did not beat
  guessing, so "not tested yet" would be untrue for them.
- Team ratings: goals a game against an average team of the same league, at a ground halfway
  between home and away; overall = attack minus defence; the arrow needs a change over 0.05.
- Top 10: a match's pick is its likeliest tested line in the market; a pick above 90% leaves
  the match out rather than taking a less likely line.
- Hot and cold: ratings fitted only on matches before the oldest of each league's last-6
  windows, so the games judged did not shape what was expected; a team shows at 6 points or
  7 goals of goal difference from expectation (luck alone moves 6 games by about 3 points and
  4 goals).
- Every league page counts only games before today, the same rule as the model.
- The icon is drawn in code (green tile, white ball); manifest and icons need no PIN.

### 10.8 Four more leagues: Belgium, Turkey, Greece, Scotland (owner, 2026-11-13)

Requested through another Claude session on the owner's behalf. Belgium Pro League (B1),
Turkey Super Lig (T1), Greece Super League (G1) and Scotland Premiership (SC0), from
football-data.co.uk only, handled exactly like the other eight: ten seasons of history, the
current season, fixtures, the daily update and frozen predictions. Each is tuned on its own
(goals model and count markets, settings chosen on 2020-21..2022-23, judged on 2023-24..
2026-27); the eight existing leagues' settings files are left untouched.

Columns checked (share of matches with the value for both teams, 2020-21 onward): goals,
half-time goals, shots, shots on target, fouls, corners, yellow and red cards are recorded for
99-100% of matches in all four (Turkey 2022-23: 92%). Only Scotland names the referee, so
Scotland joins England on the referee page and the match page's referee box; referees are kept
apart by country. A guard hides any count market whose statistic a league's files record for
under 90% of its last three years of matches, and the match page says so ("No number: ...");
no league needs it today. Scotland's table notes the split after 33 games.

Verdicts on the test seasons ("tested" = beats guessing; everything else "not reliable yet"):

| League | Goals model: tested markets | Count markets tested |
|---|---|---|
| Belgium (B1) | match result, half-time result, each team to score | none |
| Turkey (T1) | match result, half-time result, over 1.5, over 2.5, each team to score, each team 3+ in either half | none |
| Greece (G1) | match result, half-time result, each team to score, each team 3+ in either half | none |
| Scotland (SC0) | match result, half-time result, each team to score, each team 3+ in either half | none |

## 11. Build order (design call)

Reordered 2026-11-08 so the owner reaches a Chrome page sooner **(owner)**:

1. Premier League history and data checks. **Done** (merged to main 2026-11-08).
2. Goals model for the Premier League, checked by walk-forward replay against bookmaker
   benchmarks (1X2, double chance, O/U 1.5 and 2.5, BTTS, team over 0.5, handicap). **Built**
   (branch `phase-2-goals-model`). Replay 2023-24..2026-27 after the review fix (a real prior for
   little-data teams): 1X2 log loss 0.984 vs 1.074 for always guessing the average (bookmakers
   0.964); half-time result, home to score, away to score and the single-team "3+ in a half" also
   beat guessing. Over/under 1.5 and 2.5, BTTS, first-half over 1.5 and "3 goals in any half" do
   not yet (over-confident) and are labelled "not reliable yet".
2b. Tuning **(owner, 2026-11-09)**, before the Chrome page: hold back extreme ratings for teams
   with little data; choose settings on older seasons only (up to 2022-23) and confirm on 2023-24
   onward, so the test stays honest; correct markets the replay shows are miscalibrated; and give
   every market an honest label, "tested: beats guessing" or "not reliable yet", which the Chrome
   page must show next to its numbers.
   **Built** (merged 2026-11-09 after review): prior strength 5 chosen on 2020-21..2022-23;
   judged once on 2023-24..2026-27 (1,230 matches) with the review's rules: "tested" only if the
   edge over always guessing the average is more than twice its noise, and a calibration only
   where the tuning seasons show clear miscalibration (only over 1.5 qualified). Tested: 1X2
   (edge -0.088 +/- 0.010; bookmakers still better, 0.964 vs 0.986), half-time result, home to
   score, away to score, home 3+ in a half, away 3+ in a half. Not reliable yet: over 1.5,
   over 2.5, BTTS, first-half over 1.5, 3 goals in any half; double chance, handicap and the
   per-half lines are untested and also say "not reliable yet". These test seasons have now been
   viewed during development; the real confirmation is the one-month test (section 6).
3. First Chrome page: upcoming Premier League fixtures (football-data.co.uk `fixtures.csv`) with
   the goal-market predictions and their plain "why", served by FastAPI on the home network with a PIN.
   **Built** 2026-11-10 (not yet committed or seen in a browser): server-rendered pages instead of
   React to keep the step small; `uv run fpred serve`.
4. Count markets added to the page: corners, total cards, total shots, shots on target, saves,
   fouls, red cards, woodwork, with the 60/75/80% confidence ladder.
   **Built** 2026-11-11 for all eight leagues, with three departures from 9.1 **(design call)**:
   - Model: each team's "for" and "against" ratio to the league average at that venue, held
     back towards 1 by a shrink value, with a negative binomial spread measured on the same
     matches (`src/fpred/models/counts.py`). Each rung of the ladder is the half-line whose
     chance is nearest to 60%, 75% or 80%, over and under; a rung with no line within 10 points
     is left out. Red cards are one yes/no line.
   - No referee adjustment: six of the eight leagues have no referee names in the free files,
     and the fixture list rarely names the referee before kickoff.
   - Woodwork shows no number: no downloaded file records it, and section 8.2 says the app never
     shows a number it cannot back. The StatsBomb route in 9.1 is not built.
   Tested with `uv run fpred tune-counts`: shrink chosen on 2020-21..2022-23, then one test per
   statistic and league on 2023-24..2026-27 (the chance given to the total that happened,
   against always guessing how often each total happened), all lines of a statistic sharing the
   label. Judging each line on its own was tried first and dropped: a few lines passed by luck.
   Result: "tested: beats guessing" only for fouls in Spain, France and the Netherlands, and
   shots and shots on target in Spain. Every other count market in every league, including all
   corners, cards, saves and red cards, says "not reliable yet". There are no bookmaker odds for
   these markets in the free data, so nothing here is compared with a bookmaker. See
   `reports/counts_<code>.md`.
   On the slip, two lines on the same count in one match are priced exactly; a count line with
   anything else in the same match is multiplied and marked approximate (10.2).
5. Slip builder, daily job and frozen predictions.
   **Built** 2026-11-11 (the slip itself came with step 7b):
   - Frozen predictions live in `data/owner.db`, not the football database, because they can't
     be rebuilt. One copy per match per day, written once and never edited. The copy that counts
     for a match is the last one issued before kickoff. Copies are made by the daily job for
     every open match in the next 7 days, and whenever a match page is opened. **(design call)**
   - `uv run fpred daily`: reloads the current season for every league, freezes the week, and
     says how many frozen matches now have a result. `scripts/install-daily-task.ps1` registers
     it with Task Scheduler at 08:00 with "run as soon as possible after a missed start". A day
     the PC was off is caught up for results but has no frozen copy; that can't be made up.
   - Settling is not stored: `src/fpred/settle.py` works out win or lose from the stored result
     each time, so a corrected result corrects the report.
   - Value badge (10.3) on the slip, where the odds are typed, not on the match page
     **(design call: about 70 odds boxes per match page is too much on a phone)**. Margin 10%,
     and only for markets labelled "tested: beats guessing". The margin is a judgement, not
     derived from a replay of value bets: that needs a replay of the tuning seasons with odds,
     which is not built. The report card's pretend profit and loss is the check.
   - Typed odds are also kept in `typed_odds` with the chance shown when they were typed, so
     the record survives the slip being emptied. Nothing can be typed after kickoff.
   - The page refits its models when the football database file changes, so it never lags the
     daily job by a day.
6. Report card, Forebet entry, "disagree" flags. This must be ready before the one-month test starts.
   **Built** 2026-11-11. The Report page (`/report`) is worked out fresh each time from the
   frozen predictions, what the owner typed and the stored results (`src/fpred/report_card.py`):
   - Calibration per market card, in 10-point bands: lines, average chance said, share that came
     true. Under 30 settled lines it says "too few to judge".
   - Forebet: on a match page, before kickoff, the owner types Forebet's 1X2 pick and, if they
     like, its three percentages. The card compares how often the model's likeliest result and
     Forebet's pick happened on the same played matches, and the Brier score where the
     percentages were typed. Only 1X2 is compared **(design call)**.
   - "I disagree": a button on every line of the match page, before kickoff. The owner is right
     when the model leaned one way (50% or more = yes) and the result went the other.
   - Pretend profit and loss: 1 unit on each typed-odds line that was flagged as value, using
     the odds and the chance at the time they were typed.
   Nothing can be entered after kickoff, so no part of the card can be filled in with hindsight.
   **Added** 2026-11-13 **(owner)**: the same Forebet form also takes Forebet's over/under 2.5
   goals pick, its both-teams-to-score pick, and its corners pick (over or under, with the line,
   a half line such as 9.5). The owner types them; nothing is ever fetched from Forebet. Each is
   optional and a blank removes it. The Report page shows one card per market: how often the
   app's side happened, how often Forebet's did, and who was right on the matches where they
   disagreed, with "too few" under 30 matches. The app's side is the one it gave 50% or more
   when the pick was typed (stored with the pick, in `forebet_picks`), not the frozen copy,
   because a frozen copy only holds the ladder's corner lines and Forebet's line can be any
   line **(design call)**. A pick typed where the app has no chance for that market is kept
   but left out of the comparison. Corners are scored only where the corner count is stored.
   The data-status screen (10.1, screen 5) is not built; the Report page shows only when the
   daily update last ran.
7. The other 21 tier-1 divisions.
   **Part built** 2026-11-11 **(owner chose these seven)**: Spain SP1, Italy I1, Germany D1, France
   F1, Netherlands N1, Portugal P1 and the Championship E1, 10 seasons each, each league tuned on
   its own (settings chosen on 2020-21..2022-23, judged on 2023-24..2026-27) and shown on the
   fixtures page grouped by league. 1X2 and half-time result are "tested: beats guessing" in all
   eight leagues (bookmakers are still better everywhere); the other labels differ by league, e.g.
   over 2.5 is tested in Spain, Germany and France but not in England, Italy, the Netherlands or
   Portugal. The Championship is the weakest: its 1X2 edge is about a quarter of the Premier
   League's. See `reports/tuning_<code>.md`. The remaining tier-1 divisions are not built.
   **Extended** 2026-11-13 **(owner, through another session)**: Belgium B1, Turkey T1,
   Greece G1 and Scotland SC0 (section 10.8), each tuned on its own; the first eight
   leagues' settings files were checked unchanged (same SHA-256 before and after).
7b. Slip filters, match extras and favourites (section 10.5) **(owner, 2026-11-10)**: slip builder
   with confidence level, odds-range and home/away filters, pinned bankers and a "removed games"
   list with reasons; head-to-head and top 3 exact scores on the match page; favourite teams shown
   first. Built after step 7 so the filters and favourites work across every division. Needs the
   slip from step 5 and the confidence ladder from step 4.
   **Built** 2026-11-11, ahead of steps 4 to 6 **(owner)**, so it brought a first slip with it:
   add a line from the match page, the slip's real chance (10.2: other matches multiplied, goal
   lines in one match priced together from the raw score grid, half-time lines multiplied in and
   marked approximate), fair odds, typed bookmaker odds per line, and copy text. Favourites, the
   slip and its filters live in `data/owner.db`, apart from the football database, because they
   can't be rebuilt from the raw downloads. Still for step 5: the value badge, the daily job and
   frozen predictions. Exact scores are untested, so they always say "not reliable yet".
7c. Phone-app look, Quick slip, Tools page and same-match builder (section 10.6)
   **(owner, 2026-11-13)**. **Built** 2026-11-13. New code: `src/fpred/quick.py` (which lines a
   style picks), `src/fpred/calc.py` (calculators and stake size), `src/fpred/facts.py` (compare
   and trends), `src/fpred/web/extra.py` (the pages). Count cards were slow (about half a second
   a match, which made a week's Quick slip take 40 seconds); their chances are now worked out
   in one go per count, with the same numbers, and a week's Quick slip takes about 2 seconds.
   Seen on real data: "best value" mostly picks long shots (for example a 19% home win at
   bookmaker odds of 9.25), which is where a goals model is most often wrong, so the page
   repeats that bookmakers were more accurate than the model in testing.
8. Champions League and Europa League.
8a. Leagues, research tables, streaks, referees and team pages (section 10.7)
   **(owner, 2026-11-13)**. **Built** 2026-11-13, one commit per part. New code:
   `src/fpred/research/` (data, tables, streaks, referees, team, and `cache.py`, which works the
   tables out once per day and database update) and `src/fpred/web/leagues.py`.
8b. Fixtures by time, match page tabs, team ratings, top 10, hot and cold, phone app icon
   (section 10.7) **(owner, 2026-11-13)**. **Built** 2026-11-13, one commit per part. New code:
   `src/fpred/research/ratings.py`, `src/fpred/research/form.py`, `src/fpred/top.py`,
   `src/fpred/web/icon.py`, and `Predictor.goals_params(as_of)` for fits on earlier days.
9. Tier-2 countries.
10. Later idea **(owner, 2026-11-08)**: a "Jarvis"-style assistant inside the app that answers
    plain-language questions ("which matches this weekend look best for over 2.5?", "build a
    3-match slip where every pick is at least 75%") using only the app's own predictions and data,
    showing the numbers behind each answer, never inventing odds or "sure wins". Needs an AI
    service (Claude API key, or the owner's FreeLLMAPI free models). Voice later still.

Tech stack: Python 3.12 and uv, pandas, numpy, scipy, statsmodels, SQLite, FastAPI, React with
TypeScript and Vite, pytest, vitest.

## 12. Owner questions

- **Resolved: where the app is used.** On the PC, and on the phone over the home Wi-Fi while the PC is on. **(owner)**
- **Resolved: current-season Europa League without typing.** The owner said typing 18 scores per matchday
  is too much. Chain of sources, tried in order **(design call)**:
  1. TheSportsDB free API (verified working 2026-11-07; read its terms first; it is community-maintained,
     so scores can arrive late).
  2. API-Football free key, if TheSportsDB stops working and the free plan covers the current season.
  3. A paste box: the owner copies a fixtures or results list from any site by hand and pastes it once;
     the app reads it, matches team names, and shows a preview to confirm. No typing match by match.
- **Declined: mirroring Forebet.** The owner suggested mirroring Forebet's stats. Not done: Forebet blocks
  automated access, its operator (Fore Creations EOOD, Bulgaria) is covered by EU database rights,
  and a mirror would break whenever the blocking changes. Typing facts read from Forebet by hand is fine.
- The Champions League needs a free football-data.org key (owner signs up at build step 9).

## 13. Left to the builder

- Module layout inside `src/fpred/`, database schema details, adapter interface signatures.
- Dixon-Coles time-decay and fitting details; how league-strength offsets are estimated.
- Exact line ranges for fouls; the value margin; calibration method if needed.
- How many seasons of history to load (aim for 10 where available).
- Frontend component structure and styling.
