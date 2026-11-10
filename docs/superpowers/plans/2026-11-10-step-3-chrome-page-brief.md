# Step 3: First Chrome page (brief for the next session)

Owner asked to start this on 2026-11-10. Turn this brief into a full plan with the
superpowers:writing-plans skill, then build it test-first. Spec: build step 3 and sections 10.1-10.3 of
`docs/superpowers/specs/2026-11-07-football-predictor-design.md`. Read `CLAUDE.md` first.

## Scope (owner-approved direction; keep it small, the owner is very credit-conscious)
1. **Fixtures:** parse football-data.co.uk `https://www.football-data.co.uk/fixtures.csv` (columns
   `Div, Date, Time, HomeTeam, AwayTeam, Referee, ...odds`), keep `Div == "E0"`, store the raw file via
   `RawStore` (re-download if older than 6 hours). Add `fetch_fixtures` to `FootballDataUK`.
2. **Predictions:** for each upcoming fixture, fit the goals model as of today with the tuned settings
   (`load_settings(paths.goals_settings("E0"), "E0")`; if None, use defaults and label every market
   "not reliable yet"), build `goal_markets` + `half_markets`, apply `apply_calibrations`, label each
   market with `verdict_for`. Cache the day's fit.
3. **Plain "why"** per card, from real numbers only (no AI): last-5 form, average goals scored/conceded
   home and away, expected goals (lam, mu), first-half share. Point-in-time: only matches before today.
4. **Pages:** server-rendered HTML (FastAPI + Jinja2 with autoescape), phone-first CSS, light and dark.
   `/` = fixtures for the next 7 days grouped by date; `/match/<home>/<away>/<date>` = cards (mockup A:
   match result, goals, half markets, each team to score, handicap), each line showing chance, fair odds
   (1/chance) and its label. Never show "sure win"; chances are shown as percentages, never 100%.
   **Design call:** server-rendered HTML instead of the spec's React/Vite, to keep this step small; React
   can come later if the owner wants it.
5. **PIN + serving:** `fpred serve` (uvicorn, host `0.0.0.0`, port 8000) prints the PC's home-network
   address for the phone. A PIN form sets a signed cookie; PIN and cookie secret come from `.env`
   (`FPRED_PIN`, `FPRED_SECRET`; add empty names to `.env.example`). Home network only (spec 2).
6. **Real check:** run `fpred load-history` (to get the latest results), `fpred serve`, open the page in
   Chrome on the PC and on the phone, and report what it shows.

New dependencies: fastapi, uvicorn, jinja2, httpx (tests only, for TestClient). Tests for every module,
including: wrong PIN rejected, page escapes team names, no market shows 100%, untested markets say
"not reliable yet", fixtures for unknown (promoted) teams still render with a "little data" note.
