# Football Predictor (fpred)

Predicts football match markets as probabilities: 1X2, double chance (1X / X2),
over/under 1.5 and 2.5 goals, both teams to score, corners, fouls, red cards and
woodwork hits.

The design and roadmap are in [docs/architecture.md](docs/architecture.md).

## Setup (Windows, PowerShell)

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync          # create .venv and install dependencies
uv run pytest    # run the tests
```

## Load the data

```powershell
uv run fpred load-history --competition E0 --seasons 10   # download and load 10 Premier League seasons
uv run fpred status                                        # show what is loaded
```

Downloads are kept untouched in `data/raw/`; the database is `data/football.db`.
Running `load-history` again is safe: it updates rows instead of duplicating them.
Rows with a missing or impossible result are left out; impossible stats are blanked and the
result is kept. Every issue is listed in the output.

Tests that use the internet are skipped by default. Run them with `uv run pytest -m network`.

## Check the model

```powershell
uv run fpred replay --seasons 4   # replay the last 4 seasons week by week and score every market
```

Every replayed prediction uses only matches played before it. The command prints a summary and
writes the full report, with calibration tables, to `reports/replay_E0.md`. Lower log loss is
better; `base_log_loss` is "always guess the average", and the `book` columns are the bookmakers'
average (closing) odds with their margin removed.

## Tune the model

```powershell
uv run fpred tune   # choose settings on older seasons, judge them on the last 4 seasons
```

Settings are chosen on the 3 seasons before the test seasons only, then judged on the last 4
seasons, which play no part in choosing them. The command saves the settings and an honest label
per market ("tested: beats guessing" or "not reliable yet") to `data/goals_settings.json` and
writes `reports/tuning_E0.md`.

## Rules

- Predictions use only data available before kickoff.
- API keys live in `.env` (never committed). `.env.example` lists the keys with empty values.
- Only use data sources whose terms allow it. No scraping of sites that forbid it.
- Predictions are probabilities, not guarantees.
