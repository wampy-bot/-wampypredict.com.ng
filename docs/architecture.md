Superseded by docs/superpowers/specs/2026-11-07-football-predictor-design.md where they differ.

# Architecture and roadmap

## System overview

```
[1] Sources    football-data.co.uk CSVs · API-Football (upcoming fixtures) · StatsBomb open data
                      │
[2] Ingest     download → keep the raw file untouched → clean (team names, UTC times, checks)
                      │
[3] Store      SQLite: leagues, teams, matches, match_stats, odds, referees, fixtures
                      │
[4] Features   team strength, form, home/away, referee habits, using only data from BEFORE kickoff
                      │
[5] Models     Goals model ──► score grid ──► 1X2 · 1X/X2 · O/U 1.5 · O/U 2.5 · BTTS
               Count models ─────────────► corners · fouls · red cards · woodwork
                      │
[6] Evaluate   replay past seasons match by match; compare with bookmaker odds
                      │
[7] Serve      predictions table → FastAPI → React web app (phone-friendly)
```

Key idea: one goals model gives the probability of every exact score. Summing the
right cells of that score grid gives every goals market, so the goals markets
never contradict each other.

## Markets

| Market | Method | Predictability |
|---|---|---|
| 1X2, double chance | Dixon-Coles goals model (attack/defence strengths, home advantage, time decay) → score grid | Good; bookmakers are the bar |
| Over/under 1.5, 2.5 | Same score grid | Good |
| BTTS | Same score grid | Good |
| Corners | Negative binomial count model (corners won and conceded per team) | Moderate |
| Fouls | Negative binomial count model plus referee effect | Moderate; referee matters a lot |
| Red cards | Probability of at least one red, base rate adjusted by referee | Low: rare and mostly luck |
| Woodwork | Probability of at least one woodwork hit, scaled by expected shots | Experimental: no free live data |

## Data sources

| Source | Provides | Cost | Use |
|---|---|---|---|
| football-data.co.uk | Results, half-time score, shots, shots on target, fouls, corners, yellow and red cards, referee, xG (from 2026/27), 1X2, O/U 2.5 and Asian handicap odds including closing odds | Free CSV | History and bookmaker benchmark |
| API-Football | Upcoming fixtures, line-ups, referee appointments | Free tier with a small daily request limit; key in `.env` | Upcoming fixtures (Milestone 6) |
| StatsBomb open data | Event data including shots that hit the post, selected competitions only | Free with attribution | Woodwork base rates |

Verified 2026-11-07: the 2025/26 and 2026/27 Premier League files
(`https://www.football-data.co.uk/mmz4281/<season>/E0.csv`) contain `Referee`, `HS/AS`,
`HST/AST`, `HF/AF`, `HC/AC`, `HY/AY`, `HR/AR` and 1X2 + O/U 2.5 odds. The 2026/27 file
adds `HxG/AxG`. The site's notes define woodwork columns (`HHW/AHW`), but these files do
not include them. The free files have no bookmaker odds for O/U 1.5, BTTS or corners.

### Ingestion rules

- Raw downloads are kept untouched under `data/raw/`; the database can be rebuilt from them.
- Loaders can be re-run safely: one row per (league, date, home team, away team).
- A team-name mapping table reconciles sources ("Man United" and "Manchester United").
- All timestamps in UTC.
- Quality checks after every load: missing stats, duplicate matches, impossible values.
- Point-in-time rule: a prediction for a match uses only data from before kickoff.
- Only sources whose terms allow automated use.

## Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.12, uv |
| Data | pandas, numpy |
| Database | SQLite (Postgres only if it goes online for many users) |
| Models | scipy, statsmodels; LightGBM later |
| Scheduling | Windows Task Scheduler running a CLI command |
| API | FastAPI |
| Web app | React, TypeScript, Vite |
| Tests | pytest, vitest |

## Roadmap

| # | Milestone | Done when |
|---|---|---|
| 0 | Project setup | Folder, git, uv, one passing test |
| 1 | Historical data | 10 Premier League seasons in SQLite; quality checks pass |
| 2 | Scoring system | Replay a season match by match and score any model; bookmaker odds scored as the benchmark |
| 3 | Goals model | 1X2, double chance, O/U 1.5/2.5 and BTTS probabilities, calibrated and compared with bookmakers |
| 4 | Corners and fouls | Count models with referee effect, scored on past seasons |
| 5 | Red cards and woodwork | Rare-event models, labelled experimental |
| 6 | Upcoming fixtures | Next-round predictions generated automatically each day |
| 7 | API | Predictions available per match and market |
| 8 | Web app | Browse fixtures; each market's probability and fair odds (1 / probability) |
| 9 | Grow | More leagues, xG features, ML models, live accuracy tracking |

## Evaluation

Measured with log loss and Brier score on matches the model has not seen, using
walk-forward replay (train on the past, predict the next round, move forward).
Calibration matters most: a 60% prediction should come true about 60% of the time.
