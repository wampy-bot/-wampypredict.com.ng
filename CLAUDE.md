# Football Predictor (fpred)

Personal app that turns free football data into honest match probabilities. Design and roadmap:
`docs/superpowers/specs/2026-11-07-football-predictor-design.md`. Build plans: `docs/superpowers/plans/`.

## Commands (Windows, run from the project root)
- Install: `uv sync`
- All tests: `uv run pytest` (about 15 minutes; internet tests are skipped)
- One test file: `uv run pytest tests/models/test_goals.py -q`
- Internet tests: `uv run pytest -m network`
- Load data: `uv run fpred load-history --seasons 10` (all 22 leagues of football-data.co.uk's
  main set, top and lower divisions; `--competition E0` for one), then `uv run fpred status`.
  A new league also needs `uv run fpred tune --competition X` and `uv run fpred tune-counts
  --competition X`; until then every market on it says "not reliable yet".
- Check the model: `uv run fpred replay`; tune it: `uv run fpred tune` (one league, default E0;
  `--competition all` tunes every league and takes a long time)
- Test the count markets (corners, cards, shots, saves, fouls, reds): `uv run fpred tune-counts`
  (all leagues, about 25 minutes; writes `data/count_settings_<code>.json`).
- Daily job: `uv run fpred daily` (refresh results, freeze the next 7 days, count settled).
  Task Scheduler setup: `scripts/install-daily-task.ps1` (runs it at 08:00, 12:00 and 18:00;
  re-run the script after changing it). Each run first waits up to about 19 minutes for
  football-data.co.uk to answer (`scripts/wait-for-site.ps1`), then runs the job either way.
  Each download is tried up to 3 times, 10 seconds apart (`http_get` in
  `src/fpred/sources/http.py`); HTTP errors such as 404 are not tried again.
- Report card for the one-month test: the Report page (`/report`), built by
  `src/fpred/report_card.py` from frozen predictions and stored results; nothing is saved.
- Leagues and their page names live in `src/fpred/leagues.py`.
- Pages: `src/fpred/web/app.py` (games, match, slip, report) and `src/fpred/web/extra.py`
  (Quick slip, Tools, same-match builder; spec 10.6). The look is all in
  `src/fpred/web/templates/base.html`. League pages, research tables, streaks, referees and
  team pages: `src/fpred/web/leagues.py`, with the numbers from `src/fpred/research/` (spec
  10.7). Their tables go through `ResearchCache` (worked out once per day and database update);
  keep new tables on it so the pages stay fast.
- Phone pages: `uv run fpred serve` (prints the address for the phone; `--port 8010` if 8000 is taken).
  PIN and cookie secret: `FPRED_PIN` and `FPRED_SECRET` in `.env`. The owner wants one fixed
  PIN that never changes: without `FPRED_PIN` the app refuses to start (it never makes one up).
- Tester passes and the Ideas box: `src/fpred/web/guests.py` (tables `guest_passes` and `ideas`
  in `data/owner.db`). The owner makes 8-digit passes on `/guests`; each one works for 24 hours
  from when it's made, or until it's stopped, and is checked against the database on every
  request. Testers can open every page but can't save anything: the middleware in `app.py`
  refuses any non-GET request from a tester except `/login` and `/ideas`
  (`TESTER_POSTS`), so a new save route is closed to testers without any extra code.
- Public address: https://wampypredict.com.ng goes through a Cloudflare Tunnel to port 8001 on
  this PC (`~/.cloudflared/config.yml`; Task Scheduler task "Football predictor tunnel"). It
  works only while the PC is on and `fpred serve` is running.

## Rules that keep the numbers honest
- Point-in-time: a prediction may only use data from before kickoff. Training is strictly before the
  cut-off date (`match_date < as_of`).
- Test seasons (2023-24 onward) are for judging only. Never choose settings by looking at them.
- A market is "tested: beats guessing" only if its edge is more than twice its noise
  (`verdict_from_edge` in `src/fpred/evaluate/report.py`); anything untested says "not reliable yet".
- Never present a probability as a certainty or call anything a "sure win".
- Raw downloads in `data/raw/` stay untouched; the database must be rebuildable from them.

## Conventions
- Write the failing test first, watch it fail, then the code.
- Library code logs; only `src/fpred/cli.py` prints.
- Sources plug in through `DataSource` / `OddsSource` in `src/fpred/sources/base.py`.
- Keys live in `.env` (gitignored); `.env.example` lists the names with empty values.

## Gotchas
- pandas 3: use `.dt.day_of_week`, not `.dt.weekday` (deprecated, warns).
- Windows needs the `tzdata` package for UK kickoff times.
- Saved model settings are per league (`data/goals_settings_<code>.json`) and are refused if the model
  changed; bump `MODEL_VERSION` in `src/fpred/models/goals.py` whenever the model changes.
- `src/ingestion/` was made by another tool (FreeLLMAPI): untracked and unused. Don't import, edit or
  commit it.
- Frozen predictions (`predictions` in `data/owner.db`) are written once per match per day
  and never updated or deleted; only `INSERT OR IGNORE`, and `freeze()` skips a match that
  already has a copy that day, so a day's copy is always one whole prediction. The report scores the last copy issued
  before kickoff (`frozen()` in `src/fpred/db/owner.py`).
- `data/owner.db` also holds the owner's favourites, slip, filters and typed odds. It is not rebuildable from
  `data/raw/`, so never delete it when rebuilding `data/football.db`.
- Count markets get one verdict per statistic and league (`judge_stats` in
  `src/fpred/evaluate/counts.py`), never one per line; bump `COUNT_MODEL_VERSION` there whenever
  `src/fpred/models/counts.py` changes. Woodwork has no data, so it shows no number.
- Forebet's picks are typed by the owner on the match page. Never fetch or scrape Forebet.
- League pages use only our stored football-data.co.uk results and our model. Never fetch from
  statz.ai or any other site, and copy no other app's names, text, logo or layout.
- Shares in research tables are whole numbers under a "%" heading (no "100%" in a page).
- League pages count only games before today (`load_matches` in
  `src/fpred/research/data.py`), like the model; a game never counts in its own form.
- The match page tabs are radio buttons and CSS in one page (no script); every panel ends with
  `<!-- end panel -->`, which the tests use.
- Forebet picks, "I disagree" flags and typed odds are accepted only before kickoff
  (`open_fixture` in `src/fpred/web/app.py`); keep it that way or the report card can be gamed.
- Page tests assert that "100%", "sure" and (on the slip) "safe" never appear in the HTML,
  CSS included: no `width: 100%`, no `env(safe-area-inset-*)`.
- Pages fetch nothing from outside (no fonts, scripts, images, links); a test checks it. Icons
  are the app's own drawings in `base.html`; copy no other app's names, text, logo or layout.
- Stake size (`kelly_stake` in `src/fpred/calc.py`) gives a stake only for a line flagged as
  value on a tested market. Keep it that way.
- Count cards read their chances from `_Table` in `src/fpred/predict.py` (one scipy call per
  count). Calling `CountDist.over` line by line there makes a match page take half a second.
- A pinned slip line ("banker") only means the owner kept it; never describe it as safe.
- `graphify-out/` is a generated knowledge graph of this project; don't edit it by hand.
